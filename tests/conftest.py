from pathlib import Path

import pytest

from ledgerline.domain.permissions import CLERK_ACTOR
from ledgerline.domain.workspace import Workspace
from ledgerline.seed.generator import generate
from ledgerline.seed.paths import EpisodePaths
from ledgerline.seed.scenarios import ScenarioSpec


@pytest.fixture
def seeded(tmp_path: Path) -> Workspace:
    """Minimal world for seed 1 (one supplier, one payable invoice), opened as the Clerk."""
    paths = EpisodePaths(tmp_path / "episode.db")
    generate(1, [ScenarioSpec("one_payable_invoice")], paths)
    return Workspace(paths.db, paths.artifacts, CLERK_ACTOR)
