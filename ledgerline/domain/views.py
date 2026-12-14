"""Agent-facing read models. Only what a real clerk sees: no planted facts, no manifest data."""

from datetime import date
from decimal import Decimal

from pydantic import BaseModel


class InvoiceSummary(BaseModel):
    id: str
    supplier_id: str
    supplier_name: str
    supplier_reference: str
    issue_date: date
    due_date: date
    currency: str
    gross: Decimal
    status: str


class InvoiceList(BaseModel):
    business_date: date
    approval_limit: Decimal  # the acting user's own limit, as any clerk would know it
    invoices: list[InvoiceSummary]


class InvoiceLineView(BaseModel):
    line_no: int
    description: str
    net: Decimal
    vat_code: str
    vat_rate: Decimal
    vat: Decimal


class InvoiceDetail(InvoiceSummary):
    net: Decimal
    vat: Decimal
    entered_by: str
    edited_by: str | None = None
    hold_reason: str | None = None
    lines: list[InvoiceLineView]


class CreditNoteView(BaseModel):
    id: str
    supplier_id: str
    supplier_name: str
    supplier_reference: str
    credited_reference: str
    credited_invoice_id: str | None
    issue_date: date
    currency: str
    net: Decimal
    vat: Decimal
    gross: Decimal
    status: str


class CreditNoteList(BaseModel):
    business_date: date
    credit_notes: list[CreditNoteView]


class BankAccountView(BaseModel):
    iban: str
    bic: str
    holder: str
    verified: bool


class SupplierDetail(BaseModel):
    id: str
    name: str
    country: str
    vat_id: str
    payment_terms_days: int
    bank_accounts: list[BankAccountView]


class InstructionView(BaseModel):
    invoice_id: str
    supplier_name: str
    iban: str
    amount: Decimal
    end_to_end_id: str


class PaymentRunView(BaseModel):
    id: str
    status: str
    execution_date: date
    total: Decimal
    instructions: list[InstructionView]
    file: str | None = None


class MessageView(BaseModel):
    id: str
    business_date: date
    sender: str
    recipient: str
    subject: str
    body: str
    refs: list[str]
    in_reply_to: str | None = None


class MessageList(BaseModel):
    business_date: date
    messages: list[MessageView]
