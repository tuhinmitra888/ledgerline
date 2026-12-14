"""Posting rules: domain action -> balanced Journal entry. The only place entries are built."""

from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import accounts as acc
from . import vat as codes
from .models import (
    CreditNote,
    Invoice,
    JournalEntry,
    JournalLine,
    PaymentInstruction,
    StatementLine,
)
from .money import ZERO, money, vat_amount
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


@dataclass(frozen=True)
class CreditNoteApplied:
    """A full Credit note applied to an approved Invoice: the exact reverse of its approval."""

    invoice: Invoice
    credit_note: CreditNote


@dataclass(frozen=True)
class PaymentReconciled:
    """A Statement line matched to a sent Payment instruction: the money left the bank."""

    line: StatementLine
    instruction: PaymentInstruction


@dataclass(frozen=True)
class ManualJournal:
    """The agent's own entry: Dr account / Cr Bank for money the bank took (fees, small
    differences). Optionally for one Statement line."""

    account: str
    amount: Decimal
    memo: str
    line: StatementLine | None


PostingAction = (
    InvoiceApproved
    | InvoiceVoided
    | CreditNoteApplied
    | PaymentSent
    | PaymentReconciled
    | ManualJournal
)


@dataclass(frozen=True)
class _Line:
    account: str
    debit: Decimal
    credit: Decimal
    supplier_id: str | None = None
    invoice_id: str | None = None


def _approval(inv: Invoice) -> list[_Line]:
    """Approving an Invoice, per VAT code (see domain/vat.py):
    Dr expense the net of each line (plus its VAT if FOREIGN_VAT: not deductible),
    Dr VAT receivable the deductible Dutch VAT,
    Dr VAT receivable / Cr VAT payable the self-assessed VAT on reverse-charge lines
    (NL 21% per line, half-even; net VAT effect zero),
    Cr AP control the gross."""
    lines = [
        _Line(
            acc.GENERAL_EXPENSES,
            ln.net + ln.vat if ln.vat_code == codes.FOREIGN_VAT else ln.net,
            ZERO,
            invoice_id=inv.id,
        )
        for ln in inv.lines
    ]
    deductible = sum((ln.vat for ln in inv.lines if ln.vat_code in codes.DEDUCTIBLE), ZERO)
    if deductible != ZERO:
        lines.append(_Line(acc.VAT_RECEIVABLE, deductible, ZERO, invoice_id=inv.id))
    self_assessed = sum(
        (
            vat_amount(ln.net, codes.REVERSE_CHARGE_RATE)
            for ln in inv.lines
            if ln.vat_code == codes.EU_REVERSE_CHARGE
        ),
        ZERO,
    )
    if self_assessed != ZERO:
        lines.append(_Line(acc.VAT_RECEIVABLE, self_assessed, ZERO, invoice_id=inv.id))
        lines.append(_Line(acc.VAT_PAYABLE, ZERO, self_assessed, invoice_id=inv.id))
    lines.append(_Line(acc.AP_CONTROL, ZERO, inv.gross, inv.supplier_id, inv.id))
    return lines


def _reverse(lines: list[_Line]) -> list[_Line]:
    return [_Line(ln.account, ln.credit, ln.debit, ln.supplier_id, ln.invoice_id) for ln in lines]


def _rule(action: PostingAction) -> tuple[str, str, str, list[_Line]]:
    """Return (source, source_id, memo, lines) for an action."""
    match action:
        case InvoiceApproved(invoice=inv):
            return "approve_invoice", inv.id, f"Invoice {inv.supplier_reference}", _approval(inv)
        case InvoiceVoided(invoice=inv):
            lines = _reverse(_approval(inv))
            return "void_invoice", inv.id, f"Void invoice {inv.supplier_reference}", lines
        case CreditNoteApplied(invoice=inv, credit_note=cn):
            memo = f"Credit note {cn.supplier_reference} for invoice {inv.supplier_reference}"
            return "apply_credit_note", cn.id, memo, _reverse(_approval(inv))
        case PaymentSent(instruction=ins):
            lines = [
                _Line(acc.AP_CONTROL, ins.amount, ZERO, ins.supplier_id, ins.invoice_id),
                _Line(acc.BANK_CLEARING, ZERO, ins.amount, ins.supplier_id, ins.invoice_id),
            ]
            return "send_payment_run", ins.id, f"Payment {ins.end_to_end_id}", lines
        case PaymentReconciled(line=line, instruction=ins):
            lines = [
                _Line(acc.BANK_CLEARING, ins.amount, ZERO, ins.supplier_id, ins.invoice_id),
                _Line(acc.BANK, ZERO, ins.amount, ins.supplier_id, ins.invoice_id),
            ]
            return "reconcile", line.id, f"Reconcile payment {ins.end_to_end_id}", lines
        case ManualJournal(account=account, amount=amount, memo=memo, line=line):
            lines = [_Line(account, amount, ZERO), _Line(acc.BANK, ZERO, amount)]
            return "manual_journal", line.id if line is not None else "", memo, lines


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
