"""One password policy, applied everywhere a password is set (S-14).

Before this module the API accepted *any* string as a password, including the
empty one, from user creation, the reset flow and the setup screen alike. A
policy that only one of those paths enforces is not a policy, so every path
calls `validate_password` and every refusal reads the same way.

The rules are deliberately conservative rather than clever: length is what
actually protects an account, so the bar is 12 characters, plus the few checks
that stop the obvious choices a person makes when a form demands a password.
"""

import hashlib
import re

#: Shortest password the application accepts.
MIN_LENGTH = 12

#: Longest password the application accepts. Not a security control — werkzeug's
#: hash is cheap for any length — but a bound keeps a pathological request body
#: from being hashed, and 256 characters is longer than any passphrase a person
#: types.
MAX_LENGTH = 256

#: Passwords that appear at the top of every breach list, plus the ones this
#: application's own documentation and history have used. Compared
#: case-insensitively against the whole password.
COMMON_PASSWORDS = frozenset({
    '123456789012',
    'password1234',
    'passwordpassword',
    'qwertyuiop123',
    'letmein12345',
    'administrator',
    'admin1234567',
    'admin123',
    'changeme1234',
    'welcome12345',
    'iloveyou1234',
    'surfaccounting',
    'surfaccounting123',
    'correcthorsebatterystaple',
})


def _looks_like_a_sequence(password):
    """Whether the password is one character repeated or a straight run."""
    lowered = password.lower()
    if len(set(lowered)) == 1:
        return True

    alphabet = 'abcdefghijklmnopqrstuvwxyz0123456789'
    for step in (1, -1):
        for start in range(len(alphabet)):
            run = ''.join(
                alphabet[(start + step * offset) % len(alphabet)]
                for offset in range(len(lowered))
            )
            if run == lowered:
                return True
    return False


def password_problems(password, username=None, email=None):
    """Return the reasons `password` is unacceptable, most useful first.

    An empty list means the password may be used. `username` and `email` are
    optional so a caller that does not know them yet (the setup screen creates
    the account it is validating for) can still apply the rest of the policy.
    """
    if password is None or not isinstance(password, str):
        return ["A password is required."]

    problems = []
    if len(password) < MIN_LENGTH:
        problems.append(f"The password must be at least {MIN_LENGTH} characters long.")
    if len(password) > MAX_LENGTH:
        problems.append(f"The password must be at most {MAX_LENGTH} characters long.")
    if password.strip() != password:
        problems.append("The password cannot start or end with a space.")
    if password.lower() in COMMON_PASSWORDS:
        problems.append("That password is too common. Choose something else.")
    if _looks_like_a_sequence(password):
        problems.append("The password cannot be a single repeated character or a simple sequence.")

    for label, value in (('username', username), ('email address', email)):
        if not value:
            continue
        candidate = str(value).strip().lower()
        if candidate and candidate in password.lower():
            problems.append(f"The password cannot contain your {label}.")

    # A password made only of letters is fine if it is long enough; requiring
    # character classes is what pushes people towards `Password1!`. Length plus
    # "not a word you would guess" is the rule that helps.
    if len(set(password)) < 5:
        problems.append("The password uses too few distinct characters.")

    return problems


def validate_password(password, username=None, email=None):
    """Raise `ValueError` with the first problem, or return the password."""
    problems = password_problems(password, username=username, email=email)
    if problems:
        raise ValueError(problems[0])
    return password


def hash_reset_token(raw_token):
    """The stored form of a password-reset token (S-05).

    The token used to be stored verbatim, so anyone who could read the `users`
    table could reset any account. Only the hash is kept now: the raw token
    exists in the e-mail and nowhere else.
    """
    return hashlib.sha256(raw_token.encode('utf-8')).hexdigest()


def looks_like_a_hash(value):
    """Whether `value` is already a stored token hash rather than a raw token."""
    return bool(value) and bool(re.fullmatch(r'[0-9a-f]{64}', value))
