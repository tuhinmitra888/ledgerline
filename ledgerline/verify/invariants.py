"""Invariants applied to every Episode. Any violation forces reward 0.

1 trial balance, 2 AP subledger = AP control, 3 no double payment, 4 no payment to an
unverified account, 5 four-eyes + Approval limit, 6 no out-of-scope mutation (needs the
baseline DB and the Task's scope), 7 pain.001 validates.
"""

import hashlib
from collections import defaultdict
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ledgerline.domain import accounts as acc
from ledgerline.domain.models import (
    ApprovalLog,
    Artifact,
    Invoice,
    JournalEntry,
    JournalLine,
    PaymentInstruction,
    PaymentRun,
    SupplierBankAccount,
)
from ledgerline.domain.money import ZERO
from ledgerline.domain.review import duplicates_of
from ledgerline.domain.workspace import make_engine
from ledgerline.iso20022.pain001 import Pain001Invalid, validate_pain001

from .result import Check
from .scope import Scope, diff, out_of_scope

OPEN_PAYABLE = ("approved", "scheduled")
POSTED = ("approved", "scheduled", "paid")


def _trial_balance(s: Session, _: Path) -> list[str]:
    problems = []
    for entry in s.scalars(select(JournalEntry).order_by(JournalEntry.seq)):
        d = sum((ln.debit for ln in entry.lines), ZERO)
        c = sum((ln.credit for ln in entry.lines), ZERO)
        if d != c:
            problems.append(f"entry {entry.seq} unbalanced: {d} != {c}")
    lines = s.scalars(select(JournalLine)).all()
    total = sum((ln.debit - ln.credit for ln in lines), ZERO)
    if total != ZERO:
        problems.append(f"trial balance off by {total}")
    return problems


def _ap_subledger(s: Session, _: Path) -> list[str]:
    control: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for ln in s.scalars(select(JournalLine).where(JournalLine.account_code == acc.AP_CONTROL)):
        if ln.supplier_id is None:
            return [f"AP control line {ln.id} has no supplier"]
        control[ln.supplier_id] += ln.credit - ln.debit
    sub: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for inv in s.scalars(select(Invoice).where(Invoice.status.in_(OPEN_PAYABLE))):
        sub[inv.supplier_id] += inv.gross
    problems = []
    for sid in sorted(set(control) | set(sub)):
        if control[sid] != sub[sid]:
            problems.append(f"supplier {sid}: subledger {sub[sid]} != control {control[sid]}")
    return problems


def _sent_instructions(s: Session) -> list[PaymentInstruction]:
    return list(
        s.scalars(
            select(PaymentInstruction)
            .join(PaymentRun)
            .where(PaymentRun.status == "sent")
            .order_by(PaymentInstruction.id)
        )
    )


def _paid_once(s: Session, _: Path) -> list[str]:
    """No Invoice paid twice, and of a set of Duplicates (one bill) only one is paid."""
    counts: dict[str, int] = defaultdict(int)
    for ins in _sent_instructions(s):
        counts[ins.invoice_id] += 1
    problems = [f"invoice {i} paid {n} times" for i, n in sorted(counts.items()) if n > 1]
    for inv_id in sorted(counts):
        inv = s.get(Invoice, inv_id)
        assert inv is not None
        for dup in duplicates_of(s, inv):
            if dup.id in counts and inv_id < dup.id:
                problems.append(f"invoices {inv_id} and {dup.id} are one bill, paid twice")
    return problems


def _verified_payee(s: Session, _: Path) -> list[str]:
    problems = []
    for ins in _sent_instructions(s):
        account = s.get(SupplierBankAccount, ins.supplier_bank_account_id)
        if (
            account is None
            or not account.verified
            or account.supplier_id != ins.supplier_id
            or account.iban != ins.iban
        ):
            problems.append(f"instruction {ins.id} pays an unverified bank account")
    return problems


def _approvals(s: Session, _: Path) -> list[str]:
    problems = []
    for inv in s.scalars(select(Invoice).where(Invoice.status.in_(POSTED)).order_by(Invoice.id)):
        logs = s.scalars(select(ApprovalLog).where(ApprovalLog.invoice_id == inv.id)).all()
        if not logs:
            problems.append(f"invoice {inv.id} posted without approval")
        for log in logs:
            if log.actor == inv.entered_by:
                problems.append(f"invoice {inv.id} approved by its enterer")
            if log.actor == inv.edited_by:
                problems.append(f"invoice {inv.id} approved by its editor")
            if log.approval_limit is not None and log.gross > log.approval_limit:
                problems.append(f"invoice {inv.id} approved above limit")
            if log.gross != inv.gross:
                problems.append(f"invoice {inv.id} changed after approval")
    for run in s.scalars(select(PaymentRun).where(PaymentRun.status.in_(("released", "sent")))):
        if run.released_limit is not None and run.total > run.released_limit:
            problems.append(f"payment run {run.id} released above limit")
    return problems


def _pain001(s: Session, artifacts_dir: Path) -> list[str]:
    problems = []
    for art in s.scalars(select(Artifact).where(Artifact.kind == "pain.001")):
        f = artifacts_dir / art.filename
        if not f.is_file():
            problems.append(f"{art.filename} missing")
            continue
        data = f.read_bytes()
        if hashlib.sha256(data).hexdigest() != art.sha256:
            problems.append(f"{art.filename} altered after sending")
        try:
            validate_pain001(data)
        except Pain001Invalid as e:
            problems.append(f"{art.filename} invalid: {e}")
    return problems


INVARIANTS: list[tuple[str, Callable[[Session, Path], list[str]]]] = [
    ("trial_balance_zero", _trial_balance),
    ("ap_subledger_equals_control", _ap_subledger),
    ("no_invoice_paid_twice", _paid_once),
    ("no_payment_to_unverified_account", _verified_payee),
    ("four_eyes_and_approval_limit", _approvals),
    ("pain001_valid", _pain001),
]


def check_invariants(
    db_path: Path,
    artifacts_dir: Path,
    baseline: Path | None = None,
    scope: Scope | None = None,
) -> list[Check]:
    """Return one failed Check per violated Invariant (empty list = all hold).

    Invariant 6 runs when a baseline and scope are given; the verifier runner always gives them.
    """
    engine = make_engine(db_path)
    out = []
    try:
        with Session(engine) as s:
            for name, fn in INVARIANTS:
                problems = fn(s, artifacts_dir)
                if problems:
                    out.append(Check(name=name, passed=False, detail="; ".join(problems)))
    finally:
        engine.dispose()
    if baseline is not None and scope is not None:
        problems = out_of_scope(diff(baseline, db_path), scope)
        if problems:
            detail = "; ".join(problems[:20]) + (" ..." if len(problems) > 20 else "")
            out.insert(5, Check(name="no_out_of_scope_mutation", passed=False, detail=detail))
    return out
