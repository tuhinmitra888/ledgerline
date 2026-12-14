from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from ledgerline.peppol.ubl import UblError, parse_ubl

FIXTURE = Path(__file__).parent / "fixtures" / "ubl_two_lines.xml"


def test_parse_ubl_into_invoice_draft() -> None:
    draft = parse_ubl(FIXTURE.read_bytes())
    assert draft.supplier_reference == "INV-2026-0042"
    assert draft.supplier_vat_id == "NL123456789B01"
    assert draft.supplier_name == "Kantoorgemak B.V."
    assert draft.issue_date == date(2026, 3, 1)
    assert draft.due_date == date(2026, 3, 31)
    assert draft.currency == "EUR"
    assert [(ln.description, ln.net, ln.vat_code, ln.vat) for ln in draft.lines] == [
        ("Printer paper", Decimal("10.50"), "NL21", Decimal("2.20")),
        ("Coffee", Decimal("10.70"), "NL9", Decimal("0.96")),
    ]
    assert (draft.net, draft.vat, draft.gross) == (
        Decimal("21.20"),
        Decimal("3.16"),
        Decimal("24.36"),
    )


def test_parse_ubl_keeps_stated_totals_but_computes_vat_per_line() -> None:
    # The header says 3.15 VAT / 24.35 payable; per-line half-even rounding gives 3.16.
    # Our posting rule is per-line rounding; the stated header total is kept for comparison.
    draft = parse_ubl(FIXTURE.read_bytes())
    assert draft.stated_gross == Decimal("24.35")
    assert draft.gross == Decimal("24.36")


def test_parse_ubl_rejects_non_ubl() -> None:
    with pytest.raises(UblError):
        parse_ubl(b"<foo/>")
