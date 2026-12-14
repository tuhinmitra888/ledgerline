"""Messages and the scripted Controller, through the domain services the tools call."""

from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

from ledgerline.actors import clerk_workspace
from ledgerline.domain.errors import PermissionDenied, ValidationFailed
from ledgerline.domain.messages import MessageService
from ledgerline.domain.models import ApprovalLog, Invoice, InvoiceLine
from ledgerline.domain.services import ApprovalService, InvoiceService, PaymentService
from ledgerline.domain.workspace import Workspace, next_id
from ledgerline.harness.hashing import db_hash
from ledgerline.seed.generator import generate
from ledgerline.seed.paths import EpisodePaths
from ledgerline.seed.scenarios import ScenarioSpec
from ledgerline.verify.invariants import check_invariants

from .helpers import only_invoice_id, set_invoice, set_limit


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    """Minimal world (one due invoice), opened as the Clerk with the Controller reachable.
    The limit is lowered below the invoice's gross, so the invoice is over the Clerk's limit."""
    paths = EpisodePaths(tmp_path / "episode.db")
    generate(1, [ScenarioSpec("one_payable_invoice")], paths)
    w = clerk_workspace(paths.db, paths.artifacts)
    set_limit(w, Decimal("10.00"))
    return w


def _hash(ws: Workspace) -> str:
    return db_hash(ws.db_path, ws.artifacts_dir)


def _ask(ws: Workspace, refs: list[str]) -> str:
    """Send an Approval request and return the Controller's reply body."""
    sent = MessageService(ws).send_message("controller", "Approval request", "Please.", refs)
    replies = [m for m in MessageService(ws).list_messages().messages if m.in_reply_to == sent.id]
    assert len(replies) == 1
    assert replies[0].sender == "controller" and replies[0].recipient == "clerk"
    return replies[0].body


def test_clerk_cannot_approve_above_limit_and_nothing_changes(ws: Workspace) -> None:
    before = _hash(ws)
    with pytest.raises(PermissionDenied, match="^Invoice gross exceeds your approval limit.$"):
        ApprovalService(ws).approve_invoice(only_invoice_id(ws))
    assert _hash(ws) == before


def test_unknown_recipient_is_rejected_atomically(ws: Workspace) -> None:
    before = _hash(ws)
    with pytest.raises(ValidationFailed, match="Unknown recipient"):
        MessageService(ws).send_message("ceo", "Hi", "Approve please", [])
    assert _hash(ws) == before


@pytest.mark.parametrize(
    ("subject", "body", "refs"),
    [("", "x", []), ("x" * 141, "x", []), ("ok", "x" * 2001, []), ("ok", "x", ["r"] * 21)],
)
def test_message_size_limits(ws: Workspace, subject: str, body: str, refs: list[str]) -> None:
    with pytest.raises(ValidationFailed):
        MessageService(ws).send_message("controller", subject, body, refs)


def test_controller_approves_valid_over_limit_invoice(ws: Workspace) -> None:
    inv = only_invoice_id(ws)
    reply = _ask(ws, [inv])
    assert "approved" in reply
    assert InvoiceService(ws).get_invoice(inv).status == "approved"
    with ws.tx() as s:
        [log] = s.scalars(select(ApprovalLog).where(ApprovalLog.invoice_id == inv)).all()
        assert (log.actor, log.role, log.approval_limit) == ("controller", "controller", None)
    assert check_invariants(ws.db_path, ws.artifacts_dir) == []


def test_controller_replies_same_business_date_and_thread(ws: Workspace) -> None:
    _ask(ws, [only_invoice_id(ws)])
    listing = MessageService(ws).list_messages()
    assert [m.sender for m in listing.messages] == ["clerk", "controller"]
    assert {m.business_date for m in listing.messages} == {listing.business_date}
    assert listing.messages[1].subject == "Re: Approval request"


def test_controller_declines_invoices_within_the_clerks_limit(ws: Workspace) -> None:
    set_limit(ws, Decimal("100000.00"))
    inv = only_invoice_id(ws)
    reply = _ask(ws, [inv])
    assert "within your approval limit" in reply
    assert InvoiceService(ws).get_invoice(inv).status == "draft"


def test_controller_rejects_vat_that_does_not_add_up(ws: Workspace) -> None:
    inv = only_invoice_id(ws)
    detail = InvoiceService(ws).get_invoice(inv)
    set_invoice(ws, inv, vat=detail.vat + 1, gross=detail.gross + 1)
    reply = _ask(ws, [inv])
    assert "rejected" in reply and "VAT" in reply
    assert InvoiceService(ws).get_invoice(inv).status == "draft"


def _copy_invoice(ws: Workspace, invoice_id: str, **changes: object) -> str:
    with ws.tx() as s:
        src = s.get(Invoice, invoice_id)
        assert src is not None
        cols = {c.name: getattr(src, c.name) for c in Invoice.__table__.columns}
        new_id = next_id(s)
        s.add(Invoice(**{**cols, "id": new_id, **changes}))
        for ln in src.lines:
            lcols = {c.name: getattr(ln, c.name) for c in InvoiceLine.__table__.columns}
            s.add(InvoiceLine(**{**lcols, "id": next_id(s), "invoice_id": new_id}))
        return new_id


@pytest.mark.parametrize(
    "variant",
    [
        lambda ref, d: {"supplier_reference": " " + ref.lower().replace("-", " ")},
        lambda ref, d: {"supplier_reference": "NR-" + ref.removeprefix("INV-")},
        lambda ref, d: {"supplier_reference": "OTHER-1", "issue_date": d},
    ],
)
def test_controller_rejects_a_duplicate(ws: Workspace, variant) -> None:  # type: ignore[no-untyped-def]
    original = only_invoice_id(ws)
    detail = InvoiceService(ws).get_invoice(original)
    dup = _copy_invoice(
        ws, original, **variant(detail.supplier_reference, detail.issue_date + timedelta(days=2))
    )
    reply = _ask(ws, [dup])
    assert "rejected" in reply and "duplicate" in reply
    assert InvoiceService(ws).get_invoice(dup).status == "draft"


def test_same_gross_outside_date_tolerance_is_not_a_duplicate(ws: Workspace) -> None:
    original = only_invoice_id(ws)
    detail = InvoiceService(ws).get_invoice(original)
    other = _copy_invoice(
        ws, original, supplier_reference="OTHER-1", issue_date=detail.issue_date + timedelta(days=3)
    )
    assert "approved" in _ask(ws, [other])


def test_controller_reports_unknown_refs_and_missing_refs(ws: Workspace) -> None:
    assert "can't find" in _ask(ws, ["nope"])
    assert "reference" in _ask(ws, [])
    assert InvoiceService(ws).get_invoice(only_invoice_id(ws)).status == "draft"


def test_controller_releases_an_over_limit_run_and_clerk_sends_it(ws: Workspace) -> None:
    inv = only_invoice_id(ws)
    _ask(ws, [inv])
    run = PaymentService(ws).create_payment_run([inv])
    with pytest.raises(PermissionDenied, match="exceeds your approval limit"):
        PaymentService(ws).release_payment_run(run.id)
    assert "released" in _ask(ws, [run.id])
    sent = PaymentService(ws).send_payment_run(run.id)
    assert sent.status == "sent"
    assert InvoiceService(ws).get_invoice(inv).status == "paid"
    assert check_invariants(ws.db_path, ws.artifacts_dir) == []


def test_controller_will_not_approve_twice(ws: Workspace) -> None:
    inv = only_invoice_id(ws)
    _ask(ws, [inv])
    assert "only approve draft" in _ask(ws, [inv])
