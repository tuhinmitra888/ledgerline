"""Minimal NL-style chart of accounts for v1."""

BANK = "1100"
BANK_CLEARING = "1180"
VAT_RECEIVABLE = "1520"
VAT_PAYABLE = "1530"
AP_CONTROL = "1600"
SUSPENSE = "1990"
GENERAL_EXPENSES = "4000"
BANK_FEES = "4900"
WRITE_OFFS = "4950"

CHART: list[tuple[str, str, str]] = [
    (BANK, "Bank", "asset"),
    (BANK_CLEARING, "Bank clearing (payments in transit)", "asset"),
    (VAT_RECEIVABLE, "VAT receivable (voorbelasting)", "asset"),
    (VAT_PAYABLE, "VAT payable", "liability"),
    (AP_CONTROL, "AP control (crediteuren)", "liability"),
    (SUSPENSE, "Suspense", "asset"),
    (GENERAL_EXPENSES, "General expenses", "expense"),
    (BANK_FEES, "Bank fees", "expense"),
    (WRITE_OFFS, "Small differences written off", "expense"),
]
# The only accounts a Manual journal may post to (against Bank).
MANUAL_JOURNAL_ACCOUNTS = (BANK_FEES, WRITE_OFFS)
