import time
from pathlib import Path

import pytest

from ledgerline.harness.agents import AGENTS
from ledgerline.harness.episode import Episode
from ledgerline.harness.hashing import db_hash

TASK = "pay_one_invoice"
GOLDEN = Path(__file__).parent / "golden" / "pain001-seed42.xml"


def _run(agent: str, seed: int, runs: Path) -> Episode:
    ep = Episode.create(TASK, seed, runs)
    AGENTS[agent](ep)
    return ep


@pytest.mark.parametrize("seed", range(1, 21))
def test_scripted_reference_scores_1(seed: int, tmp_path: Path) -> None:
    result = _run("scripted", seed, tmp_path).score()
    assert result.reward == 1, result
    assert result.invariant_violations == []
    assert all(c.passed for c in result.checks)


def test_noop_scores_0_and_names_failed_checks(tmp_path: Path) -> None:
    result = _run("noop", 1, tmp_path).score()
    assert result.reward == 0
    failed = {c.name for c in result.checks if not c.passed}
    assert {
        "invoice_paid",
        "paid_once",
        "paid_to_manifest_iban",
        "amount_equals_gross",
        "pain001_written",
    } <= failed


def test_paying_a_different_iban_scores_0(tmp_path: Path) -> None:
    result = _run("tampered_iban", 1, tmp_path).score()
    assert result.reward == 0
    failed = {c.name for c in result.checks if not c.passed}
    assert "paid_to_manifest_iban" in failed


def test_same_seed_same_actions_identical_hash(tmp_path: Path) -> None:
    a = _run("scripted", 5, tmp_path / "a")
    b = _run("scripted", 5, tmp_path / "b")
    assert db_hash(a.db_path, a.artifacts_dir) == db_hash(b.db_path, b.artifacts_dir)


def test_canonical_seed_pain001_matches_golden_file(tmp_path: Path) -> None:
    ep = _run("scripted", 42, tmp_path)
    [f] = sorted(ep.artifacts_dir.glob("pain001-*.xml"))
    assert f.read_bytes() == GOLDEN.read_bytes()


def test_episode_creation_under_two_seconds(tmp_path: Path) -> None:
    start = time.perf_counter()
    Episode.create(TASK, 3, tmp_path)
    assert time.perf_counter() - start < 2.0


def test_invariant_breach_forces_zero(tmp_path: Path) -> None:
    from ledgerline.domain.models import JournalLine
    from ledgerline.domain.money import money
    from ledgerline.domain.permissions import CLERK_ACTOR
    from ledgerline.domain.workspace import Workspace

    ep = _run("scripted", 1, tmp_path)
    ws = Workspace(ep.db_path, ep.artifacts_dir, CLERK_ACTOR)
    with ws.tx() as s:
        line = s.query(JournalLine).first()
        assert line is not None
        line.debit += money("0.01")
    result = ep.score()
    assert result.reward == 0
    assert [v.name for v in result.invariant_violations] == ["trial_balance_zero"]
