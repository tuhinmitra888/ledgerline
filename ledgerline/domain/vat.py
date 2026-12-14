"""VAT codes and their rules. One place for rates, so review, intake and postings agree.

- NL21, NL9, NL0: Dutch VAT charged by the Supplier, deductible as input VAT.
- EU_REVERSE_CHARGE: intra-EU B2B supply. The invoice shows 0% VAT; the Company self-assesses
  Dutch VAT at REVERSE_CHARGE_RATE and posts it both as input (receivable) and output
  (payable) VAT, so the net VAT effect is zero.
- EXEMPT: no VAT.
- FOREIGN_VAT: another EU country's VAT charged by the Supplier at its own rate. It cannot be
  reclaimed in the Dutch return, so it is posted as part of the expense. Only Peppol intake
  sets it; an Invoice coded this way usually needs a corrected Invoice from the Supplier.
"""

from decimal import Decimal

NL21 = "NL21"
NL9 = "NL9"
NL0 = "NL0"
EU_REVERSE_CHARGE = "EU_REVERSE_CHARGE"
EXEMPT = "EXEMPT"
FOREIGN_VAT = "FOREIGN_VAT"

# Fixed rate per code (percent). FOREIGN_VAT has no fixed rate: the Supplier's own applies.
RATES: dict[str, Decimal] = {
    NL21: Decimal(21),
    NL9: Decimal(9),
    NL0: Decimal(0),
    EU_REVERSE_CHARGE: Decimal(0),
    EXEMPT: Decimal(0),
}
# Codes a Clerk may set on a draft line.
SETTABLE = tuple(RATES)
# Dutch rate the Company self-assesses on reverse-charge lines (B2B services, standard rate).
REVERSE_CHARGE_RATE = Decimal(21)
# VAT the Company may deduct as input VAT (posted to VAT receivable).
DEDUCTIBLE = frozenset({NL21, NL9, NL0})

EU_COUNTRIES = frozenset(
    [
        "AT",
        "BE",
        "BG",
        "CY",
        "CZ",
        "DE",
        "DK",
        "EE",
        "ES",
        "FI",
        "FR",
        "GR",
        "HR",
        "HU",
        "IE",
        "IT",
        "LT",
        "LU",
        "LV",
        "MT",
        "NL",
        "PL",
        "PT",
        "RO",
        "SE",
        "SI",
        "SK",
    ]
)
