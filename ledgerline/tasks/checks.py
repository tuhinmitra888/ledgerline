"""Verifier checks and helpers shared by Task templates."""

from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ledgerline.domain.models import (
    Artifact,
    Invoice,
    PaymentInstruction,
    PaymentRun,
    Statement,
    StatementLine,
)
from ledgerline.iso20022.camt053 import Camt053Invalid, Entry, parse_camt053
from ledgerline.iso20022.pain001 import ReadTransfer, read_transfers
from ledgerline.mcp.tools import ClerkTools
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


# In tasks where the agent advances time: the date moves, and planted events fire once.
TIME_UPDATABLE = {
    "meta": (
        frozenset({"value"}),
        lambda row: row["key"] in ("id_counter", "business_date"),
    ),
    "scheduled_event": (frozenset({"status"}), lambda row: row["status"] == "pending"),
}
# Rows a day's bank Statement adds.
STATEMENT_TABLES = frozenset({"statement", "statement_line"})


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


def _bank_e2e(s: Session, artifacts_dir: Path, line: StatementLine) -> str | None:
    """The end-to-end id the bank's own file gives for this Statement line."""
    st = s.get(Statement, line.statement_id)
    art = s.get(Artifact, st.artifact_id) if st is not None else None
    f = artifacts_dir / art.filename if art is not None else None
    if f is None or not f.is_file():
        return None
    try:
        camt = parse_camt053(f.read_bytes())
    except Camt053Invalid:
        return None
    # Same flattening as the import: one line per transaction detail, or per bare entry.
    flat = [x for e in camt.entries for x in ([d.end_to_end_id for d in e.details] or [""])]
    return flat[line.line_no - 1] if 0 < line.line_no <= len(flat) else None


def bank_entries(s: Session, artifacts_dir: Path) -> list[Entry]:
    """Every entry in the bank's own camt.053 files (the truth the agent can't edit)."""
    out: list[Entry] = []
    for art in s.scalars(
        select(Artifact).where(Artifact.kind == "camt.053").order_by(Artifact.filename)
    ):
        f = artifacts_dir / art.filename
        if f.is_file():
            out += parse_camt053(f.read_bytes()).entries
    return out


def reconcile_payments(tools: ClerkTools) -> None:
    """Reference step: match each unreconciled payment line to its instruction by end-to-end
    reference."""
    by_e2e = {
        i.end_to_end_id: i.id
        for r in tools.list_payment_runs(status="sent").runs
        for i in r.instructions
    }
    for line in tools.list_statement_lines(reconciled=False).lines:
        if line.kind == "payment" and line.end_to_end_id in by_e2e:
            tools.reconcile(line.id, by_e2e[line.end_to_end_id])


def reconciliation_checks(
    s: Session, artifacts_dir: Path, facts: list[PayableInvoiceFact]
) -> list[Check]:
    """Each payable Invoice's payment is on a bank Statement and reconciled, and every
    reconciled line belongs to the payment it was matched to (per the bank's file)."""
    booked = {d.end_to_end_id for e in bank_entries(s, artifacts_dir) for d in e.details}
    no_statement, unreconciled = [], []
    for fact in facts:
        inv = s.scalars(select(Invoice).where(Invoice.supplier_reference == fact.invoice_ref)).one()
        sent = s.scalars(
            select(PaymentInstruction)
            .join(PaymentRun)
            .where(PaymentRun.status == "sent", PaymentInstruction.invoice_id == inv.id)
        ).all()
        if not sent or any(i.end_to_end_id not in booked for i in sent):
            no_statement.append(fact.invoice_ref)
        matched = [
            s.scalars(
                select(StatementLine).where(StatementLine.payment_instruction_id == i.id)
            ).first()
            for i in sent
        ]
        if not sent or not inv.reconciled or any(m is None for m in matched):
            unreconciled.append(fact.invoice_ref)
    wrong = []
    for line in s.scalars(
        select(StatementLine)
        .where(StatementLine.reconciled, StatementLine.kind == "payment")
        .order_by(StatementLine.id)
    ):
        ins = (
            s.get(PaymentInstruction, line.payment_instruction_id)
            if line.payment_instruction_id
            else None
        )
        if ins is None or _bank_e2e(s, artifacts_dir, line) != ins.end_to_end_id:
            wrong.append(line.id)
    return [
        check("statement_received", no_statement, "payment not on a bank statement"),
        check("payments_reconciled", unreconciled, "payment not reconciled"),
        check("reconciled_to_right_payment", wrong, "statement line matched to another payment"),
    ]
