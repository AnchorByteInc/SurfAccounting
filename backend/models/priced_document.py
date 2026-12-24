"""Documents that are priced but never posted (M-14).

A quote and a purchase order are the same accounting object as an invoice and a
bill seen one step earlier: a counterparty, a set of priced lines, a currency and
a total, and *no ledger entry at all*. Nothing about them is money yet — a quote
is an offer and an order is a request — so they share the pricing and the currency
conversion with the documents the ledger is built from, and none of the posting,
the payments or the counterparty balance.

Keeping that split here is what stops the pricing rules from being copied: a line
is priced by `DocumentLineMixin` (quantity times price, rounded once in the
document's own currency, then converted), and a header's subtotal, tax and total
come from `CurrencyMixin.base_totals`, exactly as an invoice's do. When a quote is
turned into an invoice the totals therefore carry over unchanged rather than being
recomputed by a second implementation.
"""

from datetime import date, timedelta

from ..extensions import db
from ..utils.configuration import document_prefix
from ..utils.money import to_decimal
from .document import CurrencyMixin, LineCollectionMixin, _parent_document, prepare_line
from .document_sequence import DocumentSequence


class PricedDocumentMixin(LineCollectionMixin, CurrencyMixin):
    """A document with priced lines that is not (yet) part of the ledger."""

    #: The only status in which the document may still be changed. Once it has
    #: been sent to the counterparty it is a record of what was offered or
    #: ordered, so a change is a new document rather than an edit.
    editable_statuses = ('draft',)

    #: Relationship to the customer (quote) or vendor (purchase order).
    counterparty_relationship = None
    #: Column holding the number this document is known by.
    number_field = None
    #: Column holding the number, so the counter can be seeded from what exists.
    number_column = None
    #: Key into `utils.configuration.DEFAULT_PREFIXES`.
    prefix_kind = None
    #: Column holding the date the document was raised on.
    issue_date_field = 'issue_date'

    def document_number(self):
        """This document's own number, as printed on it."""
        return getattr(self, self.number_field)

    def is_editable(self):
        """True while the document may still be changed through the API."""
        return self.status in self.editable_statuses

    def counterparty(self):
        """The customer or vendor this document belongs to."""
        counterparty = getattr(self, self.counterparty_relationship)
        if counterparty is None:
            fk = getattr(self, self.counterparty_relationship + '_id', None)
            if fk is not None:
                counterparty = db.session.get(self.counterparty_model(), fk)
        return counterparty

    @classmethod
    def counterparty_model(cls):
        """The customer or vendor model that owns documents of this kind."""
        from sqlalchemy import inspect

        return inspect(cls).relationships[cls.counterparty_relationship].mapper.class_

    def issue_date_value(self):
        """The date this document was raised on, defaulting to today."""
        return getattr(self, self.issue_date_field) or date.today()

    def prepare_document(self):
        """Number the document, default its currency and its issue date."""
        if getattr(self, self.issue_date_field) is None:
            setattr(self, self.issue_date_field, date.today())

        # `CurrencyMixin` dates the exchange rate with the document's issue date,
        # and a purchase order calls that date `order_date`, so it is set here
        # rather than left to a name the shared code cannot know.
        if self.rate_date is None:
            self.rate_date = self.issue_date_value()

        self.apply_currency_defaults(self.counterparty())
        self.number_document()

    def number_document(self):
        """Assign this document's number from the installation's own series."""
        current = getattr(self, self.number_field)
        prefix = document_prefix(self.prefix_kind)

        if current:
            # A number the caller supplied is kept — a quote imported from another
            # system has one already — and the counter is moved past it, so the
            # next document this application numbers cannot collide with it.
            supplied_prefix, _, suffix = current.partition('-')
            if supplied_prefix == prefix and suffix.isdigit():
                DocumentSequence.reserve(prefix, int(suffix))
            return

        with db.session.no_autoflush:
            number = DocumentSequence.next_number(prefix, self._highest_number)
        setattr(self, self.number_field, f'{prefix}-{number:04d}')

    @classmethod
    def _highest_number(cls):
        """The highest number the documents of this kind already carry."""
        column = getattr(cls, cls.number_column)
        prefix = document_prefix(cls.prefix_kind)
        with db.session.no_autoflush:
            numbers = db.session.query(column).filter(column.like(f'{prefix}-%')).all()

        highest = 0
        for (number,) in numbers:
            try:
                highest = max(highest, int(number.split('-')[-1]))
            except (AttributeError, ValueError, IndexError):
                continue
        return highest

    def calculate_totals(self):
        """Recalculate subtotal, tax and total from the lines."""
        lines = self.all_lines()
        self.record_currency_totals(lines)
        self.subtotal, self.tax, self.total = self.base_totals(lines)
        return self.total

    def terms_days(self):
        """How many days this document gives the counterparty to pay (M-16)."""
        from ..utils.configuration import effective_payment_terms

        return effective_payment_terms(self.counterparty())

    def due_date_from(self, issue_date=None):
        """The date this document's terms fall due, counted from its issue date."""
        return (issue_date or self.issue_date_value()) + timedelta(days=self.terms_days())


def prepare_priced_documents(session, document_cls):
    """Price every line and recalculate every document a flush touches.

    Registered as a `before_flush` listener by each priced document model. It is
    the same shape as `models.document.prepare_documents` minus everything that
    concerns the ledger: there are no payments, no posting and no counterparty
    balance to keep in step.
    """
    documents = set()

    for obj in session.new | session.dirty:
        if isinstance(obj, document_cls.line_model):
            document = _parent_document(session, obj, document_cls)
            prepare_line(session, obj, document)
            documents.add(document)
        elif isinstance(obj, document_cls):
            # A template that is not numbered or dated (a recurring document) has
            # nothing to prepare beyond its lines.
            prepare = getattr(obj, 'prepare_document', None)
            if prepare is not None:
                prepare()
            documents.add(obj)

    for obj in session.deleted:
        if isinstance(obj, document_cls.line_model):
            documents.add(_parent_document(session, obj, document_cls))

    documents.discard(None)

    for document in documents:
        if document in session.deleted:
            continue
        calculate = getattr(document, 'calculate_totals', None)
        if calculate is not None:
            calculate()


def copy_lines(source_lines, target, unit_amount_field='unit_price', account_field='account_id'):
    """Copy priced lines from a quote or order onto the document it becomes.

    Returns the new lines, unsaved, so the caller adds them in the same
    transaction. The description, quantity, price, account, item and taxes carry
    over, which is the whole point of converting rather than retyping: the invoice
    the customer is sent prices the same lines the quote offered them.
    """
    copied = []
    for line in source_lines:
        new_line = target.line_model(
            description=line.description,
            quantity=line.quantity,
            item_id=line.item_id,
            # `unit_amount()` is the accessor the line already has for a price
            # column that is called `unit_price` on one document and `unit_cost` on
            # another, so one copy serves a quote and an order alike.
            **{unit_amount_field: line.unit_amount()},
        )
        setattr(new_line, account_field, line.account_id)
        new_line.taxes = list(line.taxes)
        new_line.line_total = to_decimal(line.line_total or 0)
        # The source document already decided what is taxed on this line, including
        # the decision to charge no tax where the item carries one. Saying so keeps
        # the item-default pre-fill from adding a tax the counterparty was never
        # quoted.
        new_line.explicit_fields = frozenset({'taxes'})
        copied.append(new_line)
    return copied
