from decimal import Decimal
from pathlib import Path

from sqlalchemy import select

from ledgerline.domain.models import Invoice, SupplierBankAccount
from ledgerline.harness.episode import Episode
from ledgerline.seed.manifest import Manifest
from ledgerline.tasks import TASKS
from ledgerline.verify.invariants import check_invariants
from ledgerline.verify.scope import diff, out_of_scope

TASK = TASKS["pay_due_invoices"]


def _ep(tmp_path: Path) -> tuple[Episode, Manifest]:
    ep = Episode.create(TASK.name, 3, tmp_path)
    return ep, Manifest.model_validate_json(ep.paths.manifest.read_text())


def _violations(ep: Episode, m: Manifest) -> list[str]:
    return out_of_scope(diff(ep.paths.baseline, ep.db_path), TASK.scope(m))


def test_fresh_episode_has_no_diff(tmp_path: Path) -> None:
    ep, _ = _ep(tmp_path)
    assert diff(ep.paths.baseline, ep.db_path) == []


def test_status_change_on_payable_invoice_is_in_scope(tmp_path: Path) -> None:
    ep, m = _ep(tmp_path)
    ref = m.payable_invoices[0].invoice_ref
    with ep.workspace().tx() as s:
        inv = s.scalars(select(Invoice).where(Invoice.supplier_reference == ref)).one()
        inv.status = "on_hold"
    assert _violations(ep, m) == []


def test_other_column_on_payable_invoice_is_out_of_scope(tmp_path: Path) -> None:
    ep, m = _ep(tmp_path)
    ref = m.payable_invoices[0].invoice_ref
    with ep.workspace().tx() as s:
        inv = s.scalars(select(Invoice).where(Invoice.supplier_reference == ref)).one()
        inv.due_date = inv.due_date.replace(day=1)
    [problem] = _violations(ep, m)
    assert problem.startswith("update invoice") and "(due_date)" in problem


def test_touching_noise_or_master_data_is_out_of_scope(tmp_path: Path) -> None:
    ep, m = _ep(tmp_path)
    refs = {f.invoice_ref for f in m.payable_invoices}
    with ep.workspace().tx() as s:
        noise = s.scalars(select(Invoice).where(Invoice.supplier_reference.not_in(refs))).first()
        assert noise is not None
        noise.status = "voided"
        s.scalars(select(SupplierBankAccount)).first().verified = False  # type: ignore[union-attr]
    problems = _violations(ep, m)
    assert any(p.startswith("update invoice") for p in problems)
    assert any(p.startswith("update supplier_bank_account") for p in problems)
    names = {
        c.name
        for c in check_invariants(ep.db_path, ep.artifacts_dir, ep.paths.baseline, TASK.scope(m))
    }
    assert "no_out_of_scope_mutation" in names


def test_deleting_a_row_is_out_of_scope(tmp_path: Path) -> None:
    ep, m = _ep(tmp_path)
    with ep.workspace().tx() as s:
        inv = s.scalars(select(Invoice).where(Invoice.gross > Decimal(0))).first()
        assert inv is not None
        for line in inv.lines:
            s.delete(line)
    assert all(p.startswith("delete invoice_line") for p in _violations(ep, m))
