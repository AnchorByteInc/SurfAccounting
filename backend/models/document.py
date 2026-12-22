"""Shared behaviour of the documents the ledger is built from.

An invoice and a bill are the same accounting object seen from two sides: a
header, a set of priced lines, and the payments that reduce what is still owed.
The rules therefore live here once — how a line total is computed, how the
header's totals and balance follow from its lines and payments, and how all of
that is kept in step while a flush is in progress. `Invoice`/`InvoiceLine` and
`Bill`/`BillLine` declare only what actually differs: their line and payment
models and the relationships that tie them to a counterparty.

Everything that reads a document's lines goes through `DocumentMixin.all_lines`
and `DocumentMixin.all_payments`, so the totals, the tax breakdown and the
ledger entry can never describe different sets of lines — a line added to or
removed from a posted document would otherwise leave one of them out of step.

Lines are always kept in the document's own currency, exactly as the customer or
vendor printed them. `DocumentMixin.to_base` converts to the ledger's functional
currency, and every amount that reaches the ledger goes through it — so a bill in
euros still debits an expense in dollars and a document in the ledger's own
currency converts at a factor of one.

A document's status is the ledger's view of it, not a label the caller may set:
`LEDGER_STATUSES` are the statuses that own a posting, `EDITABLE_STATUSES` the
one status in which the document may still be changed. Everything that derives a
number from documents — the customer and vendor balances here, the aging reports
— filters on the former, so a draft never shows up as money owed.
"""

from decimal import Decimal

from sqlalchemy import inspect

from ..extensions import db
from ..utils.money import to_decimal
from .item import Item

#: Statuses in which a document has been posted to the ledger. These are the ones
#: that count towards the customer/vendor balance and the aging reports: a draft
#: is not a receivable or a payable yet, and a cancelled document is neither any
#: more.
LEDGER_STATUSES = ('approved', 'sent', 'paid', 'overdue')

#: Statuses in which a document may still be changed. Once it is posted its lines
#: are in the ledger, so a correction is a void plus a new document rather than
#: an edit that silently restates a period that was already reported on.
EDITABLE_STATUSES = ('draft',)


def _relationship(model, name):
    """The mapped relationship `name` on `model`."""
    return inspect(model).relationships[name]


def _foreign_key(model, relationship_name):
    """Column on `model` holding the foreign key of the given relationship."""
    return next(iter(_relationship(model, relationship_name).local_columns)).key


class DocumentLineMixin:
    """One priced line of an `Invoice` or a `Bill`."""

    #: Column holding the price per unit: `unit_price` on invoices, `unit_cost`
    #: on bills.
    unit_amount_field = None
    #: Column on `Item` that a blank account is filled from: `income_account_id`
    #: on invoices, `expense_account_id` on bills.
    item_account_field = None

    #: Fields the API caller supplied explicitly. Transient (never persisted),
    #: recorded by the schema that loads the line so the item defaults below do
    #: not overwrite an intentionally blank value such as an empty tax list.
    explicit_fields = frozenset()

    def was_provided(self, field_name):
        """True when the API caller supplied `field_name` explicitly for this line."""
        return field_name in self.explicit_fields

    def unit_amount(self):
        """The price per unit, whatever this document calls the column."""
        return getattr(self, self.unit_amount_field)

    def calculate_line_total(self):
        self.line_total = (
            Decimal(str(self.quantity)) * Decimal(str(self.unit_amount()))
        ).quantize(Decimal('0.01'))
        return self.line_total

    def tax_amounts(self):
        """`(tax, amount)` for every tax on this line, in the document's currency.

        The ledger entry and the tax breakdown both read this, so the amount a
        tax contributes to the document total is the amount that gets posted.
        """
        subtotal = Decimal(str(self.quantity)) * Decimal(str(self.unit_amount()))
        return [
            (tax, (subtotal * Decimal(str(tax.rate))).quantize(Decimal('0.01')))
            for tax in self.taxes or ()
        ]

    def calculate_tax_amount(self):
        return sum((amount for _tax, amount in self.tax_amounts()), Decimal('0.00'))

    def prefill_from_item(self, item):
        """Fill the fields the caller left blank from the item being billed."""
        if not self.description and not self.was_provided('description'):
            self.description = item.description
        if self.unit_amount() is None:
            setattr(self, self.unit_amount_field, item.price)
        if not self.account_id and getattr(item, self.item_account_field):
            self.account_id = getattr(item, self.item_account_field)


class DocumentMixin:
    """A header whose totals, balance and ledger entry follow from its lines."""

    #: Model holding this document's lines, and the model holding its payments.
    line_model = None
    payment_model = None
    #: Relationship on the line and payment models that points back at this
    #: document (`invoice` / `bill`).
    document_relationship = None
    #: Relationship to the customer (invoice) or vendor (bill) that owns it.
    counterparty_relationship = None
    #: Column holding the number this document is known by (`invoice_number` /
    #: `bill_number`), so messages and ledger references can be built generically.
    number_field = None

    def document_number(self):
        """This document's own number, as printed on it."""
        return getattr(self, self.number_field)

    def is_editable(self):
        """True while the document may still be changed through the API."""
        return self.status in EDITABLE_STATUSES

    @classmethod
    def line_fk(cls):
        """Column on the line model that points back at this document."""
        return _foreign_key(cls.line_model, cls.document_relationship)

    @classmethod
    def payment_fk(cls):
        """Column on the payment model that points back at this document."""
        return _foreign_key(cls.payment_model, cls.document_relationship)

    @classmethod
    def counterparty_fk(cls):
        """Column on this document that points at its customer or vendor."""
        return _foreign_key(cls, cls.counterparty_relationship)

    @classmethod
    def counterparty_model(cls):
        """The customer or vendor model that owns documents of this kind."""
        return _relationship(cls, cls.counterparty_relationship).mapper.class_

    def counterparty(self):
        """The customer or vendor this document belongs to."""
        counterparty = getattr(self, self.counterparty_relationship)
        if counterparty is None:
            fk = getattr(self, self.counterparty_fk())
            if fk is not None:
                counterparty = db.session.get(self.counterparty_model(), fk)
        return counterparty

    def all_lines(self):
        """This document's lines: the loaded collection plus any pending in the session.

        Lines about to be deleted are left out, so a document always reports the
        lines it is going to have once the flush is done.
        """
        lines = list(self.lines)
        for obj in db.session.new:
            if (
                isinstance(obj, self.line_model)
                and (getattr(obj, self.document_relationship) is self
                     or (self.id and getattr(obj, self.line_fk()) == self.id))
                and obj not in lines
            ):
                lines.append(obj)
        return [line for line in lines if line not in db.session.deleted]

    def all_payments(self):
        """The payments recorded against this document, including pending ones."""
        payments = []
        if self.id:
            with db.session.no_autoflush:
                payments = db.session.query(self.payment_model).filter_by(
                    **{self.payment_fk(): self.id}
                ).all()
        for obj in db.session.new:
            if (
                isinstance(obj, self.payment_model)
                and (getattr(obj, self.document_relationship) is self
                     or (self.id and getattr(obj, self.payment_fk()) == self.id))
                and obj not in payments
            ):
                payments.append(obj)
        return [payment for payment in payments if payment not in db.session.deleted]

    def currency_factor(self):
        """Multiplier from this document's currency to the functional currency.

        One for a document already in the ledger's currency; a foreign document
        overrides it with its exchange rate.
        """
        return Decimal('1')

    def to_base(self, amount):
        """Convert an amount in this document's currency to the functional currency."""
        return to_decimal(to_decimal(amount) * self.currency_factor())

    def record_currency_totals(self, lines):
        """Store the totals in the document's own currency.

        Only documents that can differ from the ledger's currency keep them; for
        everything else the functional totals below are the whole story.
        """

    def base_tax_total(self, line):
        """The tax on `line`, converted to the functional currency."""
        return sum(
            (self.to_base(amount) for _tax, amount in line.tax_amounts()),
            Decimal('0.00'),
        )

    def base_totals(self, lines):
        """Subtotal, tax and total in the functional currency.

        Each line is converted and then summed, rather than converting the summed
        total: the header total is then exactly the sum of the debits the ledger
        entry posts, so the entry balances to the cent whatever the rate.
        """
        subtotal = sum(
            (self.to_base(line.calculate_line_total()) for line in lines),
            Decimal('0.00'),
        )
        tax = sum((self.base_tax_total(line) for line in lines), Decimal('0.00'))
        return subtotal, tax, subtotal + tax

    def calculate_totals(self):
        """Recalculate subtotal, tax, total and the outstanding balance."""
        lines = self.all_lines()

        # A posted document may carry its total without any lines (imported data,
        # or an invoice issued for documentation only): keep that total and only
        # refresh the balance from the payments.
        preserve_existing_totals = (
            not lines and self.total and Decimal(str(self.total)) > 0
            and self.status != 'draft'
        )
        if not preserve_existing_totals:
            self.record_currency_totals(lines)
            self.subtotal, self.tax, self.total = self.base_totals(lines)

        # A cancelled document owes nothing; a draft follows its total, and once
        # posted the recorded payments decide how much is still outstanding.
        if self.status == 'cancelled':
            self.balance = Decimal('0.00')
            return self.total

        payments = self.all_payments()
        total_paid = sum(payment.amount for payment in payments)

        if self.status == 'paid' and not payments:
            # Completed without a payment record, e.g. a zero-value document.
            self.balance = Decimal('0.00')
        elif not payments and (self.status == 'draft' or self.status is None):
            self.balance = self.total
        else:
            self.balance = max(self.total - total_paid, Decimal('0.00'))

        # `paid` follows from money that was actually recorded, never from a
        # balance that merely reads zero: a document is completed by payments
        # that cover its total, not by editing its total down to nothing.
        if payments and total_paid >= self.total and self.total > 0 and self.status != 'draft':
            self.status = 'paid'

        return self.total

    @property
    def tax_breakdown(self):
        """Per-tax totals of this document's lines, in the functional currency.

        Amounts are converted per line and then grouped, so the breakdown adds up
        to the same tax total the ledger entry posts for those taxes.
        """
        breakdown = {}
        for line in self.all_lines():
            for tax, line_tax_amount in line.tax_amounts():
                tax_amount = self.to_base(line_tax_amount)
                if tax.id in breakdown:
                    breakdown[tax.id]['amount'] += tax_amount
                else:
                    breakdown[tax.id] = {
                        'id': tax.id,
                        'name': tax.name,
                        'amount': tax_amount,
                        'asset_account_id': tax.asset_account_id,
                        'liability_account_id': tax.liability_account_id,
                    }
        return [
            breakdown[tax_id]
            for tax_id in sorted(breakdown, key=lambda tid: breakdown[tid]['name'])
        ]

    def prepare_document(self):
        """Normalise the header before its totals are recalculated.

        Documents that derive a reference (such as the invoice number) override
        this; bills are numbered by the party issuing them.
        """

    def sync_ledger(self, delete=False):
        """Post this document to the ledger, or remove its entry when `delete`.

        Both document models override this with the ledger entry their own
        service builds; the default is the no-op that a document type without a
        posting rule would inherit.
        """


def prepare_documents(session, document_cls):
    """Bring every document a flush touches back into a consistent state.

    Registered as a `before_flush` listener by each document model. It collects
    the documents and counterparties affected by whatever lines and payments the
    flush is about to write, then recalculates their totals, balances and ledger
    entries.
    """
    documents = set()
    counterparties = set()

    for obj in session.new | session.dirty:
        if isinstance(obj, document_cls.line_model):
            _prepare_line(session, obj)
            documents.add(_parent_document(session, obj, document_cls))
        elif isinstance(obj, document_cls):
            obj.prepare_document()
            documents.add(obj)
        elif isinstance(obj, document_cls.payment_model):
            documents.add(_parent_document(session, obj, document_cls))
            counterparties.add(getattr(obj, document_cls.counterparty_relationship))

    for obj in session.deleted:
        if isinstance(obj, document_cls):
            counterparties.add(obj.counterparty())
        elif isinstance(obj, document_cls.payment_model):
            documents.add(_parent_document(session, obj, document_cls))
            counterparties.add(getattr(obj, document_cls.counterparty_relationship))
        elif isinstance(obj, document_cls.line_model):
            documents.add(_parent_document(session, obj, document_cls))

    documents.discard(None)
    counterparties.discard(None)

    for obj in session.deleted:
        if isinstance(obj, document_cls):
            with session.no_autoflush:
                obj.sync_ledger(delete=True)

    for document in documents:
        if document in session.deleted:
            continue
        document.calculate_totals()
        counterparties.add(document.counterparty())
        if document.id:
            with session.no_autoflush:
                document.sync_ledger()

    counterparties.discard(None)
    for counterparty in counterparties:
        if counterparty not in session.deleted:
            _recalculate_balance(session, counterparty, document_cls)


def _prepare_line(session, line):
    """Fill a line from its item, then price it.

    The item is resolved through the relationship or, for a line built from a
    bare `item_id`, from the session — both are valid ways to attach one.
    """
    item = line.item
    if item is None and line.item_id:
        with session.no_autoflush:
            item = session.get(Item, line.item_id)
    if item:
        line.prefill_from_item(item)
    line.calculate_line_total()


def _parent_document(session, obj, document_cls):
    """The document a line or payment belongs to, loaded through its key if needed."""
    document = getattr(obj, document_cls.document_relationship)
    if document is None:
        fk = getattr(obj, document_cls.line_fk())
        if fk is not None:
            document = session.get(document_cls, fk)
    return document


def _recalculate_balance(session, counterparty, document_cls):
    """Set the counterparty's balance to the sum of its open documents."""
    collection = _relationship(
        document_cls, document_cls.counterparty_relationship
    ).back_populates

    with session.no_autoflush:
        documents = list(getattr(counterparty, collection))
        for obj in session.new:
            if (
                isinstance(obj, document_cls)
                and (getattr(obj, document_cls.counterparty_relationship) is counterparty
                     or getattr(obj, document_cls.counterparty_fk()) == counterparty.id)
                and obj not in documents
            ):
                documents.append(obj)

        counterparty.balance = sum(
            document.balance
            for document in documents
            if document.status in LEDGER_STATUSES and document not in session.deleted
        )
