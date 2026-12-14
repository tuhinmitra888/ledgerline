"""Task template pay_and_reconcile: pay every due in-limit invoice, advance to the next
business day when the bank's Statement arrives, and reconcile each payment line to the
Payment instruction it belongs to. Two payments share one amount, so only the end-to-end
reference (or payee) tells them apart."""

from pathlib import Path

from sqlalchemy.orm import Session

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
    pack_runs,
    payment_checks,
    reconcile_payments,
    reconciliation_checks,
)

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
    reconcile_payments(tools)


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
    return [
        *payment_checks(s, artifacts_dir, manifest.payable_invoices),
        *reconciliation_checks(s, artifacts_dir, manifest.payable_invoices),
    ]


TASK = TaskTemplate(
    name="pay_and_reconcile",
    prompt=PROMPT,
    scenarios=(ScenarioSpec("twin_amounts"),),
    checks=checks,
    scope=scope,
    reference_solution=reference_solution,
)
