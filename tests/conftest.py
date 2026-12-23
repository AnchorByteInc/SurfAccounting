"""Shared test setup.

Two things have to happen before anything imports `backend.config`:

* **`FLASK_ENV=development`.** The application refuses to start without real
  signing keys outside development (S-18), and a test run has neither. The
  secrets are set as well, so a `Config` read from a developer's `.env` is not
  the only thing making the suite pass.
* **The throttle is reset between tests.** The per-address sign-in counter is
  process memory, so one test's wrong guesses would otherwise count against the
  next test's sign-in.
"""

import os

os.environ.setdefault('FLASK_ENV', 'development')
os.environ.setdefault('SECRET_KEY', 'test-secret-key-that-is-long-enough-for-tests')
os.environ.setdefault('JWT_SECRET_KEY', 'test-jwt-secret-key-that-is-long-enough')

import pytest

from backend.utils import throttle


@pytest.fixture(autouse=True)
def reset_login_throttle():
    """Forget the per-address sign-in counters around every test."""
    throttle.reset_address_attempts()
    yield
    throttle.reset_address_attempts()
