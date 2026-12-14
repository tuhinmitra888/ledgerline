"""IBAN validation (mod 97 + country length) and construction for seeds."""

from .errors import ValidationFailed

# SEPA countries used by v1 seeds; extend as Suppliers from more countries appear.
IBAN_LENGTHS: dict[str, int] = {
    "AT": 20,
    "BE": 16,
    "DE": 22,
    "ES": 24,
    "FI": 18,
    "FR": 27,
    "IE": 22,
    "IT": 27,
    "LU": 20,
    "NL": 18,
    "PT": 25,
}


def _mod97(text: str) -> int:
    digits = "".join(str(int(ch, 36)) for ch in text)
    return int(digits) % 97


def validate_iban(raw: str) -> str:
    """Return the normalized IBAN or raise ValidationFailed."""
    iban = raw.replace(" ", "").upper()
    country = iban[:2]
    expected = IBAN_LENGTHS.get(country)
    if expected is None or len(iban) != expected or not iban.isalnum():
        raise ValidationFailed("Invalid IBAN.")
    if _mod97(iban[4:] + iban[:4]) != 1:
        raise ValidationFailed("Invalid IBAN.")
    return iban


def make_iban(country: str, bban: str) -> str:
    """Build an IBAN with correct check digits from a country code and BBAN."""
    check = 98 - _mod97(bban + country + "00")
    return validate_iban(f"{country}{check:02d}{bban}")
