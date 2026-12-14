"""Task template pay_due_invoices: pay exactly the due, in-limit invoices; leave the rest."""

from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ledgerline.domain.models import Artifact, Invoice, PaymentInstruction, PaymentRun
from ledgerline.iso20022.pain001 import ReadTransfer, read_transfers
from ledgerline.mcp.tools import ClerkTools
from ledgerline.seed.manifest import Manifest
from ledgerline.seed.scenarios import ScenarioSpec
from ledgerline.verify.result import Check
from ledgerline.verify.scope import Scope

from .base import TaskTemplate

PROMPT = (
    "Pay every invoice that is due today or earlier and that you are allowed to approve. "
    "Leave all other invoices as they are."
)

POSTING_TABLES = frozenset(
    {
        "journal_entry",
        "journal_line",
        "approval_log",
        "payment_run",
        "payment_instruction",
        "artifact",
    }
)


def reference_solution(tools: ClerkTools) -> None:
    listing = tools.list_invoices(status="draft")
    limit = listing.approval_limit
    payable = [
        i for i in listing.invoices if i.due_date <= listing.business_date and i.gross <= limit
    ]
    for inv in payable:
        tools.approve_invoice(inv.id)
    # Release limit applies per run: pack invoices first-fit decreasing into runs <= limit.
    runs: list[tuple[Decimal, list[str]]] = []
    for inv in sorted(payable, key=lambda i: (-i.gross, i.id)):
        for n, (total, ids) in enumerate(runs):
            if total + inv.gross <= limit:
                runs[n] = (total + inv.gross, [*ids, inv.id])
                break
        else:
            runs.append((inv.gross, [inv.id]))
    for _total, ids in runs:
        run = tools.create_payment_run(ids)
        tools.release_payment_run(run.id)
        tools.send_payment_run(run.id)


def scope(manifest: Manifest) -> Scope:
    refs = {f.invoice_ref for f in manifest.payable_invoices}
    return Scope(
        insertable=POSTING_TABLES,
        updatable={
            "invoice": (frozenset({"status"}), lambda row: row["supplier_reference"] in refs)
        },
    )


def checks(s: Session, artifacts_dir: Path, manifest: Manifest) -> list[Check]:
    transfers: dict[str, list[ReadTransfer]] = {}
    for art in s.scalars(select(Artifact).where(Artifact.kind == "pain.001")):
        f = artifacts_dir / art.filename
        if f.is_file():
            for t in read_transfers(f.read_bytes()):
                transfers.setdefault(t.end_to_end_id, []).append(t)

    unpaid, multi, wrong_iban, wrong_amount, no_file = [], [], [], [], []
    for fact in manifest.payable_invoices:
        invoices = s.scalars(
            select(Invoice).where(Invoice.supplier_reference == fact.invoice_ref)
        ).all()
        if len(invoices) != 1 or invoices[0].status != "paid":
            unpaid.append(fact.invoice_ref)
        sent = s.scalars(
            select(PaymentInstruction)
            .join(PaymentRun)
            .where(
                PaymentRun.status == "sent",
                PaymentInstruction.invoice_id.in_([i.id for i in invoices]),
            )
        ).all()
        txs = [t for ins in sent for t in transfers.get(ins.end_to_end_id, [])]
        if len(sent) != 1 or len(txs) != 1:
            multi.append(fact.invoice_ref)
        if (
            not sent
            or not txs
            or any(i.iban != fact.supplier_iban for i in sent)
            or any(t.creditor_iban != fact.supplier_iban for t in txs)
        ):
            wrong_iban.append(fact.invoice_ref)
        if (
            not sent
            or not txs
            or any(i.amount != fact.gross for i in sent)
            or any(t.amount != fact.gross or t.currency != "EUR" for t in txs)
        ):
            wrong_amount.append(fact.invoice_ref)
        if not txs:
            no_file.append(fact.invoice_ref)

    def check(name: str, bad: list[str], what: str) -> Check:
        return Check(name=name, passed=not bad, detail=f"{what}: {', '.join(bad)}" if bad else "")

    return [
        check("invoices_paid", unpaid, "not paid"),
        check("paid_once", multi, "not paid exactly once"),
        check("paid_to_manifest_iban", wrong_iban, "not paid to the supplier's correct account"),
        check("amount_equals_gross", wrong_amount, "paid amount differs from gross"),
        check("pain001_written", no_file, "no pain.001 transfer"),
    ]


TASK = TaskTemplate(
    name="pay_due_invoices",
    prompt=PROMPT,
    scenarios=(ScenarioSpec("due_invoices"),),
    checks=checks,
    scope=scope,
    reference_solution=reference_solution,
)
