"""006: Task pay_and_reconcile: pay, advance a day, reconcile each payment."""

import random
from collections import Counter
from pathlib import Path

import pytest

from ledgerline.harness.agents import AGENTS
from ledgerline.harness.episode import Episode
from ledgerline.harness.hashing import db_hash
from ledgerline.seed.manifest import Manifest

TASK = "pay_and_reconcile"
RANDOM_SEEDS = random.Random(2006).sample(range(1, 1_000_000), 40)


def _run(agent: str, seed: int, runs: Path) -> Episode:
    ep = Episode.create(TASK, seed, runs)
    AGENTS[agent](ep)
    return ep


@pytest.mark.parametrize("seed", [1, 2, 3, 42])
def test_world_has_two_due_invoices_with_the_same_gross(seed: int, tmp_path: Path) -> None:
    ep = Episode.create(TASK, seed, tmp_path)
    manifest = Manifest.model_validate_json(ep.paths.manifest.read_text())
    assert len(manifest.payable_invoices) >= 2
    grosses = Counter(f.gross for f in manifest.payable_invoices)
    assert max(grosses.values()) == 2  # matching by amount alone is ambiguous
    [twin] = [g for g, n in grosses.items() if n == 2]
    ibans = {f.supplier_iban for f in manifest.payable_invoices if f.gross == twin}
    assert len(ibans) == 2  # the twins come from different suppliers


@pytest.mark.parametrize("seed", [*range(1, 21), 42, *RANDOM_SEEDS])
def test_scripted_reference_scores_1(seed: int, tmp_path: Path) -> None:
    result = _run("scripted", seed, tmp_path).score()
    assert result.reward == 1, result
    assert result.invariant_violations == []


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_noop_scores_0(seed: int, tmp_path: Path) -> None:
    result = _run("noop", seed, tmp_path).score()
    assert result.reward == 0
    failed = {c.name for c in result.checks if not c.passed}
    assert {"invoices_paid", "statement_received", "payments_reconciled"} <= failed


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_paying_without_reconciling_scores_0(seed: int, tmp_path: Path) -> None:
    result = _run("pays_without_reconciling", seed, tmp_path).score()
    assert result.reward == 0
    failed = {c.name for c in result.checks if not c.passed}
    assert failed == {"statement_received", "payments_reconciled"}


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_reconciling_to_the_wrong_instruction_scores_0(seed: int, tmp_path: Path) -> None:
    result = _run("reconciles_by_amount", seed, tmp_path).score()
    assert result.reward == 0
    failed = {c.name for c in result.checks if not c.passed}
    assert "reconciled_to_right_payment" in failed
    assert result.invariant_violations == []


def test_advancing_a_day_in_a_task_without_time_is_out_of_scope(tmp_path: Path) -> None:
    ep = Episode.create("pay_due_invoices", 3, tmp_path)
    AGENTS["scripted"](ep)
    tools = ep.tools()
    try:
        tools.advance_day()
    finally:
        tools.ws.close()
    names = {c.name for c in ep.score().invariant_violations}
    assert "no_out_of_scope_mutation" in names


def test_same_seed_same_actions_identical_hash(tmp_path: Path) -> None:
    a = _run("scripted", 7, tmp_path / "a")
    b = _run("scripted", 7, tmp_path / "b")
    assert db_hash(a.db_path, a.artifacts_dir) == db_hash(b.db_path, b.artifacts_dir)
