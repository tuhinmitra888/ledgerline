"""Where an Episode's files live. Agents get only `db` (and `artifacts` via the server)."""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class EpisodePaths:
    """<name>.db, <name>.manifest.json and <name>.baseline.db (hidden), <name>.artifacts/"""

    db: Path

    @property
    def manifest(self) -> Path:
        return self.db.with_suffix(".manifest.json")

    @property
    def baseline(self) -> Path:
        """Byte copy of the DB as generated; Invariant 6 diffs the end state against it."""
        return self.db.with_suffix(".baseline.db")

    @property
    def artifacts(self) -> Path:
        return self.db.with_suffix(".artifacts")
