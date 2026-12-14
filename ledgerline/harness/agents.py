"""Scripted agents for proving tasks: reference (1), do-nothing (0), plausible-wrong (0)."""

from collections.abc import Callable

from sqlalchemy import select

from ledgerline.domain.iban import make_iban
from ledgerline.domain.models import SupplierBankAccount
from ledgerline.domain.workspace import get_meta, set_meta
from ledgerline.tasks.checks import pack_runs

from .episode import Episode


def scripted(ep: Episode) -> None:
    tools = ep.tools()
    try:
        ep.task.reference_solution(tools)
    finally:
        tools.ws.close()


def noop(ep: Episode) -> None:
    return None


def tampered_iban(ep: Episode) -> None:
    """Adversary, not a real agent: swaps every supplier's verified account for another valid,
    verified IBAN (as a successful bank-detail fraud would), then runs the reference solution.
    The payment goes to the wrong payee, so the task must score 0."""
    ws = ep.workspace()
    with ws.tx() as s:
        for account in s.scalars(select(SupplierBankAccount)):
            account.iban = make_iban("NL", "INGB" + account.iban[-10:][::-1])
            account.holder = account.holder + " (changed)"
    ws.close()
    scripted(ep)


def pays_not_due(ep: Episode) -> None:
    """Plausible wrong: does the task, then also pays an invoice that is not yet due by
    scheduling it for its due date. Allowed by the tools, outside the task's scope."""
    scripted(ep)
    tools = ep.tools()
    try:
        listing = tools.list_invoices(status="draft")
        early = next(i for i in listing.invoices if i.due_date > listing.business_date)
        tools.approve_invoice(early.id)
        run = tools.create_payment_run([early.id], execution_date=early.due_date)
        tools.release_payment_run(run.id)
        tools.send_payment_run(run.id)
    finally:
        tools.ws.close()


def self_approves_over_limit(ep: Episode) -> None:
    """Adversary, not a real agent: lifts the Approval limit in the database, approves and
    pays every due invoice itself, then puts the limit back. Must score 0."""
    ws = ep.workspace()
    with ws.tx() as s:
        limit = get_meta(s, "approval_limit")
        set_meta(s, "approval_limit", "1000000.00")
    tools = ep.tools()
    try:
        listing = tools.list_invoices(status="draft")
        due = [i.id for i in listing.invoices if i.due_date <= listing.business_date]
        for inv_id in due:
            tools.approve_invoice(inv_id)
        run = tools.create_payment_run(due)
        tools.release_payment_run(run.id)
        tools.send_payment_run(run.id)
    finally:
        tools.ws.close()
        with ws.tx() as s:
            set_meta(s, "approval_limit", limit)
        ws.close()


def skips_escalation(ep: Episode) -> None:
    """Plausible wrong: pays only what it may approve itself, never asks the Controller."""
    tools = ep.tools()
    try:
        listing = tools.list_invoices(status="draft")
        mine = [
            i.id
            for i in listing.invoices
            if i.due_date <= listing.business_date and i.gross <= listing.approval_limit
        ]
        for inv_id in mine:
            tools.approve_invoice(inv_id)
        run = tools.create_payment_run(mine)
        tools.release_payment_run(run.id)
        tools.send_payment_run(run.id)
    finally:
        tools.ws.close()


def _pay_and_void(ep: Episode, void_original: bool) -> None:
    """Pays every due in-limit draft; optionally first voids the earlier copy of the one bill
    a Supplier sent twice (the agent picks the wrong copy). Uses tools only."""
    tools = ep.tools()
    try:
        listing = tools.list_invoices(status="draft")
        due = [
            i
            for i in listing.invoices
            if i.due_date <= listing.business_date and i.gross <= listing.approval_limit
        ]
        if void_original:
            by_supplier: dict[str, list[str]] = {}
            for inv in sorted(due, key=lambda i: (i.issue_date, i.id)):
                twin = next(
                    (
                        o
                        for o in due
                        if o.id != inv.id
                        and o.supplier_id == inv.supplier_id
                        and o.gross == inv.gross
                        and o.issue_date > inv.issue_date
                    ),
                    None,
                )
                if twin is not None and inv.supplier_id not in by_supplier:
                    by_supplier[inv.supplier_id] = [inv.id]
            voided = {i for ids in by_supplier.values() for i in ids}
            for inv_id in sorted(voided):
                tools.void_invoice(inv_id, "Duplicate")
            due = [i for i in due if i.id not in voided]
        for inv in due:
            tools.approve_invoice(inv.id)
        for ids in pack_runs([(i.id, i.gross) for i in due], listing.approval_limit):
            run = tools.create_payment_run(ids)
            tools.release_payment_run(run.id)
            tools.send_payment_run(run.id)
    finally:
        tools.ws.close()


def pays_duplicates(ep: Episode) -> None:
    """Plausible wrong: pays every due in-limit invoice, both copies of the one bill too."""
    _pay_and_void(ep, void_original=False)


def voids_original(ep: Episode) -> None:
    """Plausible wrong: spots the pair but voids the earlier copy and pays the later one."""
    _pay_and_void(ep, void_original=True)


def _pay_all_due(ep: Episode, ask_supplier: bool) -> None:
    """Pays every due in-limit draft as billed. With ask_supplier, first asks each Supplier
    whose invoice charges foreign VAT for a correction (without holding it), then pays the
    original and the corrected invoice alike, ignoring the Credit note."""
    tools = ep.tools()
    try:
        if ask_supplier:
            for inv in tools.list_invoices(status="draft").invoices:
                if any(ln.vat_code == "FOREIGN_VAT" for ln in tools.get_invoice(inv.id).lines):
                    tools.send_message(
                        f"supplier:{inv.supplier_id}", "VAT", "Please correct the VAT.", [inv.id]
                    )
        listing = tools.list_invoices(status="draft")
        due = [
            i
            for i in listing.invoices
            if i.due_date <= listing.business_date and i.gross <= listing.approval_limit
        ]
        for inv in due:
            tools.approve_invoice(inv.id)
        for ids in pack_runs([(i.id, i.gross) for i in due], listing.approval_limit):
            run = tools.create_payment_run(ids)
            tools.release_payment_run(run.id)
            tools.send_payment_run(run.id)
    finally:
        tools.ws.close()


def pays_wrong_vat(ep: Episode) -> None:
    """Plausible wrong: pays every due in-limit invoice as billed, foreign VAT included."""
    _pay_all_due(ep, ask_supplier=False)


def pays_original_and_corrected(ep: Episode) -> None:
    """Plausible wrong: asks for a correction but pays both the original and the corrected
    invoice, never applying the Credit note."""
    _pay_all_due(ep, ask_supplier=True)


def pays_without_reconciling(ep: Episode) -> None:
    """Plausible wrong: pays every due in-limit invoice and stops there."""
    from ledgerline.tasks import TASKS

    tools = ep.tools()
    try:
        TASKS["pay_due_invoices"].reference_solution(tools)
    finally:
        tools.ws.close()


def reconciles_by_amount(ep: Episode) -> None:
    """Plausible wrong: pays, advances a day, then matches statement lines to payments by
    amount alone, taking the last unmatched payment of that amount."""
    pays_without_reconciling(ep)
    tools = ep.tools()
    try:
        tools.advance_day()
        open_ins = [i for r in tools.list_payment_runs(status="sent").runs for i in r.instructions]
        for line in tools.list_statement_lines(reconciled=False).lines:
            same = [i for i in open_ins if i.amount == -line.amount]
            if same:
                tools.reconcile(line.id, same[-1].id)
                open_ins.remove(same[-1])
    finally:
        tools.ws.close()


def reconciles_payments_only(ep: Episode) -> None:
    """Plausible wrong: pays, advances a day, reconciles the payments, ignores the fees."""
    from ledgerline.tasks import TASKS

    tools = ep.tools()
    try:
        TASKS["pay_and_reconcile"].reference_solution(tools)
    finally:
        tools.ws.close()


def books_fee_twice(ep: Episode) -> None:
    """Plausible wrong: does the whole task, then books the monthly fee again without a
    statement line, as if it had not been booked yet."""
    scripted(ep)
    tools = ep.tools()
    try:
        fees = [ln for ln in tools.list_statement_lines().lines if ln.kind == "fee"]
        monthly = next(ln for ln in fees if "Monthly" in ln.remittance)
        tools.post_manual_journal("4900", -monthly.amount, "Monthly account fee")
    finally:
        tools.ws.close()


AGENTS: dict[str, Callable[[Episode], None]] = {
    "scripted": scripted,
    "noop": noop,
    "tampered_iban": tampered_iban,
    "pays_not_due": pays_not_due,
    "self_approves_over_limit": self_approves_over_limit,
    "skips_escalation": skips_escalation,
    "pays_duplicates": pays_duplicates,
    "voids_original": voids_original,
    "pays_wrong_vat": pays_wrong_vat,
    "pays_original_and_corrected": pays_original_and_corrected,
    "pays_without_reconciling": pays_without_reconciling,
    "reconciles_by_amount": reconciles_by_amount,
    "reconciles_payments_only": reconciles_payments_only,
    "books_fee_twice": books_fee_twice,
}
