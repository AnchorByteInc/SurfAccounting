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

    The document schemas need one thing `payload_from` cannot know: an empty
    `tax_ids` means "nothing was chosen", not "no taxes". Leaving the key out lets
    the line inherit its item's taxes, exactly as the same request through the API
    does, instead of recording an explicit empty tax list.
    """

    def payload(self):
        data = payload_from(self)
        for line in data.get('lines', ()):
            if not line.get('tax_ids'):
                line.pop('tax_ids', None)
        return data


class InvoiceLineSchema(BaseModel):
    item_id: int | None = None
    description: str | None = None
    quantity: float = Field(default=1.0, gt=0)
    unit_price: float = Field(default=0.0, ge=0)
    account_id: int
    tax_ids: list[int] = Field(default_factory=list)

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

    The price per unit is called `unit_price` here and `unit_cost` in the API: a
    purchase line records what was paid for the unit, which is what the model and
    the REST schema have always called it, and an assistant writing "unit price"
    should not have to know that. `BillCreateSchema.payload` translates the one
    name into the other, because a silently dropped key is a silently zero-priced
    line — the schema excludes unknown fields, so the translation has to be
    explicit (Q-03).
    """

    item_id: int | None = None
    description: str | None = None
    quantity: float = Field(default=1.0, gt=0)
    unit_price: float = Field(default=0.0, ge=0)
    account_id: int
    tax_ids: list[int] = Field(default_factory=list)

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
        data = super().payload()
        for line in data.get('lines', ()):
            if 'unit_price' in line:
                line['unit_cost'] = line.pop('unit_price')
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

class VendorCreateSchema(BaseModel):
    name: str = Field(..., min_length=1)
    email: str | None = None
    phone: str | None = None
    primary_contact_name: str | None = None
    website: str | None = None
    address: str | None = None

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
