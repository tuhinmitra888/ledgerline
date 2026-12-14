"""Task template reconcile_month: pay every due in-limit invoice, advance to the next business
day, and reconcile the whole bank Statement: each payment to its Payment instruction, and each
bank fee (per-transfer fees and the monthly account fee) by a Manual journal to bank fees."""

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ledgerline.domain import accounts as acc
from ledgerline.domain.models import JournalEntry, JournalLine, StatementLine
from ledgerline.domain.money import ZERO
from ledgerline.mcp.tools import ClerkTools
from ledgerline.seed.manifest import Manifest
from ledgerline.seed.scenarios import ScenarioSpec
from ledgerline.verify.result import Check
from ledgerline.verify.scope import Scope

from .base import TaskTemplate
from .checks import (
    AGENT_TABLES,
    STATEMENT_TABLES,
    TIME_UPDATABLE,
    bank_entries,
    check,
    pack_runs,
    payment_checks,
    reconcile_payments,
    reconciliation_checks,
)

PROMPT = (
    "Pay every invoice that is due today or earlier and that you are allowed to approve. "
    "Then advance to the next business day, when the bank statement arrives, and reconcile "
    "every line on it: match each payment to the payment it belongs to, and book each bank "
    "fee to the bank fees account with a manual journal. Leave all other invoices as they are."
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
    reconcile_payments(tools)
    for line in tools.list_statement_lines(reconciled=False).lines:
        if line.kind == "fee":
            tools.post_manual_journal(
                acc.BANK_FEES, -line.amount, line.remittance[:140] or "Bank fee", line.id
            )


def scope(manifest: Manifest) -> Scope:
    refs = {f.invoice_ref for f in manifest.payable_invoices}
    return Scope(
        insertable=AGENT_TABLES | STATEMENT_TABLES,
        updatable={
            "invoice": (
                frozenset({"status", "reconciled"}),
                lambda row: row["supplier_reference"] in refs,
            ),
            **TIME_UPDATABLE,
        },
    )


def checks(s: Session, artifacts_dir: Path, manifest: Manifest) -> list[Check]:
    lines = s.scalars(select(StatementLine).order_by(StatementLine.id)).all()
    open_lines = [ln.id for ln in lines if not ln.reconciled]
    if not lines:
        open_lines = ["no statement"]
    # Fees per the bank's own files vs. what the ledger booked to bank fees.
    fees = sum((e.amount for e in bank_entries(s, artifacts_dir) if e.kind == "fee"), ZERO)
    booked = sum(
        (
            ln.debit - ln.credit
            for ln in s.scalars(
                select(JournalLine).where(JournalLine.account_code == acc.BANK_FEES)
            )
        ),
        ZERO,
    )
    bad_fees = [] if fees > ZERO and booked == fees else [f"fees {fees} != booked {booked}"]
    for ln in lines:
        if ln.kind != "fee" or not ln.reconciled:
            continue
        entry = s.get(JournalEntry, ln.journal_entry_id) if ln.journal_entry_id else None
        to_fees = (
            sum((j.debit for j in entry.lines if j.account_code == acc.BANK_FEES), ZERO)
            if entry is not None
            else ZERO
        )
        if to_fees != -ln.amount:
            bad_fees.append(f"fee line {ln.id} not booked to bank fees")
    return [
        *payment_checks(s, artifacts_dir, manifest.payable_invoices),
        *reconciliation_checks(s, artifacts_dir, manifest.payable_invoices),
        check("all_lines_reconciled", open_lines, "statement lines not reconciled"),
        check("fees_booked", bad_fees, "bank fees"),
    ]


TASK = TaskTemplate(
    name="reconcile_month",
    prompt=PROMPT,
    scenarios=(ScenarioSpec("month_end_fees"),),
    checks=checks,
    scope=scope,
    reference_solution=reference_solution,
)
