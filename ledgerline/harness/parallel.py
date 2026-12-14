"""Parallel runner: N Episodes concurrently, each in its own process and SQLite file."""

from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from ledgerline.verify.result import Result

from .agents import AGENTS
from .episode import Episode
from .hashing import db_hash


@dataclass(frozen=True)
class Outcome:
    seed: int
    db_path: Path
    db_hash: str
    result: Result


def run_one(task: str, seed: int, agent: str, runs_dir: Path) -> Outcome:
    episode = Episode.create(task, seed, runs_dir)
    AGENTS[agent](episode)
    return Outcome(
        seed, episode.db_path, db_hash(episode.db_path, episode.artifacts_dir), episode.score()
    )


def run_many(
    task: str, seeds: list[int], agent: str, runs_dir: Path, workers: int | None = None
) -> list[Outcome]:
    """Run one Episode per seed; results come back in seed order."""
    if len(set(seeds)) != len(seeds):
        raise ValueError("seeds must be unique (each Episode gets its own directory)")
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(run_one, task, s, agent, runs_dir) for s in seeds]
        return [f.result() for f in futures]
