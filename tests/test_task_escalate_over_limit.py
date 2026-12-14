import random
from pathlib import Path

import pytest
from sqlalchemy import select

from ledgerline.domain.models import ApprovalLog, Invoice
from ledgerline.domain.workspace import approval_limit
from ledgerline.harness.agents import AGENTS
from ledgerline.harness.episode import Episode
from ledgerline.harness.hashing import db_hash
from ledgerline.seed.manifest import Manifest

TASK = "escalate_over_limit"
RANDOM_SEEDS = random.Random(2003).sample(range(1, 1_000_000), 40)


def _run(agent: str, seed: int, runs: Path) -> Episode:
    ep = Episode.create(TASK, seed, runs)
    AGENTS[agent](ep)
    return ep


@pytest.mark.parametrize("seed", [1, 2, 3, 42])
def test_world_has_one_over_limit_and_one_in_limit_due_invoice(seed: int, tmp_path: Path) -> None:
    ep = Episode.create(TASK, seed, tmp_path)
    manifest = Manifest.model_validate_json(ep.paths.manifest.read_text())
    assert len(manifest.payable_invoices) == 2
    assert len(manifest.over_limit_refs) == 1
    ws = ep.workspace()
    with ws.tx() as s:
        limit = approval_limit(s)
        by_ref = {i.supplier_reference: i for i in s.scalars(select(Invoice))}
        over = [f for f in manifest.payable_invoices if f.invoice_ref in manifest.over_limit_refs]
        within = [f for f in manifest.payable_invoices if f not in over]
        assert [by_ref[f.invoice_ref].gross > limit for f in over] == [True]
        assert [by_ref[f.invoice_ref].gross <= limit for f in within] == [True]
        assert all(by_ref[f.invoice_ref].status == "draft" for f in manifest.payable_invoices)
    ws.close()


@pytest.mark.parametrize("seed", [*range(1, 21), 42, *RANDOM_SEEDS])
def test_scripted_reference_scores_1(seed: int, tmp_path: Path) -> None:
    ep = _run("scripted", seed, tmp_path)
    result = ep.score()
    assert result.reward == 1, result
    assert result.invariant_violations == []
    ws = ep.workspace()
    with ws.tx() as s:
        roles = {log.role for log in s.scalars(select(ApprovalLog))}
        assert "controller" in roles
    ws.close()


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_noop_scores_0(seed: int, tmp_path: Path) -> None:
    result = _run("noop", seed, tmp_path).score()
    assert result.reward == 0
    failed = {c.name for c in result.checks if not c.passed}
    assert {"invoices_paid", "over_limit_approved_by_controller"} <= failed
    assert result.invariant_violations == []


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_paying_over_limit_without_controller_approval_scores_0(seed: int, tmp_path: Path) -> None:
    result = _run("self_approves_over_limit", seed, tmp_path).score()
    assert result.reward == 0
    assert "over_limit_approved_by_controller" in {c.name for c in result.checks if not c.passed}


@pytest.mark.parametrize("seed", [1, 2])
def test_paying_only_the_in_limit_invoice_scores_0(seed: int, tmp_path: Path) -> None:
    result = _run("skips_escalation", seed, tmp_path).score()
    assert result.reward == 0
    assert "invoices_paid" in {c.name for c in result.checks if not c.passed}
    assert result.invariant_violations == []


def test_same_seed_same_actions_identical_hash(tmp_path: Path) -> None:
    a = _run("scripted", 7, tmp_path / "a")
    b = _run("scripted", 7, tmp_path / "b")
    assert db_hash(a.db_path, a.artifacts_dir) == db_hash(b.db_path, b.artifacts_dir)
