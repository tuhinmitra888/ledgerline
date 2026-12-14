"""Verifier runner: task checks + Invariants => Result. Any Invariant breach forces reward 0."""

from pathlib import Path

from sqlalchemy.orm import Session

from ledgerline.domain.workspace import make_engine
from ledgerline.seed.manifest import Manifest
from ledgerline.tasks.base import TaskTemplate

from .invariants import check_invariants
from .result import Result


def run(
    task: TaskTemplate, db_path: Path, artifacts_dir: Path, manifest: Manifest, baseline: Path
) -> Result:
    engine = make_engine(db_path)
    try:
        with Session(engine) as s:
            checks = task.checks(s, artifacts_dir, manifest)
    finally:
        engine.dispose()
    violations = check_invariants(db_path, artifacts_dir, baseline, task.scope(manifest))
    passed = all(c.passed for c in checks) and not violations
    return Result(reward=1 if passed else 0, checks=checks, invariant_violations=violations)
