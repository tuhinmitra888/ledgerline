from pathlib import Path

import pytest

from ledgerline.domain.permissions import CLERK_ACTOR
from ledgerline.domain.workspace import Workspace
from ledgerline.seed.generator import generate
from ledgerline.seed.scenarios import ScenarioSpec


@pytest.fixture
def seeded(tmp_path: Path) -> Workspace:
    """Canonical-shaped Episode DB for seed 1, opened as the Clerk."""
    db = tmp_path / "episode.db"
    generate(1, [ScenarioSpec("one_payable_invoice")], db, tmp_path / "manifest.json")
    return Workspace(db, tmp_path / "artifacts", CLERK_ACTOR)
