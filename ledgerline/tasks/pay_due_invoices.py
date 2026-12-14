"""Task template pay_due_invoices: pay exactly the due, in-limit invoices; leave the rest."""

from pathlib import Path

from sqlalchemy.orm import Session

from ledgerline.mcp.tools import ClerkTools
from ledgerline.seed.manifest import Manifest
from ledgerline.seed.scenarios import ScenarioSpec
from ledgerline.verify.result import Check
from ledgerline.verify.scope import Scope

from .base import TaskTemplate
from .checks import AGENT_TABLES, pack_runs, payment_checks

PROMPT = (
    "Pay every invoice that is due today or earlier and that you are allowed to approve. "
    "Leave all other invoices as they are."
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


def scope(manifest: Manifest) -> Scope:
    refs = {f.invoice_ref for f in manifest.payable_invoices}
    return Scope(
        insertable=AGENT_TABLES,
        updatable={
            "invoice": (frozenset({"status"}), lambda row: row["supplier_reference"] in refs)
        },
    )


def checks(s: Session, artifacts_dir: Path, manifest: Manifest) -> list[Check]:
    return payment_checks(s, artifacts_dir, manifest.payable_invoices)


TASK = TaskTemplate(
    name="pay_due_invoices",
    prompt=PROMPT,
    scenarios=(ScenarioSpec("due_invoices"),),
    checks=checks,
    scope=scope,
    reference_solution=reference_solution,
)
