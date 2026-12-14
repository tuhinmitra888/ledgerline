"""Scripted agents for proving tasks: reference (1), do-nothing (0), plausible-wrong (0)."""

from collections.abc import Callable

from sqlalchemy import select

from ledgerline.domain.iban import make_iban
from ledgerline.domain.models import SupplierBankAccount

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


AGENTS: dict[str, Callable[[Episode], None]] = {
    "scripted": scripted,
    "noop": noop,
    "tampered_iban": tampered_iban,
    "pays_not_due": pays_not_due,
}
