"""Rate limiting for the sign-in endpoint (S-04).

Before this, `POST /api/auth/login` answered `401` as fast as the caller could
ask: twenty wrong guesses in a row were twenty ordinary requests, which is a
password being guessed at network speed. Two counters now stand in the way:

* **Per account, in the database.** `User.failed_login_attempts` and
  `User.locked_until` are shared by every gunicorn worker and survive a restart,
  so guessing against one username is limited no matter which worker answers.
  The lockout escalates — one minute, then two, four, … up to
  `LOGIN_MAX_LOCKOUT_SECONDS` — so an automated attempt gets slower and slower
  while a person who mistyped twice is barely delayed.
* **Per address, in process memory.** A counter for the address the request came
  from, so one client cannot walk a list of usernames. It is per process on
  purpose: it is a coarse guard, and nginx's `limit_req` on `/api/auth/` is the
  layer that covers the whole deployment (see `docker/nginx.conf.template`).

Both are deliberately simple fixed windows. The point is to make guessing
expensive, not to model traffic.
"""

import time
from collections import defaultdict

from flask import current_app

#: `(address, expires_at)` pairs are dropped once the table grows past this, so a
#: long-running process cannot accumulate an unbounded dict of addresses.
MAX_TRACKED_ADDRESSES = 4096

#: Failures per address per window before the address is throttled.
ADDRESS_MAX_ATTEMPTS = 20

#: Length of the per-address window, in seconds.
ADDRESS_WINDOW_SECONDS = 300

#: `address -> [attempts, window_started_at]`
_address_attempts = defaultdict(lambda: [0, 0.0])


def _now():
    """The current time, in seconds.

    Split out so a test can move the clock without sleeping.
    """
    return time.monotonic()


def reset_address_attempts():
    """Forget every per-address counter (used by the test suite)."""
    _address_attempts.clear()


def record_address_attempt(address):
    """Count one sign-in attempt from `address` and return the current count."""
    if len(_address_attempts) > MAX_TRACKED_ADDRESSES:
        _prune_addresses()

    entry = _address_attempts[address or 'unknown']
    now = _now()
    if entry[1] == 0.0 or now - entry[1] > ADDRESS_WINDOW_SECONDS:
        entry[0] = 0
        entry[1] = now
    entry[0] += 1
    return entry[0]


def _prune_addresses():
    """Drop counters whose window has closed, then the oldest if still full."""
    now = _now()
    for address in [a for a, (_, started) in _address_attempts.items()
                    if now - started > ADDRESS_WINDOW_SECONDS]:
        del _address_attempts[address]

    while len(_address_attempts) > MAX_TRACKED_ADDRESSES:
        oldest = min(_address_attempts, key=lambda a: _address_attempts[a][1])
        del _address_attempts[oldest]


def address_is_throttled(address):
    """Whether `address` has used up its window."""
    entry = _address_attempts.get(address or 'unknown')
    if entry is None:
        return False
    if _now() - entry[1] > ADDRESS_WINDOW_SECONDS:
        return False
    return entry[0] >= ADDRESS_MAX_ATTEMPTS


def address_retry_after(address):
    """Seconds until `address`'s window resets (for a `Retry-After` header)."""
    entry = _address_attempts.get(address or 'unknown')
    if entry is None:
        return ADDRESS_WINDOW_SECONDS
    remaining = ADDRESS_WINDOW_SECONDS - (_now() - entry[1])
    return max(1, int(remaining) + 1)


def lockout_seconds(failed_attempts):
    """How long the `failed_attempts`-th consecutive failure locks an account.

    Zero until the configured maximum is reached, then doubling from
    `LOGIN_LOCKOUT_SECONDS` up to `LOGIN_MAX_LOCKOUT_SECONDS`.
    """
    threshold = max(1, int(current_app.config.get('LOGIN_MAX_ATTEMPTS', 5)))
    if failed_attempts < threshold:
        return 0

    base = max(1, int(current_app.config.get('LOGIN_LOCKOUT_SECONDS', 60)))
    ceiling = max(base, int(current_app.config.get('LOGIN_MAX_LOCKOUT_SECONDS', 900)))
    return min(ceiling, base * (2 ** (failed_attempts - threshold)))
