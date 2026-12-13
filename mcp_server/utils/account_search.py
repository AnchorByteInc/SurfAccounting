"""Keyword search for the chart of accounts.

``search_accounts`` originally ranked accounts with a FAISS index built from
sentence-transformer embeddings.  That dragged ``torch`` and the whole CUDA
wheel set (several GB) into the container image and downloaded a model over the
network on the first tool call, which is a poor trade for a table that holds a
few dozen rows.

This module replaces it with a dependency-free SQL ranking: exact code or name
matches first, then prefix matches, then substring matches across name, code,
type and subtype.  It runs entirely in the database, so it works in an
air-gapped container and needs no writable model cache.
"""

from sqlalchemy import case, func, or_

from backend.models import Account

# Ranking buckets, lowest value wins.  Kept as a module-level mapping so the
# ordering is visible in one place instead of being spread over a CASE chain.
_RANK_EXACT_CODE = 0
_RANK_EXACT_NAME = 1
_RANK_CODE_PREFIX = 2
_RANK_NAME_PREFIX = 3
_RANK_NAME_CONTAINS = 4
_RANK_CODE_CONTAINS = 5
_RANK_OTHER = 6

DEFAULT_LIMIT = 20


def _escape(term: str) -> str:
    """Escape LIKE metacharacters so a query such as ``100%`` matches literally."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def rank_accounts(session, query: str, limit: int = DEFAULT_LIMIT) -> list[Account]:
    """Return the accounts that best match ``query``, most relevant first.

    ``session`` is a SQLAlchemy session (the caller owns the transaction).  An
    empty or whitespace-only query returns no rows rather than the whole chart
    of accounts, so a tool call without a search term cannot dump the ledger.
    """
    term = (query or "").strip().lower()
    if not term:
        return []

    escaped = _escape(term)
    contains = f"%{escaped}%"
    prefix = f"{escaped}%"
    subtype = func.coalesce(Account.subtype, "")

    matches = or_(
        func.lower(Account.name).like(contains, escape="\\"),
        func.lower(Account.code).like(contains, escape="\\"),
        func.lower(Account.type).like(contains, escape="\\"),
        func.lower(subtype).like(contains, escape="\\"),
    )

    rank = case(
        (func.lower(Account.code) == term, _RANK_EXACT_CODE),
        (func.lower(Account.name) == term, _RANK_EXACT_NAME),
        (func.lower(Account.code).like(prefix, escape="\\"), _RANK_CODE_PREFIX),
        (func.lower(Account.name).like(prefix, escape="\\"), _RANK_NAME_PREFIX),
        (func.lower(Account.name).like(contains, escape="\\"), _RANK_NAME_CONTAINS),
        (func.lower(Account.code).like(contains, escape="\\"), _RANK_CODE_CONTAINS),
        else_=_RANK_OTHER,
    )

    return (
        session.query(Account)
        .filter(matches)
        .order_by(rank, Account.code)
        .limit(limit)
        .all()
    )
