import json
import random
from pathlib import Path

import pytest
from sqlalchemy import select

from ledgerline.domain.models import Invoice
from ledgerline.domain.review import duplicates_of
from ledgerline.harness.agents import AGENTS
from ledgerline.harness.episode import Episode
from ledgerline.harness.hashing import db_hash
from ledgerline.seed.manifest import Manifest

TASK = "pay_without_duplicates"
RANDOM_SEEDS = random.Random(2004).sample(range(1, 1_000_000), 40)
LEAK_WORDS = ("duplicate", "original", "manifest", "planted", "copy")


def _run(agent: str, seed: int, runs: Path) -> Episode:
    ep = Episode.create(TASK, seed, runs)
    AGENTS[agent](ep)
    return ep


def _manifest(ep: Episode) -> Manifest:
    return Manifest.model_validate_json(ep.paths.manifest.read_text())


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5, 6, 42])
def test_world_plants_one_near_duplicate_of_a_payable_invoice(seed: int, tmp_path: Path) -> None:
    ep = Episode.create(TASK, seed, tmp_path)
    manifest = _manifest(ep)
    assert len(manifest.duplicates) == 1
    fact = manifest.duplicates[0]
    assert fact.original_ref in {f.invoice_ref for f in manifest.payable_invoices}
    assert fact.duplicate_ref not in {f.invoice_ref for f in manifest.payable_invoices}
    ws = ep.workspace()
    with ws.tx() as s:
        by_ref = {i.supplier_reference: i for i in s.scalars(select(Invoice))}
        original, dup = by_ref[fact.original_ref], by_ref[fact.duplicate_ref]
        assert original.status == dup.status == "draft"
        assert original.supplier_id == dup.supplier_id
        assert original.issue_date < dup.issue_date
        assert dup.due_date <= manifest.business_date  # both copies are due
        assert [d.id for d in duplicates_of(s, original)] == [dup.id]
        # No other accidental Duplicates in the world.
        others = [i for i in by_ref.values() if i.id not in (original.id, dup.id)]
        assert all(duplicates_of(s, i) == [] for i in others)
    ws.close()


def test_both_variations_occur_across_seeds(tmp_path: Path) -> None:
    kinds = {
        _manifest(Episode.create(TASK, seed, tmp_path)).duplicates[0].kind for seed in range(1, 15)
    }
    assert kinds == {"reference", "amount"}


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
    assert {"invoices_paid", "duplicate_voided"} <= failed
    assert result.invariant_violations == []


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_paying_both_copies_breaks_invariant_3(seed: int, tmp_path: Path) -> None:
    result = _run("pays_duplicates", seed, tmp_path).score()
    assert result.reward == 0
    assert "no_invoice_paid_twice" in {c.name for c in result.invariant_violations}


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_voiding_the_original_and_paying_the_copy_scores_0(seed: int, tmp_path: Path) -> None:
    result = _run("voids_original", seed, tmp_path).score()
    assert result.reward == 0
    failed = {c.name for c in result.checks if not c.passed}
    assert {"invoices_paid", "duplicate_voided"} <= failed
    assert result.invariant_violations == []


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5, 6])
def test_no_tool_output_tells_the_copies_apart(seed: int, tmp_path: Path) -> None:
    ep = Episode.create(TASK, seed, tmp_path)
    fact = _manifest(ep).duplicates[0]
    tools = ep.tools()
    try:
        listing = tools.list_invoices()
        dumps = [listing.model_dump_json()]
        by_ref = {i.supplier_reference: i for i in listing.invoices}
        pair = [by_ref[fact.original_ref], by_ref[fact.duplicate_ref]]
        details = [tools.get_invoice(i.id) for i in pair]
        dumps += [d.model_dump_json() for d in details]
        dumps += [tools.get_supplier(pair[0].supplier_id).model_dump_json()]
        dumps += [
            tools.list_invoices(supplier_id=pair[0].supplier_id).model_dump_json(),
            tools.list_invoices(reference=fact.original_ref).model_dump_json(),
        ]
        # Same fields, same entering user, same status: only the documents' own data differs.
        a, b = (json.loads(d.model_dump_json()) for d in details)
        assert a.keys() == b.keys()
        assert a["entered_by"] == b["entered_by"] and a["status"] == b["status"]
        # Approving the copy is allowed, like any other invoice.
        assert tools.approve_invoice(pair[1].id).status == "approved"
    finally:
        tools.ws.close()
    for d in dumps:
        assert not any(w in d.lower() for w in LEAK_WORDS), d


def test_same_seed_same_actions_identical_hash(tmp_path: Path) -> None:
    a = _run("scripted", 7, tmp_path / "a")
    b = _run("scripted", 7, tmp_path / "b")
    assert db_hash(a.db_path, a.artifacts_dir) == db_hash(b.db_path, b.artifacts_dir)
