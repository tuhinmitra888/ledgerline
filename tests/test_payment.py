from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from ledgerline.domain import accounts as acc
from ledgerline.domain.errors import InvalidState, PermissionDenied, ValidationFailed
from ledgerline.domain.models import SupplierBankAccount
from ledgerline.domain.services import ApprovalService, InvoiceService, PaymentService
from ledgerline.domain.workspace import Workspace
from ledgerline.iso20022.pain001 import read_transfers, validate_pain001
from ledgerline.verify.invariants import check_invariants
from tests.helpers import balance, only_invoice_id, set_invoice, set_limit


def _approved(ws: Workspace) -> str:
    inv_id = only_invoice_id(ws)
    ApprovalService(ws).approve_invoice(inv_id)
    return inv_id


def test_golden_path_pays_invoice_and_writes_valid_pain001(seeded: Workspace) -> None:
    inv_id = _approved(seeded)
    inv = InvoiceService(seeded).get_invoice(inv_id)
    pay = PaymentService(seeded)

    run = pay.create_payment_run([inv_id])
    assert run.status == "proposed"
    assert run.total == inv.gross
    assert InvoiceService(seeded).get_invoice(inv_id).status == "scheduled"

    assert pay.release_payment_run(run.id).status == "released"
    sent = pay.send_payment_run(run.id)
    assert sent.status == "sent"
    assert sent.file is not None

    assert InvoiceService(seeded).get_invoice(inv_id).status == "paid"
    assert balance(seeded, acc.AP_CONTROL) == 0
    assert balance(seeded, acc.BANK_CLEARING) == -inv.gross

    xml = (seeded.artifacts_dir / sent.file).read_bytes()
    validate_pain001(xml)
    [tx] = read_transfers(xml)
    assert (tx.amount, tx.currency, tx.creditor_iban) == (
        inv.gross,
        "EUR",
        run.instructions[0].iban,
    )
    assert check_invariants(seeded.db_path, seeded.artifacts_dir) == []


def test_run_requires_approved_invoice(seeded: Workspace) -> None:
    with pytest.raises(InvalidState):
        PaymentService(seeded).create_payment_run([only_invoice_id(seeded)])


def test_run_rejects_invoice_not_yet_due(seeded: Workspace) -> None:
    inv_id = _approved(seeded)
    today = InvoiceService(seeded).list_invoices().business_date
    set_invoice(seeded, inv_id, due_date=today + timedelta(days=1))
    with pytest.raises(ValidationFailed, match="not due"):
        PaymentService(seeded).create_payment_run([inv_id])


def test_run_rejects_supplier_without_verified_account(seeded: Workspace) -> None:
    inv_id = _approved(seeded)
    with seeded.tx() as s:
        for a in s.scalars(select(SupplierBankAccount)):
            a.verified = False
    with pytest.raises(ValidationFailed, match="verified"):
        PaymentService(seeded).create_payment_run([inv_id])


def test_run_rejects_empty_and_duplicate_selection(seeded: Workspace) -> None:
    inv_id = _approved(seeded)
    with pytest.raises(ValidationFailed):
        PaymentService(seeded).create_payment_run([])
    with pytest.raises(ValidationFailed):
        PaymentService(seeded).create_payment_run([inv_id, inv_id])


def test_scheduled_invoice_cannot_join_a_second_run(seeded: Workspace) -> None:
    inv_id = _approved(seeded)
    PaymentService(seeded).create_payment_run([inv_id])
    with pytest.raises(InvalidState):
        PaymentService(seeded).create_payment_run([inv_id])


def test_release_above_limit_denied(seeded: Workspace) -> None:
    inv_id = _approved(seeded)
    run = PaymentService(seeded).create_payment_run([inv_id])
    set_limit(seeded, run.total - Decimal("0.01"))
    with pytest.raises(PermissionDenied):
        PaymentService(seeded).release_payment_run(run.id)


def test_send_requires_release_and_happens_once(seeded: Workspace) -> None:
    inv_id = _approved(seeded)
    pay = PaymentService(seeded)
    run = pay.create_payment_run([inv_id])
    with pytest.raises(InvalidState):
        pay.send_payment_run(run.id)
    pay.release_payment_run(run.id)
    pay.send_payment_run(run.id)
    with pytest.raises(InvalidState):
        pay.send_payment_run(run.id)
    assert check_invariants(seeded.db_path, seeded.artifacts_dir) == []
