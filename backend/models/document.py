"""Shared behaviour of the documents the ledger is built from.

An invoice and a bill are the same accounting object seen from two sides: a
header, a set of priced lines, the currency the counterparty printed them in, and
the payments that reduce what is still owed. The rules therefore live here once —
how a line total is computed, how the header's totals and balance follow from its
lines and payments, how the document's own currency is converted to the ledger's,
and how all of that is kept in step while a flush is in progress.
`Invoice`/`InvoiceLine` and `Bill`/`BillLine` declare only what actually differs:
their line and payment models and the relationships that tie them to a
counterparty.

Everything that reads a document's lines goes through `DocumentMixin.all_lines`
and `DocumentMixin.all_payments`, so the totals, the tax breakdown and the
ledger entry can never describe different sets of lines — a line added to or
removed from a posted document would otherwise leave one of them out of step.

Lines are always kept in the document's own currency, exactly as the customer or
vendor printed them, and rounded to *that* currency's minor unit: cents for a
dollar, whole yen for a yen, thousandths for a dinar (F-20). `to_base` converts to
the ledger's functional currency, and every amount that reaches the ledger goes
through it — so a bill in euros still debits an expense in dollars and a document
in the ledger's own currency converts at a factor of one.

A document's status is the ledger's view of it, not a label the caller may set:
`LEDGER_STATUSES` are the statuses that own a posting, `EDITABLE_STATUSES` the
one status in which the document may still be changed. Everything that derives a
number from documents — the customer and vendor balances here, the aging reports
— filters on the former, so a draft never shows up as money owed.
"""

from datetime import timedelta
from decimal import Decimal

from sqlalchemy import inspect
from sqlalchemy.orm import validates

from ..extensions import db
from ..utils.currency import get_base_currency, normalize_currency
from ..utils.money import to_money, zero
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

#: How a document's exchange rate was obtained. The rate on a foreign document is
#: usually not printed by the counterparty, so it is either taken from the bank or
#: card statement that settled it, entered by hand, or estimated while waiting for
#: the statement.
RATE_SOURCES = ('manual', 'statement', 'estimated')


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
    #: Backref from this line to its header: `invoice` or `bill`.
    document_backref = None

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

    def document(self):
        """The header this line belongs to, if it has been attached yet."""
        return getattr(self, self.document_backref, None)

    def currency(self, currency=None):
        """The currency this line's amounts are denominated in.

        The header's currency is threaded through explicitly by everything that
        has the header in hand, because asking for it here would lazy-load the
        relationship — and a lazy load during a flush or a serialization triggers
        an autoflush, which re-enters the document preparation that is asking. The
        fallback exists for a line used on its own.
        """
        if currency:
            return currency
        document = self.document()
        return document.document_currency() if document is not None else get_base_currency()

    def rounded_line_total(self, currency=None):
        """Quantity times price, rounded to the document currency's minor unit.

        Rounded once, because the amount the document shows is the amount the
        ledger posts and the amount the tax is computed on (F-20). This is the
        reading form: it does not touch the mapped `line_total`, so a caller that
        only wants the figure (the tax breakdown, a serializer) cannot mark the
        row dirty and set off an autoflush in the middle of a lazy load.
        """
        return to_money(
            Decimal(str(self.quantity)) * Decimal(str(self.unit_amount())),
            self.currency(currency),
        )

    def calculate_line_total(self, currency=None):
        """Store the rounded line total and return it."""
        self.line_total = self.rounded_line_total(currency)
        return self.line_total

    def tax_amounts(self, currency=None):
        """`(tax, amount)` for every tax on this line, in the document's currency.

        The tax is computed on the *rounded* line total, so the base the document
        shows is the base the tax was worked out on — the old code multiplied the
        unrounded quantity times price and could tax a sub-cent figure nothing on the
        document ever displayed (F-20).
        """
        own_currency = self.currency(currency)
        subtotal = self.rounded_line_total(own_currency)
        return [
            (tax, to_money(subtotal * Decimal(str(tax.rate)), own_currency))
            for tax in self.taxes or ()
        ]

    def calculate_tax_amount(self, currency=None):
        return sum(
            (amount for _tax, amount in self.tax_amounts(currency)), Decimal('0.00')
        )

    def prefill_from_item(self, item):
        """Fill the fields the caller left blank from the item being billed."""
        if not self.description and not self.was_provided('description'):
            self.description = item.description
        if self.unit_amount() is None:
            setattr(self, self.unit_amount_field, item.price)
        if not self.account_id and getattr(item, self.item_account_field):
            self.account_id = getattr(item, self.item_account_field)


class CurrencyMixin:
    """A header whose own amounts may be in a currency other than the ledger's.

    A document is printed in the counterparty's currency and posted in the
    ledger's. This mixin owns that difference once — the stored currency, the rate
    that converts between them, the totals in the document's own currency next to
    the converted ones, and the per-tax breakdown in either unit — so invoices,
    bills and credit notes all convert the same way.

    Every amount that reaches the ledger goes through `to_base`, which rounds in
    the document's currency first (the figure the document shows) and again in
    the ledger's minor unit (the figure the ledger can hold), so a posted entry
    balances to the cent whatever the rate.
    """

    # Currency the document is denominated in and the rate used to convert it to
    # the ledger's functional currency. A document in the ledger's own currency
    # always converts at a factor of one. The rate is stored at full precision and
    # only the converted amounts are rounded, so re-reading a document always
    # reproduces the same totals. A foreign document may be saved with no rate yet
    # — the statement that reveals it often arrives later — and posting it refuses
    # until one is entered.
    currency = db.Column(db.String(3), nullable=False, default='USD')
    exchange_rate = db.Column(db.Numeric(precision=20, scale=10), nullable=True)
    rate_source = db.Column(db.String(20), default='manual')
    rate_date = db.Column(db.Date)
    # The same totals as the counterparty printed them, next to the converted ones
    # the ledger is built from.
    currency_subtotal = db.Column(db.Numeric(precision=20, scale=4), default=0.0)
    currency_tax = db.Column(db.Numeric(precision=20, scale=4), default=0.0)
    currency_total = db.Column(db.Numeric(precision=20, scale=4), default=0.0)

    @validates('currency')
    def normalize_currency_code(self, key, value):
        """Store the code in the upper case form the rest of the app compares against."""
        if isinstance(value, str) and value.strip():
            return value.strip().upper()
        return value

    def document_currency(self):
        """The currency this document's own amounts are denominated in."""
        if self.currency:
            return normalize_currency(self.currency)
        return get_base_currency()

    @property
    def base_currency(self):
        """The ledger's functional currency, shown next to a foreign document's own."""
        return get_base_currency()

    def currency_factor(self):
        """The rate to convert at, treating an unknown rate as a placeholder of one.

        A foreign draft without a rate still has to show a total; it is marked as
        provisional in the UI and cannot be posted until a real rate is entered.
        """
        if self.exchange_rate is None:
            return Decimal('1')
        return Decimal(str(self.exchange_rate))

    def to_base(self, amount):
        """Convert an amount in this document's currency to the functional currency.

        The amount is rounded in its own currency first — that is the figure the
        document shows — and again after conversion, in the ledger's minor unit, so
        the entry balances to the smallest unit the ledger can represent.
        """
        own_currency = self.document_currency()
        return to_money(to_money(amount, own_currency) * self.currency_factor(), get_base_currency())

    def record_currency_totals(self, lines):
        """Store the totals in the document's own currency.

        Kept next to the converted ones so the printed document and the ledger can
        each be read in their own unit, and so a re-read reproduces both.
        """
        own_currency = self.document_currency()
        subtotal = sum(
            (line.calculate_line_total(own_currency) for line in lines), Decimal('0.00')
        )
        tax = sum(
            (line.calculate_tax_amount(own_currency) for line in lines), Decimal('0.00')
        )
        self.currency_subtotal = subtotal
        self.currency_tax = tax
        self.currency_total = subtotal + tax

    def base_tax_total(self, line):
        """The tax on `line`, converted to the functional currency."""
        return sum(
            (self.to_base(amount) for _tax, amount in line.tax_amounts(self.document_currency())),
            Decimal('0.00'),
        )

    def base_totals(self, lines):
        """Subtotal, tax and total in the functional currency.

        Each line is converted and then summed, rather than converting the summed
        total: the header total is then exactly the sum of the debits the ledger
        entry posts, so the entry balances to the cent whatever the rate.
        """
        own_currency = self.document_currency()
        subtotal = sum(
            (self.to_base(line.calculate_line_total(own_currency)) for line in lines),
            Decimal('0.00'),
        )
        tax = sum((self.base_tax_total(line) for line in lines), Decimal('0.00'))
        return subtotal, tax, subtotal + tax

    @property
    def tax_breakdown(self):
        """Per-tax totals of this document's lines, in the functional currency.

        Amounts are converted per line and then grouped, so the breakdown adds up
        to the same tax total the ledger entry posts for those taxes.
        """
        own_currency = self.document_currency()
        breakdown = {}
        for line in self.all_lines():
            for tax, line_tax_amount in line.tax_amounts(own_currency):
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

    @property
    def currency_tax_breakdown(self):
        """Per-tax totals in the document's own currency, for the printed document.

        `tax_breakdown` is in the ledger's currency because that is what gets
        posted. A document handed to a customer or received from a vendor has to
        add up in *its* currency, so the same grouping is offered unconverted
        rather than leaving a print view to scale the ledger figures back.
        """
        own_currency = self.document_currency()
        breakdown = {}
        for line in self.all_lines():
            for tax, line_tax_amount in line.tax_amounts(own_currency):
                if tax.id in breakdown:
                    breakdown[tax.id]['amount'] += line_tax_amount
                else:
                    breakdown[tax.id] = {
                        'id': tax.id,
                        'name': tax.name,
                        'amount': line_tax_amount,
                    }
        return [
            breakdown[tax_id]
            for tax_id in sorted(breakdown, key=lambda tid: breakdown[tid]['name'])
        ]

    def apply_currency_defaults(self, counterparty=None):
        """Normalise the currency and the rate before the totals are calculated.

        The currency defaults to the counterparty's, so a vendor that bills in
        euros does not have to be set on every bill by hand, and a document in the
        ledger's own currency always converts at a factor of one — the rate column
        is only meaningful for a foreign one.
        """
        if not self.currency:
            self.currency = counterparty.currency if counterparty else None
        self.currency = normalize_currency(self.currency)
        self.rate_source = self.rate_source or 'manual'

        if self.currency == get_base_currency():
            self.exchange_rate = Decimal('1')
        elif self.exchange_rate is not None and Decimal(str(self.exchange_rate)) <= 0:
            # Nothing sensible to convert with; treat it as "not known yet" so the
            # document can still be saved as a draft.
            self.exchange_rate = None

        if self.rate_date is None:
            self.rate_date = self.issue_date


class LineCollectionMixin:
    """A header whose lines may still be pending in the session.

    Everything that reads a document's lines goes through `all_lines`, so the
    totals, the tax breakdown and the ledger entry can never describe different
    sets of lines — a line added to or removed from a posted document would
    otherwise leave one of them out of step.
    """

    #: Model holding this document's lines, and the relationship on that model
    #: pointing back at this document (`invoice` / `bill` / `credit_note`).
    line_model = None
    document_relationship = None

    @classmethod
    def line_fk(cls):
        """Column on the line model that points back at this document."""
        return _foreign_key(cls.line_model, cls.document_relationship)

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


class DocumentMixin(LineCollectionMixin, CurrencyMixin):
    """A header whose totals, balance and ledger entry follow from its lines."""

    #: Model holding this document's payments.
    payment_model = None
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

    def applied_credits_total(self):
        """What posted credit notes have taken off this document.

        Zero for a document type nothing can credit. Invoices override it, because
        a credit note is how a posted invoice is corrected without erasing it: the
        note posts its own entry and settles part of the receivable the invoice
        raised.
        """
        return zero()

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
        # posted the payments and the credits recorded against it decide how much
        # is still outstanding.
        if self.status == 'cancelled':
            self.balance = Decimal('0.00')
            return self.total

        payments = self.all_payments()
        credited = self.applied_credits_total()
        settled = sum(payment.amount for payment in payments) + credited

        if self.status == 'paid' and not payments and credited == zero():
            # Completed without a payment record, e.g. a zero-value document.
            self.balance = Decimal('0.00')
        elif (
            not payments and credited == zero()
            and (self.status == 'draft' or self.status is None)
        ):
            self.balance = self.total
        else:
            self.balance = max(self.total - settled, Decimal('0.00'))

        # `paid` follows from what was actually recorded — a payment or a credit
        # note — never from a balance that merely reads zero: a document is
        # completed by settlements that cover its total, not by editing its total
        # down to nothing.
        if (
            (payments or credited)
            and settled >= self.total
            and self.total > 0
            and self.status != 'draft'
        ):
            self.status = 'paid'

        return self.total

    def prepare_document(self):
        """Normalise the header before its totals are recalculated.

        Documents that derive a reference (such as the invoice number) override
        this and call `super()`.
        """
        if self.due_date is None and self.issue_date is not None:
            self.due_date = self.default_due_date()
        self.apply_currency_defaults(self.counterparty())

    def terms_days(self):
        """How many days this document gives the counterparty to pay (M-16).

        The customer's or vendor's own terms win, then the installation's default,
        so a due date follows from the party the document is with rather than from
        a constant nobody can see.
        """
        from ..utils.configuration import effective_payment_terms

        return effective_payment_terms(self.counterparty())

    def default_due_date(self):
        """The date this document falls due, counted from its issue date."""
        return self.issue_date + timedelta(days=self.terms_days())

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
            document = _parent_document(session, obj, document_cls)
            prepare_line(session, obj, document)
            documents.add(document)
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


def prepare_line(session, line, document=None):
    """Fill a line from its item, then price it.

    The item is resolved through the relationship or, for a line built from a
    bare `item_id`, from the session — both are valid ways to attach one. The
    document's currency is passed in rather than looked up, so pricing a line
    never has to lazy-load the header it belongs to.
    """
    item = line.item
    if item is None and line.item_id:
        with session.no_autoflush:
            item = session.get(Item, line.item_id)
    if item:
        line.prefill_from_item(item)
    line.calculate_line_total(
        document.document_currency() if document is not None else None
    )


def _parent_document(session, obj, document_cls):
    """The document a line or payment belongs to, loaded through its key if needed."""
    document = getattr(obj, document_cls.document_relationship)
    if document is None:
        fk = getattr(obj, document_cls.line_fk())
        if fk is not None:
            document = session.get(document_cls, fk)
    return document


def _open_credits(counterparty):
    """The open credit notes a customer holds, in the ledger's currency.

    An invoice flush recalculates the counterparty's balance from its documents,
    so the credits have to be subtracted here as well as in
    `invoice_service.update_customer_balance` — otherwise posting an invoice for a
    customer who holds a credit would hand the credit back. A vendor has no credit
    notes, so this is zero for them.
    """
    from .credit_note import credit_note_balance

    return credit_note_balance(counterparty)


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
        ) - _open_credits(counterparty)
