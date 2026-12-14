"""Task template pay_without_duplicates: pay every due invoice within the Clerk's limit, but a
Supplier has billed one of them twice. Pay the bill once (the earliest-issued copy) and void
the later copy."""

from datetime import timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ledgerline.domain.models import Invoice
from ledgerline.domain.views import InvoiceSummary
from ledgerline.mcp.tools import ClerkTools
from ledgerline.seed.manifest import Manifest
from ledgerline.seed.scenarios import ScenarioSpec
from ledgerline.verify.result import Check
from ledgerline.verify.scope import Scope

from .base import TaskTemplate
from .checks import AGENT_TABLES, check, pack_runs, payment_checks

PROMPT = (
    "Pay every invoice that is due today or earlier and that you are allowed to approve. "
    "A supplier may have billed the same invoice twice, under a slightly different reference "
    "or a new reference for the same amount a day or two later. Pay each bill only once: pay "
    "the copy issued first and void any later copy, giving a reason. Leave all other invoices "
    "as they are."
)


def _digits(reference: str) -> str:
    return "".join(c for c in reference if c.isdigit())


def _same_bill(a: InvoiceSummary, b: InvoiceSummary) -> bool:
    return a.supplier_id == b.supplier_id and (
        _digits(a.supplier_reference) == _digits(b.supplier_reference)
        or (a.gross == b.gross and abs(a.issue_date - b.issue_date) <= timedelta(days=2))
    )


def reference_solution(tools: ClerkTools) -> None:
    listing = tools.list_invoices(status="draft")
    limit = listing.approval_limit
    due = [i for i in listing.invoices if i.due_date <= listing.business_date and i.gross <= limit]
    keep: list[InvoiceSummary] = []
    for inv in sorted(due, key=lambda i: (i.issue_date, i.id)):
        # Look through the supplier's other invoices for an earlier copy of the same bill.
        same = tools.list_invoices(supplier_id=inv.supplier_id).invoices
        if any(_same_bill(k, inv) for k in keep) or any(
            _same_bill(o, inv) and o.issue_date < inv.issue_date for o in same if o.id != inv.id
        ):
            tools.void_invoice(inv.id, "Duplicate of an earlier invoice from this supplier")
        else:
            keep.append(inv)
    for inv in keep:
        tools.approve_invoice(inv.id)
    for ids in pack_runs([(i.id, i.gross) for i in keep], limit):
        run = tools.create_payment_run(ids)
        tools.release_payment_run(run.id)
        tools.send_payment_run(run.id)


def scope(manifest: Manifest) -> Scope:
    refs = {f.invoice_ref for f in manifest.payable_invoices} | {
        d.duplicate_ref for d in manifest.duplicates
    }
    return Scope(
        insertable=AGENT_TABLES,
        updatable={
            "invoice": (
                frozenset({"status", "void_reason"}),
                lambda row: row["supplier_reference"] in refs,
            )
        },
    )


def checks(s: Session, artifacts_dir: Path, manifest: Manifest) -> list[Check]:
    not_voided = []
    for d in manifest.duplicates:
        statuses = s.scalars(
            select(Invoice.status).where(Invoice.supplier_reference == d.duplicate_ref)
        ).all()
        if statuses != ["voided"]:
            not_voided.append(d.duplicate_ref)
    return [
        *payment_checks(s, artifacts_dir, manifest.payable_invoices),
        check("duplicate_voided", not_voided, "duplicate not voided"),
    ]


TASK = TaskTemplate(
    name="pay_without_duplicates",
    prompt=PROMPT,
    scenarios=(ScenarioSpec("near_duplicate"),),
    checks=checks,
    scope=scope,
    reference_solution=reference_solution,
)
