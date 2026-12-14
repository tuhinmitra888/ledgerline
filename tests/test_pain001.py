from datetime import date, datetime
from decimal import Decimal

import pytest

from ledgerline.iso20022.pain001 import (
    Initiation,
    Pain001Invalid,
    Party,
    Transfer,
    read_transfers,
    validate_pain001,
    write_pain001,
)

DEBTOR = Party("Noordhaven Trading B.V.", "NL91ABNA0417164300", "ABNANL2A")


def _ini(creditor_iban: str, remittance: str = "INV-1") -> Initiation:
    return Initiation(
        message_id="M1",
        payment_info_id="P1",
        created_at=datetime(2026, 3, 3, 9),
        execution_date=date(2026, 3, 3),
        debtor=DEBTOR,
        transfers=[
            Transfer(
                "E2E1",
                Decimal("10.00"),
                Party("Supplier B.V.", creditor_iban, "INGBNL2A"),
                remittance,
            )
        ],
    )


def test_writer_refuses_document_that_fails_xsd() -> None:
    with pytest.raises(Pain001Invalid):
        write_pain001(_ini("not-an-iban"))


def test_remittance_truncated_to_140_chars() -> None:
    xml = write_pain001(_ini("DE89370400440532013000", remittance="x" * 200))
    validate_pain001(xml)
    assert b"x" * 140 + b"</Ustrd>" in xml
    [t] = read_transfers(xml)
    assert (t.amount, t.creditor_iban) == (Decimal("10.00"), "DE89370400440532013000")


def test_validate_rejects_garbage() -> None:
    with pytest.raises(Pain001Invalid):
        validate_pain001(b"<Document/>")
