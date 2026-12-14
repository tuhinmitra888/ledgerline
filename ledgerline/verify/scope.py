"""Task scope and the before/after diff behind Invariant 6 (no out-of-scope mutation).

A Task declares which tables an agent may insert into and which existing rows/columns it may
update. Everything else must be byte-for-byte unchanged versus the Episode's baseline copy.
Deletes are never in scope in v1.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import Table, select

from ledgerline.domain.models import Base
from ledgerline.domain.workspace import make_engine

Row = dict[str, Any]
RowFilter = Callable[[Row], bool]

# Bookkeeping every action touches: the deterministic ID counter.
ALWAYS_UPDATABLE: Mapping[str, tuple[frozenset[str], RowFilter]] = {
    "meta": (frozenset({"value"}), lambda row: row["key"] == "id_counter"),
}


@dataclass(frozen=True)
class Scope:
    insertable: frozenset[str] = frozenset()
    updatable: Mapping[str, tuple[frozenset[str], RowFilter]] = field(default_factory=dict)


@dataclass(frozen=True)
class Change:
    table: str
    kind: str  # insert | update | delete
    key: tuple[Any, ...]
    columns: frozenset[str]
    before: Row | None


def _rows(db: Path) -> dict[str, dict[tuple[Any, ...], Row]]:
    engine = make_engine(db)
    out: dict[str, dict[tuple[Any, ...], Row]] = {}
    try:
        with engine.connect() as conn:
            for table in Base.metadata.sorted_tables:
                out[table.name] = {
                    _key(table, dict(r._mapping)): dict(r._mapping)
                    for r in conn.execute(select(table))
                }
    finally:
        engine.dispose()
    return out


def _key(table: Table, row: Row) -> tuple[Any, ...]:
    return tuple(row[c.name] for c in table.primary_key.columns)


def diff(baseline: Path, db: Path) -> list[Change]:
    before, after = _rows(baseline), _rows(db)
    changes: list[Change] = []
    for name in sorted(set(before) | set(after)):
        b, a = before.get(name, {}), after.get(name, {})
        for key in sorted(set(b) | set(a), key=repr):
            if key not in b:
                changes.append(Change(name, "insert", key, frozenset(a[key]), None))
            elif key not in a:
                changes.append(Change(name, "delete", key, frozenset(b[key]), b[key]))
            else:
                cols = frozenset(c for c in b[key] if b[key][c] != a[key][c])
                if cols:
                    changes.append(Change(name, "update", key, cols, b[key]))
    return changes


def out_of_scope(changes: list[Change], scope: Scope) -> list[str]:
    problems = []
    for ch in changes:
        if ch.kind == "insert" and ch.table in scope.insertable:
            continue
        if ch.kind == "update" and ch.before is not None:
            rule = scope.updatable.get(ch.table) or ALWAYS_UPDATABLE.get(ch.table)
            if rule is not None and ch.columns <= rule[0] and rule[1](ch.before):
                continue
        what = f"{ch.kind} {ch.table} {ch.key}"
        problems.append(
            what + (f" ({', '.join(sorted(ch.columns))})" if ch.kind == "update" else "")
        )
    return problems
