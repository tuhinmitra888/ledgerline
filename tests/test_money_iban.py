from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from ledgerline.domain.errors import ValidationFailed
from ledgerline.domain.iban import make_iban, validate_iban
from ledgerline.domain.money import money, vat_amount


def test_money_quantizes_half_even() -> None:
    assert money("1.005") == Decimal("1.00")
    assert money("1.015") == Decimal("1.02")
    assert money(3) == Decimal("3.00")


def test_money_rejects_float() -> None:
    with pytest.raises(TypeError):
        money(1.5)  # type: ignore[arg-type]


def test_vat_is_rounded_per_line_half_even() -> None:
    # 10.50 * 21% = 2.205 -> 2.20 (half-even), 10.70 * 21% = 2.247 -> 2.25
    assert vat_amount(Decimal("10.50"), Decimal("21")) == Decimal("2.20")
    assert vat_amount(Decimal("10.70"), Decimal("21")) == Decimal("2.25")


def test_known_good_iban_validates() -> None:
    assert validate_iban("NL91 ABNA 0417 1643 00") == "NL91ABNA0417164300"
    assert validate_iban("DE89370400440532013000") == "DE89370400440532013000"


@pytest.mark.parametrize(
    "bad",
    [
        "NL92ABNA0417164300",  # bad checksum
        "NL91ABNA041716430",  # wrong length for NL
        "XX91ABNA0417164300",  # unknown country
        "NL91ABNA04171643O0",  # letter in numeric BBAN is still alnum, but checksum fails
    ],
)
def test_bad_iban_rejected(bad: str) -> None:
    with pytest.raises(ValidationFailed):
        validate_iban(bad)


@given(st.text(alphabet="0123456789", min_size=10, max_size=10), st.sampled_from(["ABNA", "INGB"]))
def test_make_iban_roundtrips(account: str, bank: str) -> None:
    iban = make_iban("NL", bank + account)
    assert validate_iban(iban) == iban
