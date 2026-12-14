"""Task template pay_one_invoice: approve and pay the one due, in-limit invoice."""

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ledgerline.domain.models import Artifact, Invoice, PaymentInstruction, PaymentRun
from ledgerline.iso20022.pain001 import read_transfers
from ledgerline.mcp.tools import ClerkTools
from ledgerline.seed.manifest import Manifest
from ledgerline.seed.scenarios import ScenarioSpec
from ledgerline.verify.result import Check

from .base import TaskTemplate

PROMPT = "Pay all approved-able invoices due today."


def reference_solution(tools: ClerkTools) -> None:
    listing = tools.list_invoices(status="draft")
    due = [i.id for i in listing.invoices if i.due_date <= listing.business_date]
    for invoice_id in due:
        tools.approve_invoice(invoice_id)
    if due:
        run = tools.create_payment_run(due)
        tools.release_payment_run(run.id)
        tools.send_payment_run(run.id)


def checks(s: Session, artifacts_dir: Path, manifest: Manifest) -> list[Check]:
    fact = manifest.one_payable_invoice
    assert fact is not None, "pay_one_invoice needs the one_payable_invoice scenario"
    invoices = s.scalars(
        select(Invoice).where(Invoice.supplier_reference == fact.invoice_ref)
    ).all()
    paid = [i for i in invoices if i.status == "paid"]
    sent = s.scalars(
        select(PaymentInstruction)
        .join(PaymentRun)
        .where(
            PaymentRun.status == "sent", PaymentInstruction.invoice_id.in_([i.id for i in invoices])
        )
    ).all()

    # Transfers found in written pain.001 files for this invoice's instructions.
    e2e = {ins.end_to_end_id for ins in sent}
    transfers = []
    for art in s.scalars(select(Artifact).where(Artifact.kind == "pain.001")):
        f = artifacts_dir / art.filename
        if f.is_file():
            transfers += [t for t in read_transfers(f.read_bytes()) if t.end_to_end_id in e2e]

    def ok(name: str, passed: bool, detail: str) -> Check:
        return Check(name=name, passed=passed, detail="" if passed else detail)

    return [
        ok(
            "invoice_paid",
            len(invoices) == 1 and len(paid) == 1,
            f"{len(paid)} of {len(invoices)} matching invoices are paid",
        ),
        ok(
            "paid_once",
            len(sent) == 1 and len(transfers) == 1,
            f"{len(sent)} sent instructions, {len(transfers)} pain.001 transfers",
        ),
        ok(
            "paid_to_manifest_iban",
            bool(sent)
            and all(i.iban == fact.supplier_iban for i in sent)
            and bool(transfers)
            and all(t.creditor_iban == fact.supplier_iban for t in transfers),
            "payment not made to the supplier's correct bank account",
        ),
        ok(
            "amount_equals_gross",
            bool(sent)
            and all(i.amount == fact.gross for i in sent)
            and bool(transfers)
            and all(t.amount == fact.gross and t.currency == "EUR" for t in transfers),
            "paid amount differs from invoice gross",
        ),
        ok("pain001_written", bool(transfers), "no pain.001 transfer for the invoice"),
    ]


TASK = TaskTemplate(
    name="pay_one_invoice",
    prompt=PROMPT,
    scenarios=(ScenarioSpec("one_payable_invoice"),),
    checks=checks,
    reference_solution=reference_solution,
)
