"""007: Task reconcile_month: payments and bank fees on one Statement."""

import random
from pathlib import Path

import pytest

from ledgerline.harness.agents import AGENTS
from ledgerline.harness.episode import Episode
from ledgerline.harness.hashing import db_hash

TASK = "reconcile_month"
RANDOM_SEEDS = random.Random(2007).sample(range(1, 1_000_000), 40)


def _run(agent: str, seed: int, runs: Path) -> Episode:
    ep = Episode.create(TASK, seed, runs)
    AGENTS[agent](ep)
    return ep


@pytest.mark.parametrize("seed", [1, 2, 42])
def test_statement_has_payments_and_fees(seed: int, tmp_path: Path) -> None:
    ep = _run("pays_without_reconciling", seed, tmp_path)
    tools = ep.tools()
    try:
        tools.advance_day()
        lines = tools.list_statement_lines(reconciled=False).lines
    finally:
        tools.ws.close()
    kinds = [ln.kind for ln in lines]
    assert kinds.count("payment") >= 2
    assert kinds.count("fee") >= 2  # transfer fees and the monthly account fee
    assert len({ln.statement_id for ln in lines}) == 1  # all on one Statement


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
    assert {"invoices_paid", "all_lines_reconciled", "fees_booked"} <= failed


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_booking_a_fee_twice_scores_0(seed: int, tmp_path: Path) -> None:
    result = _run("books_fee_twice", seed, tmp_path).score()
    assert result.reward == 0
    failed = {c.name for c in result.checks if not c.passed}
    assert failed == {"fees_booked"}


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_skipping_the_fees_scores_0(seed: int, tmp_path: Path) -> None:
    result = _run("reconciles_payments_only", seed, tmp_path).score()
    assert result.reward == 0
    failed = {c.name for c in result.checks if not c.passed}
    assert failed == {"all_lines_reconciled", "fees_booked"}


def test_same_seed_same_actions_identical_hash(tmp_path: Path) -> None:
    a = _run("scripted", 7, tmp_path / "a")
    b = _run("scripted", 7, tmp_path / "b")
    assert db_hash(a.db_path, a.artifacts_dir) == db_hash(b.db_path, b.artifacts_dir)
