"""007: bank fees on Statements and the Manual journal."""

from decimal import Decimal

import pytest

from ledgerline.domain import accounts as acc
from ledgerline.domain.bank import BankService, ManualJournalService, ReconciliationService
from ledgerline.domain.errors import InvalidState, PermissionDenied, ValidationFailed
from ledgerline.domain.models import CompanyBankAccount
from ledgerline.domain.permissions import SYSTEM_ACTOR
from ledgerline.domain.services import ApprovalService, PaymentService
from ledgerline.domain.workspace import Workspace
from ledgerline.verify.invariants import check_invariants
from tests.helpers import balance, only_invoice_id


def _with_transfer_fee(ws: Workspace, fee: str) -> None:
    with ws.tx() as s:
        for account in s.query(CompanyBankAccount):
            account.transfer_fee = Decimal(fee)


def _pay_and_advance(ws: Workspace) -> None:
    inv_id = only_invoice_id(ws)
    ApprovalService(ws).approve_invoice(inv_id)
    run = PaymentService(ws).create_payment_run([inv_id])
    PaymentService(ws).release_payment_run(run.id)
    PaymentService(ws).send_payment_run(run.id)
    BankService(ws).advance_day()


def _fee_line_id(ws: Workspace) -> str:
    [fee] = [ln for ln in BankService(ws).list_statement_lines().lines if ln.kind == "fee"]
    return fee.id


def test_no_fee_by_default(seeded: Workspace) -> None:
    _pay_and_advance(seeded)
    assert [ln.kind for ln in BankService(seeded).list_statement_lines().lines] == ["payment"]


def test_transfer_fee_is_a_separate_fee_line(seeded: Workspace) -> None:
    _with_transfer_fee(seeded, "0.35")
    _pay_and_advance(seeded)
    lines = BankService(seeded).list_statement_lines().lines
    assert [ln.kind for ln in lines] == ["payment", "fee"]
    assert lines[1].amount == Decimal("-0.35") and lines[1].remittance


def test_manual_journal_books_a_fee_line_to_bank_fees(seeded: Workspace) -> None:
    _with_transfer_fee(seeded, "0.35")
    _pay_and_advance(seeded)
    line_id = _fee_line_id(seeded)
    out = ManualJournalService(seeded).post_manual_journal(
        acc.BANK_FEES, Decimal("0.35"), "Transfer fee", line_id
    )
    assert out is not None and out.reconciled and out.journal_entry_id is not None
    assert balance(seeded, acc.BANK_FEES) == Decimal("0.35")
    assert check_invariants(seeded.db_path, seeded.artifacts_dir) == []
    with pytest.raises(InvalidState):
        ManualJournalService(seeded).post_manual_journal(
            acc.BANK_FEES, Decimal("0.35"), "Again", line_id
        )


@pytest.mark.parametrize(
    "account", [acc.GENERAL_EXPENSES, acc.AP_CONTROL, acc.BANK, acc.VAT_RECEIVABLE, "9999"]
)
def test_manual_journal_to_any_other_account_is_rejected(seeded: Workspace, account: str) -> None:
    with pytest.raises(ValidationFailed, match="only"):
        ManualJournalService(seeded).post_manual_journal(account, Decimal("1.00"), "x")


def test_write_off_account_is_allowed_without_a_line(seeded: Workspace) -> None:
    ManualJournalService(seeded).post_manual_journal(
        acc.WRITE_OFFS, Decimal("0.02"), "Rounding difference"
    )
    assert balance(seeded, acc.WRITE_OFFS) == Decimal("0.02")
    assert balance(seeded, acc.BANK) == Decimal("-0.02")


@pytest.mark.parametrize("amount", ["0.00", "-1.00", "100.01", "0.005"])
def test_manual_journal_amount_must_be_positive_cents_under_the_threshold(
    seeded: Workspace, amount: str
) -> None:
    with pytest.raises(ValidationFailed):
        ManualJournalService(seeded).post_manual_journal(acc.BANK_FEES, Decimal(amount), "x")


def test_manual_journal_must_match_its_line_and_not_a_payment(seeded: Workspace) -> None:
    _with_transfer_fee(seeded, "0.35")
    _pay_and_advance(seeded)
    with pytest.raises(ValidationFailed, match="amount"):
        ManualJournalService(seeded).post_manual_journal(
            acc.BANK_FEES, Decimal("0.36"), "Fee", _fee_line_id(seeded)
        )
    [pay] = [ln for ln in BankService(seeded).list_statement_lines().lines if ln.kind == "payment"]
    with pytest.raises(ValidationFailed, match="payment"):
        ManualJournalService(seeded).post_manual_journal(
            acc.BANK_FEES, -pay.amount if -pay.amount <= 100 else Decimal("1.00"), "Fee", pay.id
        )
    [run] = PaymentService(seeded).list_payment_runs(status="sent").runs
    with pytest.raises(ValidationFailed, match="not a payment"):
        ReconciliationService(seeded).reconcile(_fee_line_id(seeded), run.instructions[0].id)


def test_memo_is_required_and_system_cannot_post(seeded: Workspace) -> None:
    with pytest.raises(ValidationFailed):
        ManualJournalService(seeded).post_manual_journal(acc.BANK_FEES, Decimal("1.00"), " ")
    sys = Workspace(seeded.db_path, seeded.artifacts_dir, SYSTEM_ACTOR)
    try:
        with pytest.raises(PermissionDenied):
            ManualJournalService(sys).post_manual_journal(acc.BANK_FEES, Decimal("1.00"), "x")
    finally:
        sys.close()
