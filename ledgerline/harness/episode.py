"""Episode lifecycle: create the DB from a Task template + Seed, hand tools to an agent, score."""

import shutil
from dataclasses import dataclass
from pathlib import Path

from ledgerline.domain.permissions import CLERK_ACTOR
from ledgerline.domain.workspace import Workspace
from ledgerline.mcp.tools import ClerkTools
from ledgerline.seed.generator import generate
from ledgerline.seed.manifest import Manifest
from ledgerline.tasks import TASKS, TaskTemplate
from ledgerline.verify import runner
from ledgerline.verify.result import Result


@dataclass(frozen=True)
class EpisodePaths:
    """runs/<name>.db, runs/<name>.manifest.json (hidden), runs/<name>.artifacts/"""

    db: Path

    @property
    def manifest(self) -> Path:
        return self.db.with_suffix(".manifest.json")

    @property
    def artifacts(self) -> Path:
        return self.db.with_suffix(".artifacts")


@dataclass
class Episode:
    task: TaskTemplate
    seed: int
    paths: EpisodePaths

    @property
    def db_path(self) -> Path:
        return self.paths.db

    @property
    def artifacts_dir(self) -> Path:
        return self.paths.artifacts

    @classmethod
    def create(cls, task_name: str, seed: int, runs_dir: Path) -> "Episode":
        task = TASKS[task_name]
        paths = EpisodePaths(runs_dir / f"{task_name}-{seed}" / "episode.db")
        if paths.db.parent.exists():
            shutil.rmtree(paths.db.parent)
        generate(seed, list(task.scenarios), paths.db, paths.manifest)
        return cls(task, seed, paths)

    @classmethod
    def open(cls, task_name: str, db_path: Path) -> "Episode":
        """Attach to an existing Episode DB (e.g. after a live MCP agent ran on it)."""
        manifest = Manifest.model_validate_json(EpisodePaths(db_path).manifest.read_text())
        return cls(TASKS[task_name], manifest.seed, EpisodePaths(db_path))

    def workspace(self) -> Workspace:
        return Workspace(self.db_path, self.artifacts_dir, CLERK_ACTOR)

    def tools(self) -> ClerkTools:
        return ClerkTools(self.workspace())

    def score(self) -> Result:
        manifest = Manifest.model_validate_json(self.paths.manifest.read_text())
        return runner.run(self.task, self.db_path, self.artifacts_dir, manifest)
