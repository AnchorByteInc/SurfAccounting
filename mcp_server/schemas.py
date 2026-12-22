from datetime import date

from pydantic import BaseModel, Field


class InvoiceLineSchema(BaseModel):
    item_id: int | None = None
    description: str | None = None
    quantity: float = Field(default=1.0, gt=0)
    unit_price: float = Field(default=0.0, ge=0)
    account_id: int
    tax_ids: list[int] = Field(default_factory=list)

class InvoiceCreateSchema(BaseModel):
    customer_id: int
    issue_date: date
    due_date: date
    lines: list[InvoiceLineSchema]
    invoice_number: str | None = None
    notes: str | None = None

class BillLineSchema(BaseModel):
    item_id: int | None = None
    description: str | None = None
    quantity: float = Field(default=1.0, gt=0)
    unit_price: float = Field(default=0.0, ge=0)
    account_id: int
    tax_ids: list[int] = Field(default_factory=list)

class BillCreateSchema(BaseModel):
    vendor_id: int
    bill_number: str
    issue_date: date
    due_date: date
    lines: list[BillLineSchema]
    #: The currency the vendor billed in. Defaults to the vendor's own currency.
    currency: str | None = None
    #: Rate from `currency` to the ledger's currency. Required to approve a
    #: foreign bill, but a draft may be saved before the statement reveals it.
    exchange_rate: float | None = None
    #: How the rate was obtained: "statement", "manual" or "estimated".
    rate_source: str | None = None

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
