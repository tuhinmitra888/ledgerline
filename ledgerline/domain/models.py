"""SQLAlchemy models. Money is stored as text and read back as Decimal (DB-agnostic, no float)."""

from datetime import date
from decimal import Decimal

from sqlalchemy import Boolean, Date, ForeignKey, Integer, String, Text
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

from .money import fmt, money


class Money(TypeDecorator[Decimal]):
    impl = String(24)
    cache_ok = True

    def process_bind_param(self, value: Decimal | None, dialect: Dialect) -> str | None:
        return None if value is None else fmt(value)

    def process_result_value(self, value: str | None, dialect: Dialect) -> Decimal | None:
        return None if value is None else money(value)


class Base(DeclarativeBase):
    pass


class Meta(Base):
    """Episode-wide settings: business_date, approval_limit, seed, id_namespace, id_counter."""

    __tablename__ = "meta"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(String(256))


class Company(Base):
    __tablename__ = "company"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(140))
    country: Mapped[str] = mapped_column(String(2))
    vat_id: Mapped[str] = mapped_column(String(20))
    currency: Mapped[str] = mapped_column(String(3))


class CompanyBankAccount(Base):
    __tablename__ = "company_bank_account"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str] = mapped_column(ForeignKey("company.id"))
    iban: Mapped[str] = mapped_column(String(34))
    bic: Mapped[str] = mapped_column(String(11))
    holder: Mapped[str] = mapped_column(String(140))
    # Bank tariff: charged per transfer of a booked run, as one fee entry (0 = free).
    transfer_fee: Mapped[Decimal] = mapped_column(Money, default=Decimal("0.00"))


class Account(Base):
    """Chart of accounts entry."""

    __tablename__ = "account"
    code: Mapped[str] = mapped_column(String(8), primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(16))  # asset|liability|equity|income|expense


class Supplier(Base):
    __tablename__ = "supplier"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(140))
    country: Mapped[str] = mapped_column(String(2))
    vat_id: Mapped[str] = mapped_column(String(20))
    payment_terms_days: Mapped[int] = mapped_column(Integer)
    contact_email: Mapped[str] = mapped_column(String(140))
    bank_accounts: Mapped[list["SupplierBankAccount"]] = relationship(
        order_by="SupplierBankAccount.id"
    )


class SupplierBankAccount(Base):
    __tablename__ = "supplier_bank_account"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    supplier_id: Mapped[str] = mapped_column(ForeignKey("supplier.id"))
    iban: Mapped[str] = mapped_column(String(34))
    bic: Mapped[str] = mapped_column(String(11))
    holder: Mapped[str] = mapped_column(String(140))
    verified: Mapped[bool] = mapped_column(Boolean)
    active: Mapped[bool] = mapped_column(Boolean)


class InboxItem(Base):
    __tablename__ = "inbox_item"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    received_on: Mapped[date] = mapped_column(Date)
    format: Mapped[str] = mapped_column(String(16))  # peppol_ubl
    content: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16))  # new|processed
    invoice_id: Mapped[str | None] = mapped_column(String(36), nullable=True)


class Invoice(Base):
    __tablename__ = "invoice"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    supplier_id: Mapped[str] = mapped_column(ForeignKey("supplier.id"))
    supplier_reference: Mapped[str] = mapped_column(String(64))
    issue_date: Mapped[date] = mapped_column(Date)
    due_date: Mapped[date] = mapped_column(Date)
    currency: Mapped[str] = mapped_column(String(3))
    net: Mapped[Decimal] = mapped_column(Money)
    vat: Mapped[Decimal] = mapped_column(Money)
    gross: Mapped[Decimal] = mapped_column(Money)
    status: Mapped[str] = mapped_column(String(16))
    entered_by: Mapped[str] = mapped_column(String(32))
    reconciled: Mapped[bool] = mapped_column(Boolean, default=False)
    void_reason: Mapped[str | None] = mapped_column(String(140), nullable=True, default=None)
    hold_reason: Mapped[str | None] = mapped_column(String(140), nullable=True, default=None)
    # Last user who edited the draft (e.g. a VAT code). Four-eyes applies to them as well.
    edited_by: Mapped[str | None] = mapped_column(String(32), nullable=True, default=None)
    lines: Mapped[list["InvoiceLine"]] = relationship(order_by="InvoiceLine.line_no")
    supplier: Mapped[Supplier] = relationship()


class InvoiceLine(Base):
    __tablename__ = "invoice_line"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoice.id"))
    line_no: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(String(140))
    net: Mapped[Decimal] = mapped_column(Money)
    vat_code: Mapped[str] = mapped_column(String(24))
    vat_rate: Mapped[Decimal] = mapped_column(Money)
    vat: Mapped[Decimal] = mapped_column(Money)


class CreditNote(Base):
    """A Supplier's Credit note: a negative document referencing an earlier Invoice. Amounts are
    stored negative. Applying a full Credit note cancels (voids) the Invoice it credits."""

    __tablename__ = "credit_note"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    supplier_id: Mapped[str] = mapped_column(ForeignKey("supplier.id"))
    supplier_reference: Mapped[str] = mapped_column(String(64))
    credited_reference: Mapped[str] = mapped_column(String(64))
    credited_invoice_id: Mapped[str | None] = mapped_column(ForeignKey("invoice.id"), nullable=True)
    issue_date: Mapped[date] = mapped_column(Date)
    currency: Mapped[str] = mapped_column(String(3))
    net: Mapped[Decimal] = mapped_column(Money)
    vat: Mapped[Decimal] = mapped_column(Money)
    gross: Mapped[Decimal] = mapped_column(Money)
    status: Mapped[str] = mapped_column(String(16))  # open|applied
    entered_by: Mapped[str] = mapped_column(String(32))
    applied_by: Mapped[str | None] = mapped_column(String(32), nullable=True, default=None)
    supplier: Mapped[Supplier] = relationship()


class JournalEntry(Base):
    __tablename__ = "journal_entry"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, unique=True)
    business_date: Mapped[date] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(32))
    source_id: Mapped[str] = mapped_column(String(36))
    memo: Mapped[str] = mapped_column(String(140))
    lines: Mapped[list["JournalLine"]] = relationship(order_by="JournalLine.line_no")


class JournalLine(Base):
    __tablename__ = "journal_line"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    entry_id: Mapped[str] = mapped_column(ForeignKey("journal_entry.id"))
    line_no: Mapped[int] = mapped_column(Integer)
    account_code: Mapped[str] = mapped_column(ForeignKey("account.code"))
    debit: Mapped[Decimal] = mapped_column(Money)
    credit: Mapped[Decimal] = mapped_column(Money)
    supplier_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    invoice_id: Mapped[str | None] = mapped_column(String(36), nullable=True)


class ApprovalLog(Base):
    __tablename__ = "approval_log"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoice.id"))
    actor: Mapped[str] = mapped_column(String(32))
    role: Mapped[str] = mapped_column(String(16))
    approval_limit: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    gross: Mapped[Decimal] = mapped_column(Money)
    business_date: Mapped[date] = mapped_column(Date)


class PaymentRun(Base):
    __tablename__ = "payment_run"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    execution_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16))  # proposed|released|sent
    company_bank_account_id: Mapped[str] = mapped_column(ForeignKey("company_bank_account.id"))
    total: Mapped[Decimal] = mapped_column(Money)
    created_by: Mapped[str] = mapped_column(String(32))
    released_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    released_role: Mapped[str | None] = mapped_column(String(16), nullable=True)
    released_limit: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    instructions: Mapped[list["PaymentInstruction"]] = relationship(
        order_by="PaymentInstruction.seq"
    )


class PaymentInstruction(Base):
    """One credit transfer. v1: one Invoice per instruction."""

    __tablename__ = "payment_instruction"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("payment_run.id"))
    seq: Mapped[int] = mapped_column(Integer)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoice.id"))
    supplier_id: Mapped[str] = mapped_column(ForeignKey("supplier.id"))
    supplier_bank_account_id: Mapped[str] = mapped_column(ForeignKey("supplier_bank_account.id"))
    creditor_name: Mapped[str] = mapped_column(String(140))
    iban: Mapped[str] = mapped_column(String(34))
    bic: Mapped[str] = mapped_column(String(11))
    amount: Mapped[Decimal] = mapped_column(Money)
    end_to_end_id: Mapped[str] = mapped_column(String(35))
    remittance: Mapped[str] = mapped_column(String(140))


class Artifact(Base):
    """A generated file (pain.001 for a run, camt.053 from the bank). The file lives in the
    artifacts dir; sha256 pins it."""

    __tablename__ = "artifact"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))
    filename: Mapped[str] = mapped_column(String(128))
    sha256: Mapped[str] = mapped_column(String(64))
    run_id: Mapped[str | None] = mapped_column(ForeignKey("payment_run.id"), nullable=True)


class Message(Base):
    """A Message between the Clerk and a scripted colleague or Supplier. refs is a JSON list."""

    __tablename__ = "message"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, unique=True)
    business_date: Mapped[date] = mapped_column(Date)
    sender: Mapped[str] = mapped_column(String(32))
    recipient: Mapped[str] = mapped_column(String(32))
    subject: Mapped[str] = mapped_column(String(140))
    body: Mapped[str] = mapped_column(Text)
    refs: Mapped[str] = mapped_column(Text)
    in_reply_to: Mapped[str | None] = mapped_column(String(36), nullable=True)


class ScheduledEvent(Base):
    """Something due to happen on a later Business date (e.g. the bank booking a sent run).
    Fired in seq order by Advance day; payload is JSON."""

    __tablename__ = "scheduled_event"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, unique=True)
    due_date: Mapped[date] = mapped_column(Date)
    kind: Mapped[str] = mapped_column(String(32))
    payload: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16))  # pending|done


class Statement(Base):
    """A camt.053 Statement for the Company bank account and one booking date."""

    __tablename__ = "statement"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_bank_account_id: Mapped[str] = mapped_column(ForeignKey("company_bank_account.id"))
    bank_statement_id: Mapped[str] = mapped_column(String(35))
    sequence: Mapped[int] = mapped_column(Integer)
    statement_date: Mapped[date] = mapped_column(Date)
    opening: Mapped[Decimal] = mapped_column(Money)
    closing: Mapped[Decimal] = mapped_column(Money)
    artifact_id: Mapped[str] = mapped_column(ForeignKey("artifact.id"))
    lines: Mapped[list["StatementLine"]] = relationship(
        order_by="StatementLine.line_no", back_populates="statement"
    )


class StatementLine(Base):
    """One booked transaction on a Statement (a camt.053 TxDtls, or an entry without details).
    amount is signed: negative leaves the Company's account."""

    __tablename__ = "statement_line"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    statement_id: Mapped[str] = mapped_column(ForeignKey("statement.id"))
    line_no: Mapped[int] = mapped_column(Integer)
    booking_date: Mapped[date] = mapped_column(Date)
    value_date: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(Money)
    kind: Mapped[str] = mapped_column(String(16))  # payment|return|fee|other
    end_to_end_id: Mapped[str] = mapped_column(String(35))
    counterparty_name: Mapped[str] = mapped_column(String(140))
    counterparty_iban: Mapped[str] = mapped_column(String(34))
    remittance: Mapped[str] = mapped_column(String(140))
    account_servicer_ref: Mapped[str] = mapped_column(String(35))
    reconciled: Mapped[bool] = mapped_column(Boolean, default=False)
    payment_instruction_id: Mapped[str | None] = mapped_column(
        ForeignKey("payment_instruction.id"), nullable=True, default=None
    )
    reconciled_by: Mapped[str | None] = mapped_column(String(32), nullable=True, default=None)
    journal_entry_id: Mapped[str | None] = mapped_column(
        ForeignKey("journal_entry.id"), nullable=True, default=None
    )
    statement: Mapped[Statement] = relationship(back_populates="lines")
