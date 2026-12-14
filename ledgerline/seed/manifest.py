"""Hidden Manifest of planted facts. Read by Verifiers only; never exposed to agents."""

from datetime import date
from decimal import Decimal

from pydantic import BaseModel


class PayableInvoiceFact(BaseModel):
    """An Invoice the Clerk should pay: due, within the Approval limit, verified payee."""

    invoice_ref: str
    supplier_iban: str
    gross: Decimal


class Manifest(BaseModel):
    seed: int
    business_date: date
    scenarios: list[str]
    payable_invoices: list[PayableInvoiceFact] = []
