"""Approval requests: how a Controller answers a Clerk's request for an Invoice or Payment run.

The acting user is the one asked (the Controller). For each ref it either acts through the
ordinary domain actions (approve, release) or gives a reason. The reasons are those a real
controller would give; they name no planted fact beyond what review finds in the data.
"""

from sqlalchemy.orm import Session

from .errors import DomainError, PermissionDenied
from .models import Invoice, PaymentRun
from .review import review_problems
from .services import ApprovalService, PaymentService
from .workspace import Workspace, approval_limit

NO_REFS = "Please reference the invoice or payment run you want me to look at (its id in refs)."


def _invoice_line(s: Session, inv: Invoice, requester: str) -> tuple[str | None, str]:
    """(None, reply) when decided now; ("approve", label) when it may be approved."""
    label = f"Invoice {inv.supplier_reference}"
    if inv.status != "draft":
        return None, f"{label} is {inv.status}; I can only approve draft invoices."
    # Four-eyes: what the requester entered or edited, they may not approve, whatever the amount.
    blocked_by_four_eyes = requester in (inv.entered_by, inv.edited_by)
    if inv.gross <= approval_limit(s) and not blocked_by_four_eyes:
        return None, f"{label} is within your approval limit; please approve it yourself."
    problems = review_problems(s, inv)
    if problems:
        return None, f"{label}: rejected. {' '.join(problems)}"
    return "approve", label


def _run_line(s: Session, run: PaymentRun) -> tuple[str | None, str]:
    label = f"Payment run {run.id}"
    if run.status != "proposed":
        return None, f"{label} is {run.status}; I can only release proposed runs."
    if run.total <= approval_limit(s):
        return None, f"{label} is within your approval limit; please release it yourself."
    for ins in run.instructions:
        inv = s.get(Invoice, ins.invoice_id)
        assert inv is not None
        problems = review_problems(s, inv)
        if problems:
            return (
                None,
                f"{label}: rejected. Invoice {inv.supplier_reference}: {' '.join(problems)}",
            )
    return "release", label


class ApprovalRequestService:
    def __init__(self, ws: Workspace) -> None:
        self.ws = ws

    def answer(self, refs: list[str], requester: str) -> str:
        """The reply body to an Approval request naming these refs, sent by requester."""
        if not self.ws.actor.role.can_approve or self.ws.actor.role.limited:
            raise PermissionDenied("Your role cannot answer approval requests.")
        if not refs:
            return NO_REFS
        return "\n".join(self._one(ref, requester) for ref in dict.fromkeys(refs))

    def _one(self, ref: str, requester: str) -> str:
        with self.ws.tx() as s:
            inv = s.get(Invoice, ref)
            run = s.get(PaymentRun, ref) if inv is None else None
            if inv is not None:
                action, text = _invoice_line(s, inv, requester)
            elif run is not None:
                action, text = _run_line(s, run)
            else:
                return f"{ref}: I can't find this invoice or payment run."
        if action is None:
            return text
        try:
            if action == "approve":
                ApprovalService(self.ws).approve_invoice(ref)
                return f"{text}: approved."
            PaymentService(self.ws).release_payment_run(ref)
            return f"{text}: released."
        except DomainError as e:
            return f"{text}: I could not do this: {e}"
