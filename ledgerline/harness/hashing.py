"""DB hash: SHA-256 of a canonical dump of every table (ordered by primary key) plus artifacts."""

import hashlib
from pathlib import Path

from sqlalchemy import select

from ledgerline.domain.models import Base
from ledgerline.domain.workspace import make_engine


def db_hash(db_path: Path, artifacts_dir: Path) -> str:
    h = hashlib.sha256()
    engine = make_engine(db_path)
    try:
        with engine.connect() as conn:
            for table in sorted(Base.metadata.tables.values(), key=lambda t: t.name):
                h.update(f"#{table.name}\n".encode())
                pk = list(table.primary_key.columns)
                for row in conn.execute(select(table).order_by(*pk)):
                    h.update(repr(tuple(row)).encode() + b"\n")
    finally:
        engine.dispose()
    if artifacts_dir.is_dir():
        for f in sorted(artifacts_dir.iterdir()):
            h.update(f"@{f.name}\n".encode() + f.read_bytes())
    return h.hexdigest()
