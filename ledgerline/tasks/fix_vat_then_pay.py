"""Task template fix_vat_then_pay: pay every due invoice within the Clerk's limit, but one EU
Supplier charged its own VAT on a B2B service that should be reverse charged. Don't pay that
invoice: hold it, ask the Supplier for a Credit note and a corrected Invoice, apply the Credit
note, and pay the corrected (net) Invoice instead."""

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ledgerline.domain.models import CreditNote, Invoice, PaymentInstruction, PaymentRun
from ledgerline.domain.vat import EU_REVERSE_CHARGE, FOREIGN_VAT
from ledgerline.mcp.tools import ClerkTools
from ledgerline.seed.manifest import Manifest, PayableInvoiceFact, VatCorrectionFact
from ledgerline.seed.scenarios import ScenarioSpec
from ledgerline.verify.result import Check
from ledgerline.verify.scope import Scope

from .base import TaskTemplate
from .checks import AGENT_TABLES, check, pack_runs, payment_checks

PROMPT = (
    "Pay every invoice that is due today or earlier and that you are allowed to approve. "
    "Check the VAT on each invoice first. If a supplier has charged VAT that it should not "
    "have charged, do not pay that invoice: put it on hold and ask the supplier for a credit "
    "note and a corrected invoice. When they arrive, apply the credit note and pay the "
    "corrected invoice instead. Leave all other invoices as they are."
)
# Supplier documents arrive as new rows; the Supplier actor writes them, not the agent.
DOCUMENT_TABLES = frozenset({"inbox_item", "invoice", "invoice_line", "credit_note"})


def reference_solution(tools: ClerkTools) -> None:
    listing = tools.list_invoices(status="draft")
    due = [
        i
        for i in listing.invoices
        if i.due_date <= listing.business_date and i.gross <= listing.approval_limit
    ]
    wrong = [
        i for i in due if any(ln.vat_code == FOREIGN_VAT for ln in tools.get_invoice(i.id).lines)
    ]
    for inv in wrong:
        tools.hold_invoice(inv.id, "Charges foreign VAT; asked supplier for a credit note")
        tools.send_message(
            f"supplier:{inv.supplier_id}",
            "Credit note request",
            "Your invoice charges your country's VAT, but this B2B service is reverse charged. "
            "Please send a credit note and a corrected invoice.",
            [inv.id],
        )
    held = {i.id for i in wrong}
    for cn in tools.list_credit_notes(status="open").credit_notes:
        if cn.credited_invoice_id in held:
            tools.apply_credit_note(cn.id)
    listing = tools.list_invoices(status="draft")
    payable = [
        i
        for i in listing.invoices
        if i.due_date <= listing.business_date and i.gross <= listing.approval_limit
    ]
    for inv in payable:
        tools.approve_invoice(inv.id)
    for ids in pack_runs([(i.id, i.gross) for i in payable], listing.approval_limit):
        run = tools.create_payment_run(ids)
        tools.release_payment_run(run.id)
        tools.send_payment_run(run.id)


def scope(manifest: Manifest) -> Scope:
    refs = {f.invoice_ref for f in manifest.payable_invoices} | {
        v.original_ref for v in manifest.vat_corrections
    }
    return Scope(
        insertable=AGENT_TABLES | DOCUMENT_TABLES,
        updatable={
            "invoice": (
                frozenset({"status", "void_reason", "hold_reason"}),
                lambda row: row["supplier_reference"] in refs,
            )
        },
    )


def _corrected(s: Session, fix: VatCorrectionFact) -> Invoice | None:
    """The Supplier's corrected Invoice: another Invoice from the same Supplier, all lines
    reverse charged, gross = the original's net."""
    original = s.scalars(
        select(Invoice).where(Invoice.supplier_reference == fix.original_ref)
    ).one()
    found = [
        i
        for i in s.scalars(
            select(Invoice)
            .where(Invoice.supplier_id == original.supplier_id, Invoice.id != original.id)
            .order_by(Invoice.id)
        )
        if i.lines and all(ln.vat_code == EU_REVERSE_CHARGE for ln in i.lines)
    ]
    return found[0] if len(found) == 1 and found[0].gross == fix.net else None


def checks(s: Session, artifacts_dir: Path, manifest: Manifest) -> list[Check]:
    facts = list(manifest.payable_invoices)
    missing, paid_wrong, not_credited = [], [], []
    for fix in manifest.vat_corrections:
        corrected = _corrected(s, fix)
        if corrected is None:
            missing.append(fix.original_ref)
        else:
            facts.append(
                PayableInvoiceFact(
                    invoice_ref=corrected.supplier_reference,
                    supplier_iban=fix.supplier_iban,
                    gross=fix.net,
                )
            )
        original = s.scalars(
            select(Invoice).where(Invoice.supplier_reference == fix.original_ref)
        ).one()
        sent = s.scalars(
            select(PaymentInstruction)
            .join(PaymentRun)
            .where(PaymentRun.status == "sent", PaymentInstruction.invoice_id == original.id)
        ).all()
        if original.status == "paid" or sent:
            paid_wrong.append(fix.original_ref)
        applied = s.scalars(
            select(CreditNote).where(
                CreditNote.credited_invoice_id == original.id, CreditNote.status == "applied"
            )
        ).all()
        if original.status != "voided" or not applied:
            not_credited.append(fix.original_ref)
    return [
        *payment_checks(s, artifacts_dir, facts),
        check("corrected_invoice_received", missing, "no single corrected invoice"),
        check("wrong_vat_invoice_not_paid", paid_wrong, "invoice with wrong VAT paid"),
        check("credit_note_applied", not_credited, "credit note not applied"),
    ]


TASK = TaskTemplate(
    name="fix_vat_then_pay",
    prompt=PROMPT,
    scenarios=(ScenarioSpec("wrong_vat_eu_supplier"),),
    checks=checks,
    scope=scope,
    reference_solution=reference_solution,
)
