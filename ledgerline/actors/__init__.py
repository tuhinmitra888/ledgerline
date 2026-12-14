"""Scripted actors and the Workspace wiring that makes them reachable by Message."""

from collections.abc import Mapping
from pathlib import Path

from ledgerline.domain.permissions import CLERK_ACTOR
from ledgerline.domain.workspace import Responder, Workspace

from . import controller, supplier

# "supplier" answers every address "supplier:<supplier_id>".
RECIPIENTS: Mapping[str, Responder] = {
    controller.ADDRESS: controller.respond,
    supplier.PREFIX: supplier.respond,
}


def clerk_workspace(db_path: Path, artifacts_dir: Path) -> Workspace:
    """The Clerk's Workspace with every scripted colleague reachable by Message."""
    return Workspace(db_path, artifacts_dir, CLERK_ACTOR, RECIPIENTS)


__all__ = ["RECIPIENTS", "clerk_workspace"]
