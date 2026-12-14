from decimal import Decimal

import pytest
from sqlalchemy import select

from ledgerline.domain import accounts as acc
from ledgerline.domain.errors import InvalidState, NotFound, PermissionDenied, ValidationFailed
from ledgerline.domain.models import Invoice, JournalEntry
from ledgerline.domain.permissions import SYSTEM_ACTOR
from ledgerline.domain.services import ApprovalService, InvoiceService, PaymentService
from ledgerline.domain.workspace import Workspace
from ledgerline.verify.invariants import check_invariants
from tests.helpers import balance, only_invoice_id, set_limit


def _entries(ws: Workspace) -> list[str]:
    with ws.tx() as s:
        return [e.source for e in s.scalars(select(JournalEntry).order_by(JournalEntry.seq))]


def test_void_draft_sets_status_and_reason_without_posting(seeded: Workspace) -> None:
    inv_id = only_invoice_id(seeded)
    out = InvoiceService(seeded).void_invoice(inv_id, "Sent twice by the supplier")
    assert out.status == "voided"
    with seeded.tx() as s:
        inv = s.get(Invoice, inv_id)
        assert inv is not None and inv.void_reason == "Sent twice by the supplier"
    assert _entries(seeded) == []
    assert check_invariants(seeded.db_path, seeded.artifacts_dir) == []


def test_void_approved_reverses_the_approval_posting(seeded: Workspace) -> None:
    inv_id = only_invoice_id(seeded)
    ApprovalService(seeded).approve_invoice(inv_id)
    InvoiceService(seeded).void_invoice(inv_id, "Duplicate")
    assert _entries(seeded) == ["approve_invoice", "void_invoice"]
    for code in (acc.AP_CONTROL, acc.GENERAL_EXPENSES, acc.VAT_RECEIVABLE):
        assert balance(seeded, code) == Decimal("0.00")
    assert check_invariants(seeded.db_path, seeded.artifacts_dir) == []


@pytest.mark.parametrize("pay_to", ["scheduled", "paid"])
def test_cannot_void_scheduled_or_paid(seeded: Workspace, pay_to: str) -> None:
    inv_id = only_invoice_id(seeded)
    ApprovalService(seeded).approve_invoice(inv_id)
    run = PaymentService(seeded).create_payment_run([inv_id])
    if pay_to == "paid":
        PaymentService(seeded).release_payment_run(run.id)
        PaymentService(seeded).send_payment_run(run.id)
    with pytest.raises(InvalidState):
        InvoiceService(seeded).void_invoice(inv_id, "Duplicate")
    assert InvoiceService(seeded).get_invoice(inv_id).status == pay_to


def test_cannot_void_twice(seeded: Workspace) -> None:
    inv_id = only_invoice_id(seeded)
    InvoiceService(seeded).void_invoice(inv_id, "Duplicate")
    with pytest.raises(InvalidState):
        InvoiceService(seeded).void_invoice(inv_id, "Duplicate")


def test_reason_is_required(seeded: Workspace) -> None:
    with pytest.raises(ValidationFailed):
        InvoiceService(seeded).void_invoice(only_invoice_id(seeded), "  ")


def test_reason_max_140_chars(seeded: Workspace) -> None:
    with pytest.raises(ValidationFailed):
        InvoiceService(seeded).void_invoice(only_invoice_id(seeded), "x" * 141)


def test_unknown_invoice(seeded: Workspace) -> None:
    with pytest.raises(NotFound):
        InvoiceService(seeded).void_invoice("nope", "Duplicate")


def test_role_without_approval_rights_cannot_void(seeded: Workspace) -> None:
    inv_id = only_invoice_id(seeded)
    system = Workspace(seeded.db_path, seeded.artifacts_dir, SYSTEM_ACTOR)
    try:
        with pytest.raises(PermissionDenied):
            InvoiceService(system).void_invoice(inv_id, "Duplicate")
    finally:
        system.close()


def test_clerk_cannot_void_an_approved_invoice_above_their_limit(seeded: Workspace) -> None:
    inv_id = only_invoice_id(seeded)
    ApprovalService(seeded).approve_invoice(inv_id)
    set_limit(seeded, InvoiceService(seeded).get_invoice(inv_id).gross - Decimal("0.01"))
    with pytest.raises(PermissionDenied, match="limit"):
        InvoiceService(seeded).void_invoice(inv_id, "Duplicate")
    assert InvoiceService(seeded).get_invoice(inv_id).status == "approved"


def test_clerk_may_void_a_draft_above_their_limit(seeded: Workspace) -> None:
    inv_id = only_invoice_id(seeded)
    set_limit(seeded, Decimal("1.00"))
    assert InvoiceService(seeded).void_invoice(inv_id, "Not ours").status == "voided"


def test_list_filters_by_supplier_and_reference(seeded: Workspace) -> None:
    svc = InvoiceService(seeded)
    inv = svc.list_invoices().invoices[0]
    digits = "".join(c for c in inv.supplier_reference if c.isdigit())
    spaced = f"{digits[:4]} {digits[4:]}"  # spacing and missing prefix still match
    assert [i.id for i in svc.list_invoices(supplier_id=inv.supplier_id).invoices] == [inv.id]
    assert svc.list_invoices(supplier_id="other").invoices == []
    assert [i.id for i in svc.list_invoices(reference=spaced).invoices] == [inv.id]
    assert [i.id for i in svc.list_invoices(reference=inv.supplier_reference.lower()).invoices] == [
        inv.id
    ]
    assert svc.list_invoices(reference="999999999999").invoices == []
