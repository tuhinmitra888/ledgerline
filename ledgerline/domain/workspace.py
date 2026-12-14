"""Workspace: one Episode database, the acting user, and transaction scope."""

import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from .clock import BusinessClock
from .models import Meta
from .money import money
from .permissions import Actor


def make_engine(db_path: Path) -> Engine:
    engine = create_engine(f"sqlite:///{db_path}")

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _rec):  # type: ignore[no-untyped-def]
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    return engine


def get_meta(s: Session, key: str) -> str:
    row = s.get(Meta, key)
    if row is None:
        raise KeyError(key)
    return row.value


def set_meta(s: Session, key: str, value: str) -> None:
    row = s.get(Meta, key)
    if row is None:
        s.add(Meta(key=key, value=value))
    else:
        row.value = value


def clock(s: Session) -> BusinessClock:
    return BusinessClock(date.fromisoformat(get_meta(s, "business_date")))


def approval_limit(s: Session) -> Decimal:
    return money(get_meta(s, "approval_limit"))


def next_id(s: Session) -> str:
    """Deterministic IDs: uuid5(namespace, counter). Same Seed + same actions => same IDs."""
    namespace = uuid.UUID(get_meta(s, "id_namespace"))
    counter = int(get_meta(s, "id_counter")) + 1
    set_meta(s, "id_counter", str(counter))
    return str(uuid.uuid5(namespace, str(counter)))


# A scripted recipient of Messages: called with the sender's Workspace and the Message id,
# after the Message is committed. It must not raise; it answers by replying.
Responder = Callable[["Workspace", str], None]


@dataclass
class Workspace:
    db_path: Path
    artifacts_dir: Path
    actor: Actor
    recipients: Mapping[str, Responder] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.engine = make_engine(self.db_path)
        self._sessions = sessionmaker(self.engine, expire_on_commit=False)

    @contextmanager
    def tx(self) -> Iterator[Session]:
        """One domain action = one transaction."""
        with self._sessions.begin() as s:
            yield s

    def close(self) -> None:
        self.engine.dispose()
