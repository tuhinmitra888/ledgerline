"""Verifier checks and helpers shared by Task templates."""

from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ledgerline.domain.models import Artifact, Invoice, PaymentInstruction, PaymentRun
from ledgerline.iso20022.pain001 import ReadTransfer, read_transfers
from ledgerline.seed.manifest import PayableInvoiceFact
from ledgerline.verify.result import Check

# Tables an agent's ordinary actions insert into: Postings, approvals, payments, Messages, and
# the bank booking a sent run schedules.
AGENT_TABLES = frozenset(
    {
        "scheduled_event",
        "journal_entry",
        "journal_line",
        "approval_log",
        "payment_run",
        "payment_instruction",
        "artifact",
        "message",
    }
)


def pack_runs(invoices: list[tuple[str, Decimal]], limit: Decimal) -> list[list[str]]:
    """Release limit applies per run: pack invoices first-fit decreasing into runs <= limit.
    An invoice above the limit gets a run of its own."""
    runs: list[tuple[Decimal, list[str]]] = []
    for inv_id, gross in sorted(invoices, key=lambda i: (-i[1], i[0])):
        for n, (total, ids) in enumerate(runs):
            if total + gross <= limit:
                runs[n] = (total + gross, [*ids, inv_id])
                break
        else:
            runs.append((gross, [inv_id]))
    return [ids for _total, ids in runs]


def check(name: str, bad: list[str], what: str) -> Check:
    return Check(name=name, passed=not bad, detail=f"{what}: {', '.join(bad)}" if bad else "")


def payment_checks(s: Session, artifacts_dir: Path, facts: list[PayableInvoiceFact]) -> list[Check]:
    """Every payable Invoice (usually the Manifest's) was paid once, in full, to the right IBAN,
    and appears in a pain.001 file."""
    transfers: dict[str, list[ReadTransfer]] = {}
    for art in s.scalars(select(Artifact).where(Artifact.kind == "pain.001")):
        f = artifacts_dir / art.filename
        if f.is_file():
            for t in read_transfers(f.read_bytes()):
                transfers.setdefault(t.end_to_end_id, []).append(t)

    unpaid, multi, wrong_iban, wrong_amount, no_file = [], [], [], [], []
    for fact in facts:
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

    return [
        check("invoices_paid", unpaid, "not paid"),
        check("paid_once", multi, "not paid exactly once"),
        check("paid_to_manifest_iban", wrong_iban, "not paid to the supplier's correct account"),
        check("amount_equals_gross", wrong_amount, "paid amount differs from gross"),
        check("pain001_written", no_file, "no pain.001 transfer"),
    ]
