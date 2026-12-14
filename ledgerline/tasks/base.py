"""Task template: prompt + Scenarios + scope + Verifier checks + scripted reference solution."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from ledgerline.mcp.tools import ClerkTools
from ledgerline.seed.manifest import Manifest
from ledgerline.seed.scenarios import ScenarioSpec
from ledgerline.verify.result import Check
from ledgerline.verify.scope import Scope

TaskChecks = Callable[[Session, Path, Manifest], list[Check]]


@dataclass(frozen=True)
class TaskTemplate:
    name: str
    prompt: str
    scenarios: tuple[ScenarioSpec, ...]
    checks: TaskChecks
    scope: Callable[[Manifest], Scope]
    reference_solution: Callable[[ClerkTools], None]
