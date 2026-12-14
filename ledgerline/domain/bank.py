"""Bank simulator, Advance day and Reconciliation.

- Sending a Payment run schedules a bank booking for the next business day after its
  execution date (weekends skipped).
- Advance day moves the Business date one business day and fires every pending Scheduled
  event due by then, in seq order.
- The bank books all of a day's bookings on one camt.053 Statement for the Company bank account
  (no Statement on a day without movement). The file is written as an artifact, then imported:
  Statement lines are parsed from the bank's own file.
- Reconciliation matches one Statement line to one sent Payment instruction of the same amount
  and posts bank clearing -> bank.
"""

import hashlib
import json
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ledgerline.iso20022.camt053 import Entry, TxDetail, parse_camt053, write_camt053
from ledgerline.iso20022.camt053 import Statement as CamtStatement
from ledgerline.iso20022.pain001 import Party

from . import ledger
from .clock import next_business_day
from .errors import InvalidState, NotFound, ValidationFailed
from .models import (
    Artifact,
    CompanyBankAccount,
    Invoice,
    PaymentInstruction,
    PaymentRun,
    ScheduledEvent,
    Statement,
    StatementLine,
)
from .money import ZERO
from .permissions import check_can_propose
from .views import AdvanceDayResult, StatementLineList, StatementLineView, StatementView
from .workspace import Workspace, clock, next_id, set_meta

# The bank's balance on the Company account before the first Statement. The ledger has no
# opening balance yet, so Bank (1100) shows movements only.
OPENING_BALANCE = Decimal("250000.00")
BANK_BOOKING = "bank_booking"


def schedule(s: Session, due: date, kind: str, payload: dict[str, str]) -> None:
    seq = (s.scalar(select(func.max(ScheduledEvent.seq))) or 0) + 1
    s.add(
        ScheduledEvent(
            id=next_id(s),
            seq=seq,
            due_date=due,
            kind=kind,
            payload=json.dumps(payload, sort_keys=True),
            status="pending",
        )
    )


def schedule_booking(s: Session, run: PaymentRun) -> None:
    """The bank books a sent run on the next business day after its execution date."""
    schedule(s, next_business_day(run.execution_date), BANK_BOOKING, {"run_id": run.id})


def _booking_entry(s: Session, run: PaymentRun, ref: str) -> Entry:
    today = clock(s).today()
    return Entry(
        amount=run.total,
        credit=False,
        kind="payment",
        booking_date=today,
        value_date=today,
        account_servicer_ref=ref,
        payment_info_id=run.id.replace("-", "")[:35],
        details=[
            TxDetail(i.end_to_end_id, i.amount, i.creditor_name, i.iban, i.remittance)
            for i in run.instructions
        ],
    )


def fire_due_events(s: Session, artifacts_dir: Path) -> list[Statement]:
    """Fire pending events due by today, in seq order. Returns the Statements produced."""
    today = clock(s).today()
    entries: list[Entry] = []
    events = s.scalars(
        select(ScheduledEvent)
        .where(ScheduledEvent.status == "pending", ScheduledEvent.due_date <= today)
        .order_by(ScheduledEvent.seq)
    ).all()
    handlers: dict[str, Callable[[dict[str, str]], None]] = {}

    def book(payload: dict[str, str]) -> None:
        run = s.get(PaymentRun, payload["run_id"])
        assert run is not None
        ref = hashlib.sha256(f"{run.id}:{today}".encode()).hexdigest()[:16].upper()
        entries.append(_booking_entry(s, run, ref))

    handlers[BANK_BOOKING] = book
    for ev in events:
        handlers[ev.kind](json.loads(ev.payload))
        ev.status = "done"
    if not entries:
        return []
    return [_write_statement(s, artifacts_dir, entries)]


def _write_statement(s: Session, artifacts_dir: Path, entries: list[Entry]) -> Statement:
    today = clock(s).today()
    account = s.scalars(select(CompanyBankAccount).order_by(CompanyBankAccount.id)).first()
    assert account is not None
    last = s.scalars(
        select(Statement)
        .where(Statement.company_bank_account_id == account.id)
        .order_by(Statement.sequence.desc())
    ).first()
    opening = last.closing if last is not None else OPENING_BALANCE
    movement = sum((e.amount if e.credit else -e.amount for e in entries), ZERO)
    sequence = (last.sequence if last is not None else 0) + 1
    camt = CamtStatement(
        message_id=f"CAMT{today:%Y%m%d}{sequence:06d}",
        statement_id=f"STMT-{today.isoformat()}-{sequence}",
        sequence=sequence,
        created_at=clock(s).now(),
        statement_date=today,
        account=Party(account.holder, account.iban, account.bic),
        opening=opening,
        closing=opening + movement,
        entries=entries,
    )
    xml = write_camt053(camt)
    filename = f"camt053-{today.isoformat()}-{sequence}.xml"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    (artifacts_dir / filename).write_bytes(xml)
    art = Artifact(
        id=next_id(s),
        kind="camt.053",
        filename=filename,
        sha256=hashlib.sha256(xml).hexdigest(),
        run_id=None,
    )
    s.add(art)
    return _import(s, account, art, xml)


def _import(s: Session, account: CompanyBankAccount, art: Artifact, xml: bytes) -> Statement:
    """Import the bank's file: one Statement line per transaction detail."""
    camt = parse_camt053(xml)
    st = Statement(
        id=next_id(s),
        company_bank_account_id=account.id,
        bank_statement_id=camt.statement_id,
        sequence=camt.sequence,
        statement_date=camt.statement_date,
        opening=camt.opening,
        closing=camt.closing,
        artifact_id=art.id,
    )
    s.add(st)
    n = 0
    for e in camt.entries:
        sign = Decimal(1) if e.credit else Decimal(-1)
        details = e.details or [TxDetail("", e.amount, "", "", e.info or "")]
        for d in details:
            n += 1
            s.add(
                StatementLine(
                    id=next_id(s),
                    statement_id=st.id,
                    line_no=n,
                    booking_date=e.booking_date,
                    value_date=e.value_date,
                    amount=sign * d.amount,
                    kind=e.kind,
                    end_to_end_id=d.end_to_end_id,
                    counterparty_name=d.counterparty_name,
                    counterparty_iban=d.counterparty_iban,
                    remittance=d.remittance,
                    account_servicer_ref=e.account_servicer_ref,
                    reconciled=False,
                )
            )
    s.flush()
    s.refresh(st)
    return st


def _statement_view(st: Statement) -> StatementView:
    return StatementView(
        id=st.id,
        statement_date=st.statement_date,
        opening=st.opening,
        closing=st.closing,
        lines=len(st.lines),
    )


def _line_view(ln: StatementLine) -> StatementLineView:
    return StatementLineView(
        id=ln.id,
        statement_id=ln.statement_id,
        booking_date=ln.booking_date,
        value_date=ln.value_date,
        amount=ln.amount,
        kind=ln.kind,
        end_to_end_id=ln.end_to_end_id,
        counterparty_name=ln.counterparty_name,
        counterparty_iban=ln.counterparty_iban,
        remittance=ln.remittance,
        reconciled=ln.reconciled,
        payment_instruction_id=ln.payment_instruction_id,
    )


def advance_to(s: Session, artifacts_dir: Path, day: date) -> list[Statement]:
    """Set the Business date and fire what is due (used by Advance day and seed history)."""
    set_meta(s, "business_date", day.isoformat())
    return fire_due_events(s, artifacts_dir)


class BankService:
    def __init__(self, ws: Workspace) -> None:
        self.ws = ws

    def advance_day(self) -> AdvanceDayResult:
        """Move to the next business day; due events fire (Statements arrive)."""
        with self.ws.tx() as s:
            day = clock(s).advance_day().today()
            statements = advance_to(s, self.ws.artifacts_dir, day)
            return AdvanceDayResult(
                business_date=day, statements=[_statement_view(st) for st in statements]
            )

    def list_statement_lines(self, reconciled: bool | None = None) -> StatementLineList:
        with self.ws.tx() as s:
            q = (
                select(StatementLine)
                .join(Statement)
                .order_by(Statement.sequence, StatementLine.line_no)
            )
            if reconciled is not None:
                q = q.where(StatementLine.reconciled == reconciled)
            return StatementLineList(
                business_date=clock(s).today(), lines=[_line_view(ln) for ln in s.scalars(q)]
            )


class ReconciliationService:
    def __init__(self, ws: Workspace) -> None:
        self.ws = ws

    def reconcile(self, statement_line_id: str, payment_instruction_id: str) -> StatementLineView:
        """Match a payment Statement line to a sent Payment instruction of the same amount;
        post bank clearing -> bank and flag the Invoice reconciled."""
        check_can_propose(self.ws.actor)
        with self.ws.tx() as s:
            line = s.get(StatementLine, statement_line_id)
            if line is None:
                raise NotFound("Statement line not found.")
            ins = s.get(PaymentInstruction, payment_instruction_id)
            if ins is None:
                raise NotFound("Payment instruction not found.")
            if line.reconciled:
                raise InvalidState("Statement line is already reconciled.")
            if line.kind != "payment":
                raise ValidationFailed(f"Statement line is a {line.kind}, not a payment.")
            run = s.get(PaymentRun, ins.run_id)
            assert run is not None
            if run.status != "sent":
                raise InvalidState(f"Payment run is {run.status}; only sent payments reconcile.")
            taken = s.scalars(
                select(StatementLine).where(StatementLine.payment_instruction_id == ins.id)
            ).first()
            if taken is not None:
                raise InvalidState("Payment instruction is already reconciled.")
            if line.amount != -ins.amount:
                raise ValidationFailed("Statement line amount does not match the payment amount.")
            ledger.post(s, ledger.PaymentReconciled(line, ins))
            line.reconciled = True
            line.payment_instruction_id = ins.id
            line.reconciled_by = self.ws.actor.user_id
            inv = s.get(Invoice, ins.invoice_id)
            assert inv is not None
            inv.reconciled = True
            return _line_view(line)
