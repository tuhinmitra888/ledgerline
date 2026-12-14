"""Roles and permission checks. Enforced here, never in adapters."""

from dataclasses import dataclass
from decimal import Decimal

from .errors import PermissionDenied


@dataclass(frozen=True)
class Role:
    name: str
    can_approve: bool
    can_pay: bool
    limited: bool  # bound by the Seed's Approval limit


CLERK = Role("clerk", can_approve=True, can_pay=True, limited=True)
SYSTEM = Role("system", can_approve=False, can_pay=False, limited=True)
# Scripted colleague: approves Invoices and releases Payment runs above the Clerk's limit.
CONTROLLER = Role("controller", can_approve=True, can_pay=True, limited=False)
# Scripted Supplier: answers Messages and sends documents; no rights in the Company's books.
SUPPLIER = Role("supplier", can_approve=False, can_pay=False, limited=True)


@dataclass(frozen=True)
class Actor:
    user_id: str
    role: Role


CLERK_ACTOR = Actor("clerk", CLERK)
SYSTEM_ACTOR = Actor("system", SYSTEM)
CONTROLLER_ACTOR = Actor("controller", CONTROLLER)


def check_can_approve(
    actor: Actor,
    entered_by: str,
    gross: Decimal,
    limit: Decimal,
    edited_by: str | None = None,
) -> None:
    if not actor.role.can_approve:
        raise PermissionDenied("Your role cannot approve invoices.")
    if entered_by == actor.user_id:
        raise PermissionDenied("Four-eyes rule: you cannot approve an invoice you entered.")
    if edited_by == actor.user_id:
        raise PermissionDenied("Four-eyes rule: you cannot approve an invoice you edited.")
    if actor.role.limited and gross > limit:
        raise PermissionDenied("Invoice gross exceeds your approval limit.")


def check_can_void(actor: Actor, status: str, gross: Decimal, limit: Decimal) -> None:
    """Voiding needs approval rights. Voiding an approved Invoice undoes an approval, so a
    limited role may only void approved Invoices within its own Approval limit."""
    if not actor.role.can_approve:
        raise PermissionDenied("Your role cannot void invoices.")
    if status == "approved" and actor.role.limited and gross > limit:
        raise PermissionDenied("Invoice gross exceeds your approval limit.")


def check_can_edit(actor: Actor) -> None:
    """Correcting a draft (VAT code, hold) is AP work: any role that may approve invoices."""
    if not actor.role.can_approve:
        raise PermissionDenied("Your role cannot edit invoices.")


def check_can_propose(actor: Actor) -> None:
    if not actor.role.can_pay:
        raise PermissionDenied("Your role cannot manage payment runs.")


def check_can_release(actor: Actor, total: Decimal, limit: Decimal) -> None:
    check_can_propose(actor)
    if actor.role.limited and total > limit:
        raise PermissionDenied("Payment run total exceeds your approval limit.")
