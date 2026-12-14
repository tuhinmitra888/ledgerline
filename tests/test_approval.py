from decimal import Decimal

import pytest

from ledgerline.domain import accounts as acc
from ledgerline.domain.errors import InvalidState, NotFound, PermissionDenied
from ledgerline.domain.services import ApprovalService, InvoiceService
from ledgerline.domain.workspace import Workspace
from ledgerline.verify.invariants import check_invariants
from tests.helpers import balance, only_invoice_id, set_invoice, set_limit


def test_approve_posts_expense_vat_and_ap(seeded: Workspace) -> None:
    inv_id = only_invoice_id(seeded)
    inv = InvoiceService(seeded).get_invoice(inv_id)

    ApprovalService(seeded).approve_invoice(inv_id)

    assert InvoiceService(seeded).get_invoice(inv_id).status == "approved"
    assert balance(seeded, acc.GENERAL_EXPENSES) == inv.net
    assert balance(seeded, acc.VAT_RECEIVABLE) == inv.vat
    assert balance(seeded, acc.AP_CONTROL) == -inv.gross
    assert [v.name for v in check_invariants(seeded.db_path, seeded.artifacts_dir)] == []


def test_four_eyes_blocks_approving_own_entry(seeded: Workspace) -> None:
    inv_id = only_invoice_id(seeded)
    set_invoice(seeded, inv_id, entered_by="clerk")
    with pytest.raises(PermissionDenied, match="Four-eyes"):
        ApprovalService(seeded).approve_invoice(inv_id)
    assert InvoiceService(seeded).get_invoice(inv_id).status == "draft"
    assert balance(seeded, acc.AP_CONTROL) == 0


def test_over_limit_is_denied(seeded: Workspace) -> None:
    inv_id = only_invoice_id(seeded)
    set_limit(seeded, InvoiceService(seeded).get_invoice(inv_id).gross - Decimal("0.01"))
    with pytest.raises(PermissionDenied, match="limit"):
        ApprovalService(seeded).approve_invoice(inv_id)


def test_exactly_at_limit_is_allowed(seeded: Workspace) -> None:
    inv_id = only_invoice_id(seeded)
    set_limit(seeded, InvoiceService(seeded).get_invoice(inv_id).gross)
    ApprovalService(seeded).approve_invoice(inv_id)
    assert InvoiceService(seeded).get_invoice(inv_id).status == "approved"


def test_cannot_approve_twice(seeded: Workspace) -> None:
    inv_id = only_invoice_id(seeded)
    ApprovalService(seeded).approve_invoice(inv_id)
    with pytest.raises(InvalidState):
        ApprovalService(seeded).approve_invoice(inv_id)
    assert balance(seeded, acc.AP_CONTROL) == -InvoiceService(seeded).get_invoice(inv_id).gross


def test_unknown_invoice(seeded: Workspace) -> None:
    with pytest.raises(NotFound):
        ApprovalService(seeded).approve_invoice("nope")
