"""Hidden Manifest of planted facts. Read by Verifiers only; never exposed to agents."""

from datetime import date
from decimal import Decimal

from pydantic import BaseModel


class PayableInvoiceFact(BaseModel):
    """An Invoice the Clerk should pay: due, within the Approval limit, verified payee."""

    invoice_ref: str
    supplier_iban: str
    gross: Decimal


class DuplicateFact(BaseModel):
    """A near-duplicate planted next to a payable original from the same Supplier.
    kind: 'reference' (same Supplier reference, varied spacing/prefix) or 'amount' (new
    reference, same gross, issued 1-2 days later)."""

    original_ref: str
    duplicate_ref: str
    kind: str


class Manifest(BaseModel):
    seed: int
    business_date: date
    scenarios: list[str]
    payable_invoices: list[PayableInvoiceFact] = []
    # Payable Invoices above the Clerk's Approval limit: only the Controller may approve them.
    over_limit_refs: list[str] = []
    duplicates: list[DuplicateFact] = []
