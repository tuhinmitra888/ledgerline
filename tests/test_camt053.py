from datetime import date, datetime
from decimal import Decimal

import pytest

from ledgerline.iso20022.camt053 import (
    Camt053Invalid,
    Entry,
    Statement,
    TxDetail,
    parse_camt053,
    validate_camt053,
    write_camt053,
)
from ledgerline.iso20022.pain001 import Party

ACCOUNT = Party("Noordhaven Trading B.V.", "NL91ABNA0417164300", "ABNANL2A")


def _statement() -> Statement:
    return Statement(
        message_id="CAMT20260303001",
        statement_id="STMT-2026-03-03-1",
        sequence=1,
        created_at=datetime(2026, 3, 3, 9, 0),
        statement_date=date(2026, 3, 3),
        account=ACCOUNT,
        opening=Decimal("250000.00"),
        closing=Decimal("248321.40"),
        entries=[
            Entry(
                amount=Decimal("1678.60"),
                credit=False,
                kind="payment",
                booking_date=date(2026, 3, 3),
                value_date=date(2026, 3, 3),
                account_servicer_ref="BANKREF0001",
                payment_info_id="abc123",
                details=[
                    TxDetail(
                        "e2e1",
                        Decimal("1210.00"),
                        "Kantoorgemak B.V.",
                        "NL02RABO0123456789",
                        "INV-2026-01234",
                    ),
                    TxDetail(
                        "e2e2",
                        Decimal("468.60"),
                        "Delta Schoonmaak B.V.",
                        "NL20INGB0001234567",
                        "INV-2026-04321",
                    ),
                ],
            )
        ],
    )


def test_written_statement_validates_against_the_xsd() -> None:
    xml = write_camt053(_statement())
    validate_camt053(xml)
    assert b"camt.053.001.08" in xml


def test_parser_round_trips_the_statement() -> None:
    st = _statement()
    assert parse_camt053(write_camt053(st)) == st


def test_negative_closing_balance_is_written_as_debit() -> None:
    st = _statement()
    neg = Statement(**{**st.__dict__, "opening": Decimal("100.00"), "closing": Decimal("-1578.60")})
    xml = write_camt053(neg)
    assert parse_camt053(xml).closing == Decimal("-1578.60")


def test_statement_without_entries_validates() -> None:
    st = Statement(**{**_statement().__dict__, "entries": [], "closing": Decimal("250000.00")})
    assert parse_camt053(write_camt053(st)) == st


def test_invalid_document_is_rejected() -> None:
    with pytest.raises(Camt053Invalid):
        validate_camt053(b"<Document xmlns='urn:iso:std:iso:20022:tech:xsd:camt.053.001.08'/>")
    with pytest.raises(Camt053Invalid):
        validate_camt053(b"not xml")
