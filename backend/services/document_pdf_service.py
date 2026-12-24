"""The printed form of an invoice, a bill and a credit note (M-07).

`send_invoice()` records that a document reached the customer; this module is
what the customer actually receives. It is built from the same rows the ledger
posted — the lines, their taxes, the totals and the balance — so the page a
customer prints and the entry an accountant reads cannot disagree.

Three document types share one layout, because they are one layout: a heading
with the business on the left and the document's own number, dates and status on
the right; the counterparty; the priced lines; the totals; and the free text the
document carries. What differs is only which rows the totals block ends with and
whether a due date or a status is printed at all, and that is the whole of what
the three public functions below say.

Money is printed for a person, not for the API: thousands separators and exactly
as many decimals as the currency has minor units (F-20), so a JPY document shows
whole yen and a BHD one three decimals. It stays a `Decimal` until the string is
formatted, and the currency code is printed once, in the heading — a column of
figures with a code after every one of them is a column nobody can read.
"""

from decimal import Decimal

from flask import current_app

from ..models.settings import Settings
from ..utils.currency import get_base_currency
from ..utils.money import minor_units, to_money
from ..utils.pdf import PdfDocument, string_width

#: Margins and spacing, in points, measured from the top-left corner of the page.
LEFT_MARGIN = 50.0
RIGHT_MARGIN = 50.0
TOP_MARGIN = 50.0
#: Room left at the bottom for the footer, which is drawn after the content.
BOTTOM_MARGIN = 70.0
#: The height of one row of the line table.
ROW_HEIGHT = 15.0

#: The line table's columns: `(heading, x, alignment, width)`. `x` is the left
#: edge of a left-aligned column and the right edge of a right-aligned one, which
#: is what lines a column of figures up on its last digit. `None` means the right
#: margin, which depends on the page size and is filled in by the layout.
LINE_COLUMNS = (
    ('Description', LEFT_MARGIN, 'left', 235.0),
    ('Qty', 345.0, 'right', 50.0),
    ('Unit price', 430.0, 'right', 80.0),
    ('Tax', 480.0, 'right', 45.0),
    ('Amount', None, 'right', 80.0),
)


def invoice_pdf(invoice):
    """The invoice as a PDF, in the currency the customer was billed in."""
    layout = _DocumentLayout(invoice, 'INVOICE')
    layout.heading(invoice.issue_date, due_date=invoice.due_date, show_status=True)
    layout.counterparty('Billed to', invoice.customer)
    layout.line_table()

    rows, total = _total_rows(invoice)
    balance = _own_balance(invoice)
    rows.append(('Total', total, True))
    # What has been settled and what is still owed are the two figures a customer
    # looks for, so both are printed even when one of them is zero.
    rows.append(('Paid', total - balance, False))
    rows.append(('Balance due', balance, True))
    layout.totals(rows)

    layout.notes(invoice.notes)
    layout.terms()
    return layout.finish()


def bill_pdf(bill):
    """The bill as a PDF, in the currency the vendor billed in."""
    layout = _DocumentLayout(bill, 'BILL')
    layout.heading(bill.issue_date, due_date=bill.due_date, show_status=True)
    layout.counterparty('From', bill.vendor)
    layout.line_table()

    rows, total = _total_rows(bill)
    rows.append(('Total', total, True))
    rows.append(('Balance due', _own_balance(bill), True))
    layout.totals(rows)

    layout.notes(bill.notes)
    return layout.finish()


def credit_note_pdf(note):
    """The credit note as a PDF, in the currency the customer was credited in."""
    layout = _DocumentLayout(note, 'CREDIT NOTE')
    # A credit note has no due date and no lifecycle of its own to report, so its
    # heading carries only the date it was issued.
    layout.heading(note.issue_date)
    layout.counterparty('Credited to', note.customer)
    layout.line_table()

    rows, total = _total_rows(note)
    rows.append(('Total', total, True))
    rows.append(('Credited', total, False))
    if note.invoice_id:
        # The invoice this note corrects is named on it, so the customer can put
        # the two documents side by side.
        rows.append((f"Against invoice {note.invoice.invoice_number}", None, False))
    layout.totals(rows)

    layout.notes(note.reason, heading='Reason')
    layout.terms()
    return layout.finish()


def quote_pdf(quote):
    """The quote as a PDF, in the currency the offer was made in (M-14).

    The printed form is the same layout as an invoice with one line fewer: a
    heading, who it is for, the priced lines, the totals, and the notes and terms
    under them. What is specific to an offer is the date it stops standing, printed
    under the total so the customer reads it with the figure it applies to.
    """
    layout = _DocumentLayout(quote, 'QUOTE')
    # A quote has no due date — it is not owed until it is an invoice — so its
    # heading carries the date it was issued and the status it is in.
    layout.heading(quote.issue_date, show_status=True)
    layout.counterparty('Prepared for', quote.customer)
    layout.line_table()

    rows, total = _total_rows(quote)
    rows.append(('Total', total, True))
    if quote.expiry_date is not None:
        rows.append((f"Valid until {quote.expiry_date.isoformat()}", None, False))
    layout.totals(rows)

    layout.notes(quote.notes)
    layout.terms(quote.terms)
    return layout.finish()


def purchase_order_pdf(order):
    """The order as a PDF, in the currency it was placed in (M-14).

    An order is the same page as a bill with one line fewer. What is specific to it
    is the date the goods are expected, printed under the total so it is read with
    the commitment it applies to.
    """
    layout = _DocumentLayout(order, 'PURCHASE ORDER')
    # An order has no due date — nothing is owed until it is a bill — so its
    # heading carries the date it was placed and the status it is in.
    layout.heading(order.order_date, show_status=True)
    layout.counterparty('Ordered from', order.vendor)
    layout.line_table()

    rows, total = _total_rows(order)
    rows.append(('Total', total, True))
    if order.expected_date is not None:
        rows.append((f"Expected {order.expected_date.isoformat()}", None, False))
    layout.totals(rows)

    layout.notes(order.notes)
    layout.terms(order.terms)
    return layout.finish()


def document_total(document):
    """The document's total in its own currency, as printed on it."""
    return _own_amounts(document)[2]


def format_money(amount, currency=None):
    """An amount as a person reads it: grouped, with the currency's own decimals.

    The currency's minor unit decides how many decimals there are (F-20), so a
    document in a currency without cents prints whole units. The value stays a
    `Decimal` until it is formatted, so a total cannot pick up a rounding
    artefact on its way onto the page or into an e-mail.
    """
    decimals = minor_units(currency)
    value = to_money(amount or 0, currency)
    return f'{value:,.{decimals}f}'


def pdf_response(pdf, filename):
    """An HTTP response carrying `pdf` inline under `filename`.

    Inline rather than as a download, because the browser's own PDF viewer is what
    "print this invoice" should open. The disposition is written here rather than
    through `send_file` so that an invoice and a bill cannot end up with different
    header rules; the filename is the document's number, so a copy saved a year
    later is still recognisable.
    """
    response = current_app.response_class(pdf, mimetype='application/pdf')
    response.headers['Content-Disposition'] = (
        'inline; filename="{}"'.format(str(filename).replace('"', "'"))
    )
    return response


class _DocumentLayout:
    """The cursor and the shared blocks of one printed accounting document.

    The page is laid out top-down: `y` is the next free baseline and every block
    leaves it below itself, so a block can be moved or left out without the one
    after it having to know. Only the line table spans pages — when a row runs out
    of room a new page starts and repeats the table's heading, so a table that
    continues on page two still says what its columns are.
    """

    def __init__(self, document, title):
        self.document = document
        self.title = title
        self.currency = document.document_currency()
        self.pdf = PdfDocument(title=f"{title} {document.document_number()}")
        self.right = self.pdf.width - RIGHT_MARGIN
        self.bottom = self.pdf.height - BOTTOM_MARGIN
        self.y = TOP_MARGIN
        self.columns = tuple(
            (heading, self.right if x is None else x, align, width)
            for heading, x, align, width in LINE_COLUMNS
        )
        # Read once: the business block, the terms and the footer are all "this
        # installation", and a document printed while somebody edits the settings
        # should not show two different businesses on one page.
        self.settings = Settings.query.first()

    # -- the blocks of a document ---------------------------------------

    def heading(self, issued, due_date=None, show_status=False):
        """The business block on the left, the document's own block on the right."""
        left = self._business_block()
        right = self._document_block(issued, due_date, show_status)
        self.y = max(left, right) + 10
        self.pdf.line(LEFT_MARGIN, self.y, self.right, self.y)
        self.y += 20

    def counterparty(self, label, party):
        """Who the document is addressed to, under a label saying which side it is."""
        if party is None:
            return

        self.pdf.text(LEFT_MARGIN, self.y, label, size=8, bold=True)
        self.y += 13
        self.pdf.text(LEFT_MARGIN, self.y, party.name, size=10,
                      width=self.right - LEFT_MARGIN)
        self.y += 13
        for line in _party_lines(party):
            for wrapped in _wrap(line, self.right - LEFT_MARGIN, 9):
                self.pdf.text(LEFT_MARGIN, self.y, wrapped, size=9,
                              width=self.right - LEFT_MARGIN)
                self.y += 11
        self.y += 10

    def line_table(self):
        """The priced lines, with the heading repeated on every page they span."""
        if self._no_room(ROW_HEIGHT * 2):
            self._new_page()
        self._table_heading()

        for line in self.document.all_lines():
            if self._no_room(ROW_HEIGHT):
                self._new_page()
                self._table_heading()
            self._line_row(line)

        # A document with no lines still gets the rule under the (empty) table: a
        # zero-value invoice is a legitimate document, not a broken one.
        self.y += 4
        self.pdf.line(LEFT_MARGIN, self.y, self.right, self.y)
        self.y += 20

    def totals(self, rows):
        """The totals block: `(label, amount, emphasis)` rows, right-aligned.

        A row whose amount is `None` prints only its label, which is how "Against
        invoice INV-0001" sits in the block without a figure beside it.
        """
        for label, amount, emphasis in rows:
            if self._no_room(ROW_HEIGHT):
                self._new_page()
            self.pdf.text(self.right - 100, self.y, label, size=9, bold=emphasis,
                          align='right', width=160)
            if amount is not None:
                self.pdf.text(self.right, self.y, format_money(amount, self.currency),
                              size=9, bold=emphasis, align='right', width=100)
            self.y += ROW_HEIGHT
        self.y += 6

    def notes(self, text, heading='Notes'):
        """The free text the document carries, wrapped to the width of the page."""
        if not text or not str(text).strip():
            return

        if self._no_room(ROW_HEIGHT * 2):
            self._new_page()
        self.pdf.text(LEFT_MARGIN, self.y, heading, size=8, bold=True)
        self.y += 13

        width = self.right - LEFT_MARGIN
        for line in _wrap(text, width, 9):
            if self._no_room(12):
                self._new_page()
            self.pdf.text(LEFT_MARGIN, self.y, line, size=9, width=width)
            self.y += 12
        self.y += 6

    def terms(self, text=None, heading='Terms'):
        """The terms this document was issued on (M-15).

        Printed from the settings row when the document does not carry its own,
        which is what makes the block a policy rather than something retyped on
        every invoice.
        """
        if text is None and self.settings is not None:
            text = self.settings.invoice_terms
        self.notes(text, heading=heading)

    def finish(self):
        """Draw the footer on every page and return the file."""
        number = self.document.document_number()
        # The closing line — how to pay, a legal note — belongs to every page, so
        # it is drawn with the footer rather than as the last thing on the last
        # one, where a two-page invoice would lose it.
        closing = (getattr(self.settings, 'invoice_footer', None) or '').strip() \
            if self.settings is not None else ''
        closing_lines = _wrap(closing, self.pdf.width - LEFT_MARGIN - RIGHT_MARGIN, 7)[:2] \
            if closing else []

        def footer(pdf, page, total):
            y = pdf.height - 34
            pdf.line(LEFT_MARGIN, y - 12, pdf.width - RIGHT_MARGIN, y - 12, gray=0.85)
            for offset, line in enumerate(closing_lines):
                pdf.text(LEFT_MARGIN, y - 24 - (offset * 9), line, size=7,
                         width=pdf.width - LEFT_MARGIN - RIGHT_MARGIN)
            pdf.text(LEFT_MARGIN, y, number, size=8)
            pdf.text(pdf.width - RIGHT_MARGIN, y, f"Page {page} of {total}", size=8,
                     align='right')

        self.pdf.add_footer(footer)
        return self.pdf.to_bytes()

    # -- internals -------------------------------------------------------

    def _business_block(self):
        """The seller's own details, from the settings row."""
        settings = self.settings
        name = (settings.business_name if settings else None) or 'Surf Accounting'

        y = TOP_MARGIN
        self.pdf.text(LEFT_MARGIN, y, name, size=14, bold=True, width=300)
        y += 18
        for line in _business_lines(settings):
            self.pdf.text(LEFT_MARGIN, y, line, size=9, width=300)
            y += 12
        return y

    def _document_block(self, issued, due_date, show_status):
        """Which document this is, and the dates and status that go with it."""
        y = TOP_MARGIN
        self.pdf.text(self.right, y, self.title, size=18, bold=True, align='right')
        y += 24
        self.pdf.text(self.right, y, self.document.document_number(), size=11,
                      align='right')
        y += 15
        self.pdf.text(self.right, y, f"Issued {_format_date(issued)}", size=9,
                      align='right')
        y += 12

        if due_date is not None:
            self.pdf.text(self.right, y, f"Due {_format_date(due_date)}", size=9,
                          align='right')
            y += 12

        status = getattr(self.document, 'status', None)
        if show_status and status:
            self.pdf.text(self.right, y, f"Status {status}", size=9, align='right')
            y += 12

        if self.currency != get_base_currency():
            # A document in another currency says so, and at which rate it was
            # posted; the ledger's own currency is the one the reader is assumed
            # to know, so it is not printed.
            self.pdf.text(
                self.right, y,
                f"{self.currency} at {_format_rate(self.document.currency_factor())}",
                size=9, align='right',
            )
            y += 12

        return y

    def _table_heading(self):
        for heading, x, align, width in self.columns:
            self.pdf.text(x, self.y, heading, size=8, bold=True, align=align, width=width)
        self.y += 4
        self.pdf.line(LEFT_MARGIN, self.y, self.right, self.y, gray=0.85)
        self.y += 13

    def _line_row(self, line):
        values = (
            line.description or '',
            _format_quantity(line.quantity),
            format_money(line.unit_amount(), self.currency),
            _format_taxes(line.taxes),
            format_money(line.rounded_line_total(self.currency), self.currency),
        )
        for (_heading, x, align, width), value in zip(self.columns, values, strict=True):
            self.pdf.text(x, self.y, value, size=9, align=align, width=width)
        self.y += ROW_HEIGHT

    def _no_room(self, needed):
        """Whether the next `needed` points would run into the footer."""
        return self.y + needed > self.bottom

    def _new_page(self):
        self.pdf.add_page()
        self.y = TOP_MARGIN


def _total_rows(document):
    """The rows every document's totals block starts with, and the total.

    Subtotal, then one row per tax by name — the block every printed accounting
    document has — in the document's own currency. Each document type appends the
    rows that are specific to it, which is the only part of the totals block that
    differs between an invoice, a bill and a credit note.
    """
    subtotal, tax_rows, total = _own_amounts(document)
    rows = [('Subtotal', subtotal, False)]
    rows.extend((tax['name'], tax['amount'], False) for tax in tax_rows)
    return rows, total


def _own_amounts(document):
    """Subtotal, per-tax breakdown and total in the document's own currency.

    Derived from the lines rather than read from the `currency_*` columns, because
    those are written when the document is flushed and a document imported with a
    total but no lines keeps that total without them (see
    `DocumentMixin.calculate_totals`). The arithmetic is the same one those columns
    are filled from, so the page and the stored figures agree.
    """
    currency = document.document_currency()
    lines = document.all_lines()

    if not lines:
        return (
            to_money(document.currency_subtotal or 0, currency),
            [],
            to_money(document.currency_total or document.total or 0, currency),
        )

    subtotal = sum((line.rounded_line_total(currency) for line in lines), Decimal('0'))
    breakdown = document.currency_tax_breakdown
    total = subtotal + sum((tax['amount'] for tax in breakdown), Decimal('0'))
    return to_money(subtotal, currency), breakdown, to_money(total, currency)


def _own_balance(document):
    """The outstanding balance in the document's own currency.

    The ledger keeps the balance in the functional currency, but a document
    printed for a counterparty has to show it in the currency they were given, so
    a foreign document's balance is converted back at the rate it was posted at.
    """
    currency = document.document_currency()
    balance = to_money(document.balance or 0, get_base_currency())
    if currency == get_base_currency():
        return balance

    factor = document.currency_factor()
    if not factor:
        return balance
    return to_money(balance / factor, currency)


def _business_lines(settings):
    """The address lines under the business name, blank ones left out."""
    if settings is None:
        return []

    lines = []
    address = (settings.address or '').strip()
    if address:
        lines.extend(address.splitlines())

    locality = ' '.join(
        part for part in (settings.city, settings.state, settings.zip) if part
    )
    if locality:
        lines.append(locality)

    if settings.email:
        lines.append(settings.email)

    # A VAT invoice has to name the seller's registration number (M-15); without
    # it the document is a delivery note with figures on it.
    registration = (getattr(settings, 'tax_registration_number', None) or '').strip()
    if registration:
        lines.append(f"Tax registration {registration}")
    return [line.strip() for line in lines if line and line.strip()]


def _party_lines(party):
    """The lines under a customer's or a vendor's name: e-mail, address, tax id."""
    lines = []
    email = getattr(party, 'email', None)
    if email:
        lines.append(email)

    # The buyer's own registration number is what makes a B2B invoice a valid
    # one in the EU and the UK, and a reverse-charge note is unreadable without
    # it (M-15).
    tax_id = (getattr(party, 'tax_id', None) or '').strip()
    if tax_id:
        lines.append(f"Tax ID {tax_id}")

    # A customer keeps a billing address and a vendor keeps one address; the
    # document is addressed to whichever the model has.
    address = getattr(party, 'billing_address', None) or getattr(party, 'address', None)
    if address:
        lines.extend(address.splitlines())
    return [line.strip() for line in lines if line and line.strip()]


def _format_quantity(value):
    """A quantity without trailing zeros: 10, not 10.00."""
    quantity = Decimal(str(value)) if value is not None else Decimal('0')
    return format(quantity.normalize(), 'f')


def _format_taxes(taxes):
    """The rate(s) a line was taxed at, as a person writes them: 21%, or 8% + 2%."""
    rates = [_format_percent(tax.rate) for tax in taxes or ()]
    return ', '.join(rates) if rates else '-'


def _format_percent(rate):
    """A tax rate as a percentage, without trailing zeros: 8.875%, not 8.8750%."""
    percent = (Decimal(str(rate or 0)) * 100).normalize()
    return f'{format(percent, "f")}%'


def _format_rate(factor):
    """An exchange rate without trailing zeros: 1.085, not 1.0850000000."""
    return format(Decimal(str(factor or 1)).normalize(), 'f')


def _format_date(value):
    """A date the way the rest of the application writes it: ISO-8601."""
    return '' if value is None else value.isoformat()


def _wrap(text, width, size=9, bold=False):
    """Break `text` into lines no wider than `width`, keeping its own breaks.

    A single word longer than the column stays on a line of its own and is
    truncated where it is written, which is the only thing that can be done with
    a word that does not fit at all.
    """
    lines = []
    for paragraph in str(text).splitlines():
        words = paragraph.split()
        if not words:
            lines.append('')
            continue

        current = words[0]
        for word in words[1:]:
            candidate = f'{current} {word}'
            if string_width(candidate, size, bold) <= width:
                current = candidate
            else:
                lines.append(current)
                current = word
        lines.append(current)
    return lines
