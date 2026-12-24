"""Credit limits: the ceiling a customer or vendor trades up to (M-16).

A customer's `credit_limit` is the most they may owe at once, and a vendor's is
the most we may owe them. Nothing enforced either: a limit could be entered on the
record and the next invoice would sail past it, which makes the number decoration
rather than a control.

The check runs where the money becomes owed — posting an invoice or a bill — not
where the draft is written. A draft is not a receivable (F-07), so it cannot
breach a limit, and refusing a draft would only stop somebody preparing a document
they are about to ask about. What is counted is what the counterparty already owes
(the maintained `balance`, which the ledger statuses and the credit notes decide)
plus the document being posted.

An administrator may override, and the override is deliberate: the limit is a
policy the business sets, so the business has to be able to exceed it knowingly.
Anyone else is refused, with a message that says what the limit is and who can
raise it — a refusal that does not name the next step is just a wall.
"""


from ..utils.authz import require_admin
from ..utils.money import money_str, to_decimal, zero


class CreditLimitExceeded(ValueError):
    """Posting this document would take a counterparty past its credit limit.

    A `ValueError`, because that is what every posting path already turns into a
    refusal, but a distinct type so a caller can do more than repeat the
    sentence: the screen offers an administrator the override, and the figures
    behind the refusal travel with it instead of having to be parsed back out of
    the prose.
    """

    def __init__(self, message, check):
        super().__init__(message)
        self.check = check

    def figures(self):
        """The amounts behind the refusal, as strings for the response."""
        return {
            'limit': money_str(self.check['limit']),
            'outstanding': money_str(self.check['outstanding']),
            'projected': money_str(self.check['projected']),
        }


def credit_limit_of(counterparty):
    """The limit `counterparty` trades up to, or `None` when it has none."""
    limit = getattr(counterparty, 'credit_limit', None)
    if limit is None:
        return None
    return to_decimal(limit)


def outstanding_for(counterparty):
    """What `counterparty` owes now, as the ledger has it."""
    return to_decimal(getattr(counterparty, 'balance', None) or 0)


def projected_balance(document):
    """What the counterparty would owe once `document` is posted."""
    counterparty = document.counterparty()
    if counterparty is None:
        return zero()
    return outstanding_for(counterparty) + to_decimal(document.total or 0)


def credit_check(document):
    """The figures behind the check, for the caller's message and the tests.

    Returns `{"counterparty", "limit", "outstanding", "projected", "exceeded"}`,
    with `limit` `None` when no limit is set. Kept separate from
    `ensure_within_credit_limit` so a screen can *warn* before anything is
    posted — a warning has to be available without raising.
    """
    counterparty = document.counterparty()
    limit = credit_limit_of(counterparty) if counterparty is not None else None
    outstanding = outstanding_for(counterparty) if counterparty is not None else zero()
    projected = outstanding + to_decimal(document.total or 0)

    return {
        'counterparty': counterparty,
        'limit': limit,
        'outstanding': outstanding,
        'projected': projected,
        'exceeded': limit is not None and projected > limit,
    }


def ensure_within_credit_limit(document, override=False):
    """Refuse posting `document` when it would take the counterparty past its limit.

    `override` is the administrator's deliberate decision to exceed the limit; it
    is checked here rather than in the route so every caller — the REST API, an
    MCP tool, a script — has the same rule.
    """
    check = credit_check(document)
    if not check['exceeded']:
        return check

    counterparty = check['counterparty']
    name = getattr(counterparty, 'name', 'this counterparty')
    label = document.document_number() if hasattr(document, 'document_number') else 'document'

    if override:
        require_admin()
        return check

    raise CreditLimitExceeded(
        f"Posting {label} would take {name} to {money_str(check['projected'])}, above "
        f"their credit limit of {money_str(check['limit'])}. An administrator can post "
        "it anyway.",
        check,
    )
