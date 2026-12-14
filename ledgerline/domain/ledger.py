"""Posting rules: domain action -> balanced Journal entry. The only place entries are built."""

from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import accounts as acc
from .models import Invoice, JournalEntry, JournalLine, PaymentInstruction
from .money import ZERO, money
from .workspace import clock, next_id


@dataclass(frozen=True)
class InvoiceApproved:
    invoice: Invoice


@dataclass(frozen=True)
class PaymentSent:
    instruction: PaymentInstruction


@dataclass(frozen=True)
class InvoiceVoided:
    """Voiding an approved Invoice: the exact reverse of its approval posting."""

    invoice: Invoice


PostingAction = InvoiceApproved | InvoiceVoided | PaymentSent


@dataclass(frozen=True)
class _Line:
    account: str
    debit: Decimal
    credit: Decimal
    supplier_id: str | None = None
    invoice_id: str | None = None


def _rule(action: PostingAction) -> tuple[str, str, str, list[_Line]]:
    """Return (source, source_id, memo, lines) for an action."""
    match action:
        case InvoiceApproved(invoice=inv):
            lines = [
                _Line(acc.GENERAL_EXPENSES, ln.net, ZERO, invoice_id=inv.id) for ln in inv.lines
            ]
            if inv.vat != ZERO:
                lines.append(_Line(acc.VAT_RECEIVABLE, inv.vat, ZERO, invoice_id=inv.id))
            lines.append(_Line(acc.AP_CONTROL, ZERO, inv.gross, inv.supplier_id, inv.id))
            return "approve_invoice", inv.id, f"Invoice {inv.supplier_reference}", lines
        case InvoiceVoided(invoice=inv):
            _src, _id, _memo, approved = _rule(InvoiceApproved(inv))
            lines = [
                _Line(ln.account, ln.credit, ln.debit, ln.supplier_id, ln.invoice_id)
                for ln in approved
            ]
            return "void_invoice", inv.id, f"Void invoice {inv.supplier_reference}", lines
        case PaymentSent(instruction=ins):
            lines = [
                _Line(acc.AP_CONTROL, ins.amount, ZERO, ins.supplier_id, ins.invoice_id),
                _Line(acc.BANK_CLEARING, ZERO, ins.amount, ins.supplier_id, ins.invoice_id),
            ]
            return "send_payment_run", ins.id, f"Payment {ins.end_to_end_id}", lines


def post(s: Session, action: PostingAction) -> JournalEntry:
    source, source_id, memo, lines = _rule(action)
    debit = sum((ln.debit for ln in lines), ZERO)
    credit = sum((ln.credit for ln in lines), ZERO)
    if money(debit) != money(credit):
        raise AssertionError(f"unbalanced posting for {source}: {debit} != {credit}")
    seq = (s.scalar(select(func.max(JournalEntry.seq))) or 0) + 1
    entry = JournalEntry(
        id=next_id(s),
        seq=seq,
        business_date=clock(s).today(),
        source=source,
        source_id=source_id,
        memo=memo[:140],
    )
    s.add(entry)
    for n, ln in enumerate(lines, start=1):
        s.add(
            JournalLine(
                id=next_id(s),
                entry_id=entry.id,
                line_no=n,
                account_code=ln.account,
                debit=money(ln.debit),
                credit=money(ln.credit),
                supplier_id=ln.supplier_id,
                invoice_id=ln.invoice_id,
            )
        )
    s.flush()
    return entry
