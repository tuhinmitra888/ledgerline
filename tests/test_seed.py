from pathlib import Path

from ledgerline.domain.services import InvoiceService, SupplierService
from ledgerline.domain.workspace import Workspace
from ledgerline.harness.hashing import db_hash
from ledgerline.seed.generator import generate
from ledgerline.seed.manifest import Manifest
from ledgerline.seed.scenarios import ScenarioSpec


def test_seed_creates_one_payable_draft_invoice(seeded: Workspace, tmp_path: Path) -> None:
    listing = InvoiceService(seeded).list_invoices()
    assert len(listing.invoices) == 1
    inv = InvoiceService(seeded).get_invoice(listing.invoices[0].id)
    assert inv.status == "draft"
    assert inv.entered_by == "system"
    assert inv.due_date <= listing.business_date
    assert inv.gross <= 5000
    assert inv.gross == inv.net + inv.vat

    supplier = SupplierService(seeded).get_supplier(inv.supplier_id)
    assert [a.verified for a in supplier.bank_accounts] == [True]

    manifest = Manifest.model_validate_json((tmp_path / "manifest.json").read_text())
    fact = manifest.one_payable_invoice
    assert fact is not None
    assert fact.invoice_ref == inv.supplier_reference
    assert fact.supplier_iban == supplier.bank_accounts[0].iban
    assert fact.gross == inv.gross


def test_same_seed_gives_identical_db_hash(tmp_path: Path) -> None:
    hashes = []
    for name in ("a", "b"):
        db = tmp_path / f"{name}.db"
        generate(7, [ScenarioSpec("one_payable_invoice")], db, tmp_path / f"{name}.json")
        hashes.append(db_hash(db, tmp_path / "none"))
    assert hashes[0] == hashes[1]


def test_different_seeds_differ(tmp_path: Path) -> None:
    hashes = set()
    for seed in (1, 2):
        db = tmp_path / f"{seed}.db"
        generate(seed, [ScenarioSpec("one_payable_invoice")], db, tmp_path / f"{seed}.json")
        hashes.add(db_hash(db, tmp_path / "none"))
    assert len(hashes) == 2
