"""006: Advance day, the bank simulator's Statements, and reconciliation."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

from ledgerline.domain import accounts as acc
from ledgerline.domain.bank import BankService, ReconciliationService
from ledgerline.domain.clock import BusinessClock, next_business_day
from ledgerline.domain.errors import InvalidState, NotFound, ValidationFailed
from ledgerline.domain.models import Artifact, Invoice, StatementLine
from ledgerline.domain.services import ApprovalService, PaymentService
from ledgerline.domain.workspace import Workspace, clock
from ledgerline.iso20022.camt053 import parse_camt053, validate_camt053
from ledgerline.verify.invariants import check_invariants
from tests.helpers import balance, only_invoice_id


@pytest.mark.parametrize(
    ("today", "expected"),
    [
        (date(2026, 3, 2), date(2026, 3, 3)),  # Mon -> Tue
        (date(2026, 3, 6), date(2026, 3, 9)),  # Fri -> Mon
        (date(2026, 3, 7), date(2026, 3, 9)),  # Sat -> Mon
        (date(2026, 3, 8), date(2026, 3, 9)),  # Sun -> Mon
    ],
)
def test_next_business_day_skips_weekends(today: date, expected: date) -> None:
    assert next_business_day(today) == expected
    assert BusinessClock(today).advance_day().today() == expected


def _pay(ws: Workspace) -> str:
    inv_id = only_invoice_id(ws)
    ApprovalService(ws).approve_invoice(inv_id)
    run = PaymentService(ws).create_payment_run([inv_id])
    PaymentService(ws).release_payment_run(run.id)
    PaymentService(ws).send_payment_run(run.id)
    return run.id


def _today(ws: Workspace) -> date:
    with ws.tx() as s:
        return clock(s).today()


def test_advance_day_without_movement_moves_the_date_and_brings_no_statement(
    seeded: Workspace,
) -> None:
    before = _today(seeded)
    out = BankService(seeded).advance_day()
    assert out.business_date == next_business_day(before) == _today(seeded)
    assert out.statements == []
    assert BankService(seeded).list_statement_lines().lines == []


def test_sent_run_is_booked_on_the_next_business_day(seeded: Workspace) -> None:
    run_id = _pay(seeded)
    assert BankService(seeded).list_statement_lines().lines == []  # not booked yet
    out = BankService(seeded).advance_day()
    [st] = out.statements
    assert st.statement_date == out.business_date
    [line] = BankService(seeded).list_statement_lines().lines
    run = PaymentService(seeded).get_payment_run(run_id)
    [ins] = run.instructions
    assert line.amount == -ins.amount and line.kind == "payment"
    assert line.end_to_end_id == ins.end_to_end_id
    assert line.counterparty_iban == ins.iban
    assert line.booking_date == out.business_date and not line.reconciled
    # The bank's file is a valid camt.053 that says the same.
    with seeded.tx() as s:
        art = s.scalars(select(Artifact).where(Artifact.kind == "camt.053")).one()
    xml = (seeded.artifacts_dir / art.filename).read_bytes()
    validate_camt053(xml)
    parsed = parse_camt053(xml)
    assert parsed.closing == parsed.opening - ins.amount
    # Firing is once only.
    assert BankService(seeded).advance_day().statements == []
    assert len(BankService(seeded).list_statement_lines().lines) == 1


def test_run_scheduled_for_later_is_booked_after_its_execution_date(seeded: Workspace) -> None:
    inv_id = only_invoice_id(seeded)
    today = _today(seeded)
    later = next_business_day(next_business_day(today))
    ApprovalService(seeded).approve_invoice(inv_id)
    run = PaymentService(seeded).create_payment_run([inv_id], execution_date=later)
    PaymentService(seeded).release_payment_run(run.id)
    PaymentService(seeded).send_payment_run(run.id)
    assert BankService(seeded).advance_day().statements == []
    assert BankService(seeded).advance_day().statements == []
    assert len(BankService(seeded).advance_day().statements) == 1


def test_reconcile_posts_bank_clearing_to_bank_and_flags_the_invoice(seeded: Workspace) -> None:
    run_id = _pay(seeded)
    BankService(seeded).advance_day()
    [line] = BankService(seeded).list_statement_lines().lines
    [ins] = PaymentService(seeded).get_payment_run(run_id).instructions
    out = ReconciliationService(seeded).reconcile(line.id, ins.id)
    assert out.reconciled and out.payment_instruction_id == ins.id
    assert balance(seeded, acc.BANK_CLEARING) == Decimal("0.00")
    assert balance(seeded, acc.BANK) == -ins.amount
    with seeded.tx() as s:
        inv = s.get(Invoice, ins.invoice_id)
        assert inv is not None and inv.reconciled and inv.status == "paid"
    assert check_invariants(seeded.db_path, seeded.artifacts_dir) == []
    with pytest.raises(InvalidState):
        ReconciliationService(seeded).reconcile(line.id, ins.id)
    assert BankService(seeded).list_statement_lines(reconciled=False).lines == []


def test_reconcile_refuses_a_different_amount_or_an_unsent_instruction(seeded: Workspace) -> None:
    run_id = _pay(seeded)
    BankService(seeded).advance_day()
    [line] = BankService(seeded).list_statement_lines().lines
    [ins] = PaymentService(seeded).get_payment_run(run_id).instructions
    with pytest.raises(NotFound):
        ReconciliationService(seeded).reconcile(line.id, line.id)  # not an instruction
    with pytest.raises(NotFound):
        ReconciliationService(seeded).reconcile(ins.id, ins.id)  # not a statement line
    # Amount mismatch (test-only tampering of the bank's line).
    with seeded.tx() as s:
        row = s.get(StatementLine, line.id)
        assert row is not None
        row.amount = row.amount - Decimal("0.01")
    with pytest.raises(ValidationFailed, match="amount"):
        ReconciliationService(seeded).reconcile(line.id, ins.id)


@pytest.mark.parametrize("seed", [3, 5, 8])
def test_seeded_history_is_booked_and_reconciled(seed: int, tmp_path: Path) -> None:
    from ledgerline.domain.models import ScheduledEvent
    from ledgerline.harness.episode import Episode

    ep = Episode.create("pay_due_invoices", seed, tmp_path)
    ws = ep.workspace()
    try:
        lines = BankService(ws).list_statement_lines().lines
        with ws.tx() as s:
            paid = s.scalars(select(Invoice).where(Invoice.status == "paid")).all()
            pending = s.scalars(
                select(ScheduledEvent).where(ScheduledEvent.status == "pending")
            ).all()
        assert paid and len(lines) == len(paid)
        assert all(ln.reconciled and ln.booking_date < _today(ws) for ln in lines)
        assert all(i.reconciled for i in paid) and pending == []
        assert balance(ws, acc.BANK_CLEARING) == Decimal("0.00")
    finally:
        ws.close()
    assert check_invariants(ep.db_path, ep.artifacts_dir) == []
