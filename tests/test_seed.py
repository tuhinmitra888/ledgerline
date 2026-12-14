import time
from pathlib import Path

import pytest
from sqlalchemy import select

from ledgerline.domain.models import Invoice, Supplier
from ledgerline.domain.services import InvoiceService, SupplierService
from ledgerline.domain.workspace import Workspace
from ledgerline.harness.hashing import db_hash
from ledgerline.seed.generator import CANONICAL_SEED, generate
from ledgerline.seed.manifest import Manifest
from ledgerline.seed.paths import EpisodePaths
from ledgerline.seed.scenarios import ScenarioSpec
from ledgerline.verify.invariants import check_invariants

DUE = [ScenarioSpec("due_invoices")]


def _gen(tmp_path: Path, seed: int, scenarios: list[ScenarioSpec], name: str = "e") -> Workspace:
    from ledgerline.domain.permissions import CLERK_ACTOR

    paths = EpisodePaths(tmp_path / name / "episode.db")
    generate(seed, scenarios, paths)
    return Workspace(paths.db, paths.artifacts, CLERK_ACTOR)


def _manifest(ws: Workspace) -> Manifest:
    return Manifest.model_validate_json(EpisodePaths(ws.db_path).manifest.read_text())


def test_one_payable_invoice_world(seeded: Workspace) -> None:
    listing = InvoiceService(seeded).list_invoices()
    assert len(listing.invoices) == 1
    inv = InvoiceService(seeded).get_invoice(listing.invoices[0].id)
    assert inv.status == "draft"
    assert inv.entered_by == "system"
    assert inv.due_date <= listing.business_date
    assert inv.gross <= listing.approval_limit
    assert inv.gross == inv.net + inv.vat

    supplier = SupplierService(seeded).get_supplier(inv.supplier_id)
    assert [a.verified for a in supplier.bank_accounts] == [True]

    [fact] = _manifest(seeded).payable_invoices
    assert fact.invoice_ref == inv.supplier_reference
    assert fact.supplier_iban == supplier.bank_accounts[0].iban
    assert fact.gross == inv.gross


@pytest.mark.parametrize("seed", [1, 2, 3, 17, 99, 1234])
def test_due_invoices_world_has_payables_noise_and_history(tmp_path: Path, seed: int) -> None:
    ws = _gen(tmp_path, seed, DUE)
    listing = InvoiceService(ws).list_invoices()
    today, limit = listing.business_date, listing.approval_limit
    invoices = listing.invoices

    with ws.tx() as s:
        n_suppliers = len(s.scalars(select(Supplier)).all())
    assert 5 <= n_suppliers <= 30

    payable = {
        i.supplier_reference
        for i in invoices
        if i.status == "draft" and i.due_date <= today and i.gross <= limit
    }
    not_due = [i for i in invoices if i.status == "draft" and i.due_date > today]
    paid = [i for i in invoices if i.status == "paid"]
    assert payable and not_due and paid
    assert len({i.supplier_reference for i in invoices}) == len(invoices)

    manifest = _manifest(ws)
    assert {f.invoice_ref for f in manifest.payable_invoices} == payable
    for f in manifest.payable_invoices:
        inv = next(i for i in invoices if i.supplier_reference == f.invoice_ref)
        accounts = SupplierService(ws).get_supplier(inv.supplier_id).bank_accounts
        assert [a.iban for a in accounts if a.verified] == [f.supplier_iban]
        assert f.gross == inv.gross

    # History (already-paid invoices) was produced by real domain actions: ledger consistent.
    assert check_invariants(ws.db_path, ws.artifacts_dir) == []


def test_seeds_vary_names_amounts_dates_and_ibans(tmp_path: Path) -> None:
    worlds = []
    for seed in (11, 12):
        ws = _gen(tmp_path, seed, DUE, name=str(seed))
        with ws.tx() as s:
            worlds.append(
                (
                    {x.name for x in s.scalars(select(Supplier))},
                    {x.gross for x in s.scalars(select(Invoice))},
                    {x.due_date for x in s.scalars(select(Invoice))},
                    {a.iban for x in s.scalars(select(Supplier)) for a in x.bank_accounts},
                )
            )
    for a, b in zip(worlds[0], worlds[1], strict=True):
        assert a != b


def test_canonical_seed_stays_the_minimal_world(tmp_path: Path) -> None:
    due = _gen(tmp_path, CANONICAL_SEED, DUE, name="due")
    one = _gen(tmp_path, CANONICAL_SEED, [ScenarioSpec("one_payable_invoice")], name="one")
    assert len(InvoiceService(due).list_invoices().invoices) == 1
    assert db_hash(due.db_path, due.artifacts_dir) == db_hash(one.db_path, one.artifacts_dir)


def test_same_seed_gives_identical_db_hash(tmp_path: Path) -> None:
    a = _gen(tmp_path, 7, DUE, name="a")
    b = _gen(tmp_path, 7, DUE, name="b")
    assert db_hash(a.db_path, a.artifacts_dir) == db_hash(b.db_path, b.artifacts_dir)


def test_generator_writes_a_baseline_copy(tmp_path: Path) -> None:
    ws = _gen(tmp_path, 3, DUE)
    paths = EpisodePaths(ws.db_path)
    assert paths.baseline.is_file()
    assert db_hash(paths.baseline, ws.artifacts_dir) == db_hash(ws.db_path, ws.artifacts_dir)


def test_largest_world_generates_under_two_seconds(tmp_path: Path) -> None:
    start = time.perf_counter()
    for seed in range(5):
        _gen(tmp_path, seed, DUE, name=str(seed))
    assert (time.perf_counter() - start) / 5 < 2.0
