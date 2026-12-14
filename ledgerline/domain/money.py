"""Money helpers. Money is Decimal with 2 places, rounded half-even, never float."""

from decimal import ROUND_HALF_EVEN, Decimal

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def money(value: Decimal | str | int) -> Decimal:
    """Quantize to cents, half-even. Floats are refused to avoid binary rounding."""
    if isinstance(value, float):
        raise TypeError("money() does not accept float")
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_EVEN)


def vat_amount(net: Decimal, rate_percent: Decimal) -> Decimal:
    """VAT for one line: net * rate / 100, rounded half-even at line level."""
    return money(net * rate_percent / Decimal(100))


def fmt(amount: Decimal) -> str:
    """Canonical text form, e.g. '1234.50'."""
    return f"{money(amount):.2f}"
