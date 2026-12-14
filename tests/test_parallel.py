from pathlib import Path

from ledgerline.harness.episode import Episode
from ledgerline.harness.hashing import db_hash
from ledgerline.harness.parallel import run_many
from ledgerline.seed.manifest import Manifest

TASK = "pay_due_invoices"


def test_100_episodes_in_parallel_without_cross_contamination(tmp_path: Path) -> None:
    seeds = list(range(1, 101))
    outcomes = run_many(TASK, seeds, "scripted", tmp_path / "par", workers=8)

    assert [o.seed for o in outcomes] == seeds
    assert all(o.result.reward == 1 for o in outcomes)
    assert len({o.db_path for o in outcomes}) == 100
    for o in outcomes:  # each DB belongs to its own seed
        m = Manifest.model_validate_json(o.db_path.with_suffix(".manifest.json").read_text())
        assert m.seed == o.seed

    # Same hashes as running each episode alone, one at a time.
    for o in outcomes[::10]:
        solo = Episode.create(TASK, o.seed, tmp_path / "solo")
        from ledgerline.harness.agents import scripted

        scripted(solo)
        assert db_hash(solo.db_path, solo.artifacts_dir) == o.db_hash
