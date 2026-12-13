"""Clock helpers.

Every timestamp column in the schema is a naive ``DateTime`` holding UTC, which
is what ``datetime.utcnow()`` returns. That method is deprecated as of Python
3.12, so the codebase calls :func:`utcnow` instead: the same naive UTC value,
without the deprecation warning. Keeping the values naive matters — the columns
are timezone-less, and comparing an aware datetime with the naive value read
back from the database raises ``TypeError``.
"""

from datetime import UTC, datetime


def utcnow():
    """Current UTC time as a naive ``datetime``, matching the DB convention."""
    return datetime.now(UTC).replace(tzinfo=None)
