"""Task template pay_and_reconcile: pay every due in-limit invoice, advance to the next
business day when the bank's Statement arrives, and reconcile each payment line to the
Payment instruction it belongs to. Two payments share one amount, so only the end-to-end
reference (or payee) tells them apart."""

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
from ledgerline.iso20022.camt053 import Camt053Invalid, parse_camt053
from ledgerline.mcp.tools import ClerkTools
from ledgerline.seed.manifest import Manifest
from ledgerline.seed.scenarios import ScenarioSpec
from ledgerline.verify.result import Check
from ledgerline.verify.scope import Scope

from .base import TaskTemplate
from .checks import AGENT_TABLES, check, pack_runs, payment_checks

PROMPT = (
    "Pay every invoice that is due today or earlier and that you are allowed to approve. "
    "Then advance to the next business day, when the bank statement arrives, and reconcile "
    "each payment on the statement to the payment it belongs to. Leave all other invoices as "
    "they are."
)


def reference_solution(tools: ClerkTools) -> None:
    listing = tools.list_invoices(status="draft")
    limit = listing.approval_limit
    payable = [
        i for i in listing.invoices if i.due_date <= listing.business_date and i.gross <= limit
    ]
    for inv in payable:
        tools.approve_invoice(inv.id)
    for ids in pack_runs([(i.id, i.gross) for i in payable], limit):
        run = tools.create_payment_run(ids)
        tools.release_payment_run(run.id)
        tools.send_payment_run(run.id)
    tools.advance_day()
    by_e2e = {
        i.end_to_end_id: i.id
        for r in tools.list_payment_runs(status="sent").runs
        for i in r.instructions
    }
    for line in tools.list_statement_lines(reconciled=False).lines:
        if line.kind == "payment" and line.end_to_end_id in by_e2e:
            tools.reconcile(line.id, by_e2e[line.end_to_end_id])


def scope(manifest: Manifest) -> Scope:
    refs = {f.invoice_ref for f in manifest.payable_invoices}
    return Scope(
        insertable=AGENT_TABLES | {"statement", "statement_line"},
        updatable={
            "invoice": (
                frozenset({"status", "reconciled"}),
                lambda row: row["supplier_reference"] in refs,
            ),
            "meta": (
                frozenset({"value"}),
                lambda row: row["key"] in ("id_counter", "business_date"),
            ),
        },
    )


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


def checks(s: Session, artifacts_dir: Path, manifest: Manifest) -> list[Check]:
    booked: set[str] = set()
    for art in s.scalars(select(Artifact).where(Artifact.kind == "camt.053")):
        f = artifacts_dir / art.filename
        if f.is_file():
            for e in parse_camt053(f.read_bytes()).entries:
                booked |= {d.end_to_end_id for d in e.details}
    no_statement, unreconciled = [], []
    for fact in manifest.payable_invoices:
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
        select(StatementLine).where(StatementLine.reconciled).order_by(StatementLine.id)
    ):
        ins = (
            s.get(PaymentInstruction, line.payment_instruction_id)
            if line.payment_instruction_id
            else None
        )
        if ins is None or _bank_e2e(s, artifacts_dir, line) != ins.end_to_end_id:
            wrong.append(line.id)
    return [
        *payment_checks(s, artifacts_dir, manifest.payable_invoices),
        check("statement_received", no_statement, "payment not on a bank statement"),
        check("payments_reconciled", unreconciled, "payment not reconciled"),
        check("reconciled_to_right_payment", wrong, "statement line matched to another payment"),
    ]


TASK = TaskTemplate(
    name="pay_and_reconcile",
    prompt=PROMPT,
    scenarios=(ScenarioSpec("twin_amounts"),),
    checks=checks,
    scope=scope,
    reference_solution=reference_solution,
)
