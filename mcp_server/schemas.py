from datetime import date

from pydantic import BaseModel, Field


def payload_from(model):
    """The dict a backend schema loads, from a pydantic request model.

    A tool does not build the model itself: it hands this dict to the service,
    which loads it through the same marshmallow schema the REST endpoint loads,
    so the two doors cannot validate different things (Q-03).

    Fields left at `None` are dropped rather than sent as null. The schemas read
    an absent field as "not given" — which is what lets the model apply the
    customer's currency, the payment terms or the item's price — and a null one
    as an invalid value for the fields that are not nullable.
    """
    return model.model_dump(exclude_none=True)


class _DocumentCreateSchema(BaseModel):
    """A create payload for an invoice or a bill.

    `payload` is what the tools hand to the service, which loads it through the
    schema the REST endpoint loads, so the two doors validate the same thing
    (Q-03).
    """

    def payload(self):
        return payload_from(self)


def invoice_lines_payload(lines):
    """Each invoice line as `backend.invoices.schemas.InvoiceLineSchema` loads it.

    A line the caller left `tax_ids` off inherits its item's taxes, and an empty
    list is the caller saying "no taxes on this line" — the same two readings the
    API makes of the same request, so an assistant and the SPA cannot disagree
    about what an untaxed line means.
    """
    if lines is None:
        return None
    return [payload_from(line) for line in lines]


def bill_lines_payload(lines):
    """The bill equivalent of `invoice_lines_payload`, with the price renamed.

    A purchase line records what was paid for the unit, which the model and the
    REST schema have always called `unit_cost`; an assistant writing "unit price"
    should not have to know that. The rename is explicit because the schema
    excludes unknown fields, and a silently dropped price is a silently
    zero-priced line (Q-03).
    """
    payloads = invoice_lines_payload(lines)
    if payloads is None:
        return None
    for line in payloads:
        if 'unit_price' in line:
            line['unit_cost'] = line.pop('unit_price')
    return payloads


class InvoiceLineSchema(BaseModel):
    #: An existing line's id, when an update is changing a line in place rather
    #: than replacing the set. Omitted on a create.
    id: int | None = None
    item_id: int | None = None
    description: str | None = None
    quantity: float = Field(default=1.0, gt=0)
    unit_price: float = Field(default=0.0, ge=0)
    account_id: int
    #: `None` inherits the item's taxes; `[]` means this line carries none.
    tax_ids: list[int] | None = None

class InvoiceCreateSchema(_DocumentCreateSchema):
    customer_id: int
    issue_date: date
    #: Optional: an invoice left without one falls due on the customer's payment
    #: terms, counted from its issue date.
    due_date: date | None = None
    lines: list[InvoiceLineSchema]
    invoice_number: str | None = None
    notes: str | None = None
    #: The currency the customer is billed in. Defaults to the customer's own
    #: currency, then to the ledger's.
    currency: str | None = None
    #: Rate from `currency` to the ledger's currency, for a foreign invoice.
    exchange_rate: float | None = None
    #: How the rate was obtained: "statement", "manual" or "estimated".
    rate_source: str | None = None

class BillLineSchema(BaseModel):
    """One line of a bill.

    The price per unit is called `unit_price` here and `unit_cost` in the API;
    `bill_lines_payload` translates the one name into the other.
    """

    #: An existing line's id, when an update is changing a line in place.
    id: int | None = None
    item_id: int | None = None
    description: str | None = None
    quantity: float = Field(default=1.0, gt=0)
    unit_price: float = Field(default=0.0, ge=0)
    account_id: int
    #: `None` inherits the item's taxes; `[]` means this line carries none.
    tax_ids: list[int] | None = None

class BillCreateSchema(_DocumentCreateSchema):
    vendor_id: int
    bill_number: str
    issue_date: date
    #: Optional: a bill left without one falls due on the vendor's payment terms.
    due_date: date | None = None
    lines: list[BillLineSchema]
    notes: str | None = None
    #: The currency the vendor billed in. Defaults to the vendor's own currency.
    currency: str | None = None
    #: Rate from `currency` to the ledger's currency. Required to approve a
    #: foreign bill, but a draft may be saved before the statement reveals it.
    exchange_rate: float | None = None
    #: How the rate was obtained: "statement", "manual" or "estimated".
    rate_source: str | None = None

    def payload(self):
        """The create payload, with each line's `unit_price` named as the API names it."""
        data = payload_from(self)
        data['lines'] = bill_lines_payload(self.lines)
        return data

class PaymentDetailsSchema(BaseModel):
    date: date
    payment_method: str | None = "Cash"
    account_id: int | None = None

class CustomerCreateSchema(BaseModel):
    name: str = Field(..., min_length=1)
    email: str | None = None
    phone: str | None = None
    primary_contact_name: str | None = None
    website: str | None = None
    billing_address: str | None = None
    shipping_address: str | None = None
    #: Their own tax registration number, printed on the invoices they are sent.
    tax_id: str | None = None
    #: The terms this customer trades on, in days from the issue date. An invoice
    #: left without a due date falls due on them.
    payment_terms_days: int | None = Field(default=None, ge=0, le=365)
    #: The ceiling they may owe before an invoice needs someone else's approval.
    #: Left unset, the check has no figure to compare against and never fires.
    credit_limit: float | None = Field(default=None, ge=0)
    #: The currency they are invoiced in; invoices default to it.
    currency: str | None = Field(default=None, min_length=3, max_length=3)

class VendorCreateSchema(BaseModel):
    name: str = Field(..., min_length=1)
    email: str | None = None
    phone: str | None = None
    primary_contact_name: str | None = None
    website: str | None = None
    address: str | None = None
    #: Their tax registration number, kept for the purchase side of a return.
    tax_id: str | None = None
    #: The terms this vendor bills on, in days from the bill's issue date.
    payment_terms_days: int | None = Field(default=None, ge=0, le=365)
    #: The ceiling they may be owed before a bill needs someone else's approval.
    credit_limit: float | None = Field(default=None, ge=0)
    #: The currency they bill in; new bills default to it.
    currency: str | None = Field(default=None, min_length=3, max_length=3)

class PaymentCreateSchema(BaseModel):
    customer_id: int
    amount: float = Field(..., gt=0)
    date: date
    payment_method: str = "Cash"
    invoice_id: int | None = None
    account_id: int | None = None

class VendorPaymentCreateSchema(BaseModel):
    vendor_id: int
    amount: float = Field(..., gt=0)
    #: What the bank or card statement actually charged. Defaults to `amount`;
    #: any difference is posted as a realised exchange gain or loss.
    settlement_amount: float | None = None
    date: date
    payment_method: str = "Cash"
    bill_id: int | None = None
    account_id: int | None = None
    reference: str | None = None

class ItemCreateSchema(BaseModel):
    name: str = Field(..., min_length=1)
    description: str | None = None
    price: float = Field(default=0.0, ge=0)
    sellable: bool = True
    income_account_id: int | None = None
    purchaseable: bool = False
    expense_account_id: int | None = None
    tax_ids: list[int] = Field(default_factory=list)
