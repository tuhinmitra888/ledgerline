"""Property: any sequence of domain actions, including requests the Controller answers and
voids, keeps Invariants 1-5 (and 7).

Actions are drawn at random and may be invalid; invalid ones must be rejected with a
DomainError and leave the database exactly as it was (atomic actions).
"""

import shutil
import tempfile
from datetime import timedelta
from pathlib import Path

import pytest
from hypothesis import HealthCheck, event, given, settings
from hypothesis import strategies as st
from sqlalchemy import select

from ledgerline.actors import clerk_workspace
from ledgerline.domain.errors import DomainError
from ledgerline.domain.messages import MessageService
from ledgerline.domain.models import Invoice, PaymentRun
from ledgerline.domain.services import ApprovalService, InvoiceService, PaymentService
from ledgerline.domain.workspace import Workspace, clock
from ledgerline.harness.hashing import db_hash
from ledgerline.seed.generator import generate
from ledgerline.seed.paths import EpisodePaths
from ledgerline.seed.scenarios import ScenarioSpec
from ledgerline.verify.invariants import check_invariants

TEMPLATE_SEEDS = (1, 2, 3, 4)

action = st.one_of(
    st.tuples(st.just("approve"), st.integers(0, 40)),
    st.tuples(
        st.just("create"),
        st.lists(st.integers(0, 40), min_size=0, max_size=4),
        st.integers(-1, 30),
        st.booleans(),
    ),
    st.tuples(st.just("release"), st.integers(0, 10), st.booleans()),
    st.tuples(st.just("send"), st.integers(0, 10), st.booleans()),
    st.tuples(st.just("chain"), st.integers(0, 40)),
    st.tuples(st.just("escalate"), st.integers(0, 40), st.booleans()),
    st.tuples(st.just("void"), st.integers(0, 40)),
)


def _expand(actions: list[tuple[object, ...]]) -> list[tuple[object, ...]]:
    """A chain is approve -> create -> release -> send on one invoice, as separate steps."""
    out: list[tuple[object, ...]] = []
    for act in actions:
        if act[0] == "chain":
            n = act[1]
            out += [
                ("approve", n),
                ("create", [n], 0, False),
                ("release", 10**6, True),
                ("send", 10**6, True),
            ]
        else:
            out.append(act)
    return out


@pytest.fixture(scope="module")
def templates(tmp_path_factory: pytest.TempPathFactory) -> dict[int, EpisodePaths]:
    root = tmp_path_factory.mktemp("templates")
    out = {}
    for seed in TEMPLATE_SEEDS:
        paths = EpisodePaths(root / str(seed) / "episode.db")
        generate(seed, [ScenarioSpec("due_invoices")], paths)
        out[seed] = paths
    return out


def _apply(ws: Workspace, act: tuple[object, ...]) -> None:
    with ws.tx() as s:
        all_invoices = list(s.scalars(select(Invoice).order_by(Invoice.id)))
        invoices = [i.id for i in all_invoices]
        approved = [i for i in all_invoices if i.status == "approved"]
        all_runs = list(s.scalars(select(PaymentRun).order_by(PaymentRun.id)))
        runs = [r.id for r in all_runs]
        by_status = {
            st_: [r.id for r in all_runs if r.status == st_] for st_ in ("proposed", "released")
        }
        today = clock(s).today()
    match act:
        case ("approve", int(n)):
            ApprovalService(ws).approve_invoice(invoices[n % len(invoices)])
        case ("create", list(picks), int(days), True) if approved:
            # Biased toward valid: distinct approved invoices, execution on/after their due dates.
            chosen = list(
                {
                    approved[p % len(approved)].id: approved[p % len(approved)]
                    for p in (picks or [0])[:2]
                }.values()
            )
            execution = max([today, *(i.due_date for i in chosen)]) + timedelta(days=days % 3)
            PaymentService(ws).create_payment_run([i.id for i in chosen], execution)
        case ("create", list(picks), int(days), _):
            ids = [invoices[p % len(invoices)] for p in picks]
            PaymentService(ws).create_payment_run(ids, today + timedelta(days=days))
        case ("release", int(n), bool(valid)) if runs:
            pool = by_status["proposed"] if valid and by_status["proposed"] else runs
            PaymentService(ws).release_payment_run(pool[n % len(pool)])
        case ("send", int(n), bool(valid)) if runs:
            pool = by_status["released"] if valid and by_status["released"] else runs
            PaymentService(ws).send_payment_run(pool[n % len(pool)])
        case ("escalate", int(n), bool(run)):
            # Ask the Controller about an invoice or a payment run (the Controller acts).
            pool = runs if run and runs else invoices
            MessageService(ws).send_message(
                "controller", "Request", "Please", [pool[n % len(pool)]]
            )
        case ("void", int(n)):
            InvoiceService(ws).void_invoice(invoices[n % len(invoices)], "Not payable")
        case _:
            pass


@settings(
    max_examples=500, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(seed=st.sampled_from(TEMPLATE_SEEDS), actions=st.lists(action, max_size=15))
def test_any_action_sequence_keeps_invariants(
    templates: dict[int, EpisodePaths], seed: int, actions: list[tuple[object, ...]]
) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        src = templates[seed]
        paths = EpisodePaths(Path(tmp) / "episode.db")
        shutil.copyfile(src.db, paths.db)
        shutil.copytree(src.artifacts, paths.artifacts)
        ws = clerk_workspace(paths.db, paths.artifacts)
        try:
            for act in _expand(actions):
                before = db_hash(paths.db, paths.artifacts)
                try:
                    _apply(ws, act)
                    event(f"{act[0]} accepted")
                except DomainError:
                    event(f"{act[0]} rejected")
                    assert db_hash(paths.db, paths.artifacts) == before, act
                assert check_invariants(paths.db, paths.artifacts) == [], act
        finally:
            ws.close()
