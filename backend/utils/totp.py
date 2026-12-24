"""Time-based one-time passwords, written here rather than imported (M-17).

A second factor needs a shared secret and a code derived from it and the clock.
The algorithm for that is RFC 6238, and there are several packages that implement
it. This one is hand-written for the same reason the PDF writer is (see
`utils/pdf.py`): the application ships Flask, SQLAlchemy and their friends, and a
second-factor library would be one more dependency to pin, licence and audit for
about forty lines of HMAC. `hmac`, `hashlib`, `base64` and `struct` are in the
standard library and do all of the work.

The choices are the ones every authenticator app actually implements:

* **SHA-1, six digits, a thirty-second step.** RFC 6238 allows SHA-256 and
  SHA-512 and eight digits, but SHA-1/6/30 is RFC 4226's HOTP default and what
  Google Authenticator, Microsoft Authenticator, 1Password, Aegis, FreeOTP and
  the rest assume when a QR code does not say otherwise. Choosing anything else
  means an enrolment that silently produces wrong codes in half the apps on the
  market.
* **A ±1 step window when a code is checked.** The phone's clock and the
  server's are two different clocks; they drift, and a person reading a code off
  a screen types it a few seconds later. Accepting the previous and the next step
  absorbs both without widening the guessable space by more than a factor of
  three. A one-time code is worth very little to a guesser: six digits with three
  chances, once, inside a ninety-second window.
* **Base32, no padding, in the secret.** That is what an `otpauth://` URI carries
  and what the apps scan, so the secret is generated in that alphabet and
  normalised back to it when it is read.
* **Codes are compared with `hmac.compare_digest`.** A plain `==` on a
  six-character string leaks how much of a guess was right through its timing,
  which is enough to walk a code out digit by digit.

The recovery codes are the other half of the same problem: a person who loses
the device has to get back into their own books. They are long, random and
single-use, and only their hashes are ever stored — see
`hash_recovery_code` and `backend/models/user.py`.
"""

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote, urlencode

#: The step, in seconds, that a code is valid for. Thirty is the RFC's default
#: and the only value every authenticator app offers.
STEP_SECONDS = 30

#: Digits in a code. Six is the RFC 4226 default; eight is allowed and rare.
DIGITS = 6

#: Steps either side of the current one that are accepted, to absorb clock drift.
DEFAULT_WINDOW = 1

#: Bytes of entropy in a secret: 160 bits, which is what RFC 4226 recommends for
#: HMAC-SHA-1 and therefore 32 base32 characters.
SECRET_BYTES = 20

#: How many recovery codes an enrolment hands out.
RECOVERY_CODE_COUNT = 8

#: The alphabet recovery codes are drawn from: base32 without the characters a
#: person reads off paper and mistypes — no `0`/`O`, no `1`/`I`.
RECOVERY_ALPHABET = '23456789ABCDEFGHJKLMNPQRSTUVWXYZ'

#: Characters in a recovery code, before the dash that makes it readable. Ten
#: characters of that alphabet is 50 bits, which is not guessable online in any
#: number of attempts the sign-in throttle would allow.
RECOVERY_CODE_LENGTH = 10

#: The name an authenticator app shows next to the account.
ISSUER = 'Surf Accounting'


def generate_secret():
    """A fresh base32 secret, without padding, for one account."""
    return base64.b32encode(secrets.token_bytes(SECRET_BYTES)).decode('ascii').rstrip('=')


def _key(secret):
    """The secret as the bytes HMAC signs with.

    Accepts what a person might paste — lower case, spaces, the padding a
    standard base32 encoder would add — and raises `ValueError` when what is left
    is not base32 at all, so a corrupt row is reported rather than silently
    turned into codes that never match.
    """
    cleaned = ''.join(
        character for character in str(secret or '').upper()
        if character.isalnum()
    )
    if not cleaned:
        raise ValueError("A TOTP secret is required.")

    padding = '=' * (-len(cleaned) % 8)
    try:
        return base64.b32decode(cleaned + padding)
    except Exception as error:
        raise ValueError("That is not a valid base32 TOTP secret.") from error


def _counter(at, step):
    """The RFC 6238 step counter for `at` (seconds since the epoch)."""
    if step <= 0:
        raise ValueError("The TOTP step has to be a positive number of seconds.")
    moment = time.time() if at is None else float(at)
    return int(moment // step)


def _hotp(key, counter, digits):
    """The RFC 4226 one-time password for one counter value.

    The truncation is the RFC's: the low nibble of the last byte of the digest
    picks a four-byte window, that window is read as a big-endian integer with
    its top bit cleared, and the last `digits` decimal digits are the code.
    """
    digest = hmac.new(key, struct.pack('>Q', counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    truncated = struct.unpack('>I', digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(truncated % (10 ** digits)).zfill(digits)


def code_for(secret, at=None, step=STEP_SECONDS, digits=DIGITS):
    """The code `secret` produces at `at` (default: now)."""
    return _hotp(_key(secret), _counter(at, step), digits)


def verify(secret, code, at=None, window=DEFAULT_WINDOW, step=STEP_SECONDS,
           digits=DIGITS):
    """Whether `code` is the code `secret` produces near `at` (default: now).

    `window` steps either side of the current one are accepted, which is what
    makes a code work when the device's clock is a few seconds off. Anything that
    is not exactly `digits` ASCII digits is refused before any HMAC is computed,
    and every comparison is constant time.
    """
    submitted = ''.join(str(code or '').split())
    if len(submitted) != digits or not submitted.isascii() or not submitted.isdigit():
        return False

    try:
        key = _key(secret)
    except ValueError:
        # An account whose stored secret cannot be read cannot produce a code;
        # that is a refusal here, not a 500 for the caller.
        return False

    counter = _counter(at, step)
    expected = submitted.encode('ascii')
    for offset in range(-window, window + 1):
        if counter + offset < 0:
            continue
        candidate = _hotp(key, counter + offset, digits).encode('ascii')
        if hmac.compare_digest(candidate, expected):
            return True
    return False


def provisioning_uri(secret, account_name, issuer=ISSUER, digits=DIGITS,
                     step=STEP_SECONDS):
    """The `otpauth://` URI an authenticator app reads, as a QR code or by hand.

    The issuer appears twice on purpose: in the label (`Issuer:account`), which
    is what the app shows, and as a query parameter, which is what it groups by.
    Both are percent-encoded, because an account name is a username or an e-mail
    address and may contain anything.
    """
    label = quote(f"{issuer}:{account_name}", safe='')
    query = urlencode(
        {
            'secret': secret,
            'issuer': issuer,
            'algorithm': 'SHA1',
            'digits': digits,
            'period': step,
        },
        quote_via=quote,
    )
    return f"otpauth://totp/{label}?{query}"


def generate_recovery_codes(count=RECOVERY_CODE_COUNT):
    """`count` fresh recovery codes, formatted for a person to copy down.

    The dash is presentation: a ten-character string is read back correctly far
    more often when it is handed over in two groups. `hash_recovery_code` ignores
    it, so a code typed without it is the same code.
    """
    codes = []
    for _ in range(count):
        raw = ''.join(secrets.choice(RECOVERY_ALPHABET) for _ in range(RECOVERY_CODE_LENGTH))
        half = RECOVERY_CODE_LENGTH // 2
        codes.append(f"{raw[:half]}-{raw[half:]}")
    return codes


def hash_recovery_code(code):
    """The stored form of a recovery code.

    A recovery code is a password that works once, so it is stored the way a
    password is: the table holds a SHA-256 of the canonical form and nothing that
    can be turned back into a code. The canonical form is the code with its
    formatting removed and its case folded, so `abcd-efghij` and `ABCDEFGHIJ` are
    the same code whichever way the person typed it.

    SHA-256 rather than a slow password hash because the input is fifty bits of
    machine-generated randomness rather than something a person chose: there is no
    dictionary to run against it, and the check happens on the sign-in path where
    a deliberately expensive hash would only slow the person down.
    """
    normalized = ''.join(
        character for character in str(code or '').upper() if character.isalnum()
    )
    return hashlib.sha256(normalized.encode('utf-8')).hexdigest()
