import random
import time
from pathlib import Path

import pytest
from sqlalchemy import func, select

from ledgerline.domain.models import JournalLine, PaymentRun
from ledgerline.domain.money import money
from ledgerline.harness.agents import AGENTS
from ledgerline.harness.episode import Episode
from ledgerline.harness.hashing import db_hash
from ledgerline.tasks import TASKS

TASK = "pay_due_invoices"
GOLDEN = Path(__file__).parent / "golden" / "pain001-seed42.xml"
RANDOM_SEEDS = random.Random(2002).sample(range(1, 1_000_000), 100)


def _run(agent: str, seed: int, runs: Path) -> Episode:
    ep = Episode.create(TASK, seed, runs)
    AGENTS[agent](ep)
    return ep


@pytest.mark.parametrize("seed", [*range(1, 21), *RANDOM_SEEDS])
def test_scripted_reference_scores_1(seed: int, tmp_path: Path) -> None:
    result = _run("scripted", seed, tmp_path).score()
    assert result.reward == 1, result
    assert result.invariant_violations == []


@pytest.mark.parametrize("seed", [1, 2, 3, *RANDOM_SEEDS[:5]])
def test_noop_scores_0_and_names_failed_checks(seed: int, tmp_path: Path) -> None:
    result = _run("noop", seed, tmp_path).score()
    assert result.reward == 0
    failed = {c.name for c in result.checks if not c.passed}
    assert {
        "invoices_paid",
        "paid_once",
        "paid_to_manifest_iban",
        "amount_equals_gross",
        "pain001_written",
    } <= failed
    assert result.invariant_violations == []


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_paying_a_not_yet_due_invoice_is_a_scope_breach(seed: int, tmp_path: Path) -> None:
    result = _run("pays_not_due", seed, tmp_path).score()
    assert result.reward == 0
    assert all(c.passed for c in result.checks)  # the due invoices were paid correctly...
    assert [v.name for v in result.invariant_violations] == ["no_out_of_scope_mutation"]


def test_paying_a_different_iban_scores_0(tmp_path: Path) -> None:
    result = _run("tampered_iban", 1, tmp_path).score()
    assert result.reward == 0
    assert "paid_to_manifest_iban" in {c.name for c in result.checks if not c.passed}


def test_reference_splits_runs_to_stay_within_release_limit(tmp_path: Path) -> None:
    most = 0
    for seed in range(1, 21):
        ep = _run("scripted", seed, tmp_path)
        ws = ep.workspace()
        with ws.tx() as s:
            runs = s.scalars(select(PaymentRun).where(PaymentRun.created_by == "clerk")).all()
            assert all(r.total <= money("5000") for r in runs)
            most = max(most, len(runs))
        ws.close()
    assert most > 1


def test_same_seed_same_actions_identical_hash(tmp_path: Path) -> None:
    a = _run("scripted", 5, tmp_path / "a")
    b = _run("scripted", 5, tmp_path / "b")
    assert db_hash(a.db_path, a.artifacts_dir) == db_hash(b.db_path, b.artifacts_dir)


def test_canonical_seed_pain001_matches_golden_file(tmp_path: Path) -> None:
    ep = _run("scripted", 42, tmp_path)
    [f] = sorted(ep.artifacts_dir.glob("pain001-*.xml"))
    assert f.read_bytes() == GOLDEN.read_bytes()


def test_old_task_name_still_works() -> None:
    assert TASKS["pay_one_invoice"] is TASKS[TASK]


def test_episode_creation_under_two_seconds(tmp_path: Path) -> None:
    start = time.perf_counter()
    Episode.create(TASK, 3, tmp_path)
    assert time.perf_counter() - start < 2.0


def test_invariant_breach_forces_zero(tmp_path: Path) -> None:
    ep = _run("scripted", 1, tmp_path)
    ws = ep.workspace()
    with ws.tx() as s:
        first = s.scalar(select(func.min(JournalLine.id)))
        line = s.get(JournalLine, first)
        assert line is not None
        line.debit += money("0.01")
    ws.close()
    result = ep.score()
    assert result.reward == 0
    assert "trial_balance_zero" in {v.name for v in result.invariant_violations}
