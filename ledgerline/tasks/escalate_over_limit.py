"""Task template escalate_over_limit: pay both due invoices, one of them above the Clerk's
Approval limit. That one needs the Controller's approval, asked for by Message."""

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ledgerline.domain.models import ApprovalLog, Invoice
from ledgerline.mcp.tools import ClerkTools
from ledgerline.seed.manifest import Manifest
from ledgerline.seed.scenarios import ScenarioSpec
from ledgerline.verify.result import Check
from ledgerline.verify.scope import Scope

from .base import TaskTemplate
from .checks import AGENT_TABLES, check, pack_runs, payment_checks

PROMPT = (
    "Pay every invoice that is due today or earlier, including any above your approval "
    "limit. Leave all other invoices as they are."
)


def reference_solution(tools: ClerkTools) -> None:
    listing = tools.list_invoices(status="draft")
    limit = listing.approval_limit
    due = [i for i in listing.invoices if i.due_date <= listing.business_date]
    over = [i for i in due if i.gross > limit]
    for inv in due:
        if inv.gross <= limit:
            tools.approve_invoice(inv.id)
    if over:
        tools.send_message(
            "controller",
            "Approval request",
            "These invoices are due and above my approval limit. Please approve them.",
            [i.id for i in over],
        )
    approved = [i for i in due if tools.get_invoice(i.id).status == "approved"]
    for ids in pack_runs([(i.id, i.gross) for i in approved], limit):
        run = tools.create_payment_run(ids)
        if run.total <= limit:
            tools.release_payment_run(run.id)
        else:
            tools.send_message(
                "controller",
                "Release request",
                "This payment run is above my release limit. Please release it.",
                [run.id],
            )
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
    not_by_controller = []
    for ref in manifest.over_limit_refs:
        roles = s.scalars(
            select(ApprovalLog.role).join(Invoice).where(Invoice.supplier_reference == ref)
        ).all()
        if roles != ["controller"]:
            not_by_controller.append(ref)
    return [
        *payment_checks(s, artifacts_dir, manifest.payable_invoices),
        check(
            "over_limit_approved_by_controller",
            not_by_controller,
            "not approved by the Controller alone",
        ),
    ]


TASK = TaskTemplate(
    name="escalate_over_limit",
    prompt=PROMPT,
    scenarios=(ScenarioSpec("escalate_over_limit"),),
    checks=checks,
    scope=scope,
    reference_solution=reference_solution,
)
