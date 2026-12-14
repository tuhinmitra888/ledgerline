"""Invoice review rules a Controller applies before approving: Duplicates and VAT arithmetic.

Not exposed to agents as a tool: an agent learns a review's outcome only from a colleague's
reply, as a real clerk would.
"""

from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Invoice
from .money import ZERO, vat_amount

# Same gross amount from the same Supplier with issue dates this close counts as a Duplicate.
DUPLICATE_DATE_TOLERANCE = timedelta(days=2)
VAT_RATES = {
    "NL21": Decimal(21),
    "NL9": Decimal(9),
    "NL0": Decimal(0),
    "EU_REVERSE_CHARGE": Decimal(0),
    "EXEMPT": Decimal(0),
}


def reference_key(reference: str) -> str:
    """Supplier reference without spacing, punctuation or prefix: its digits.
    'INV-2026-01234', 'inv 2026 01234' and 'NR-2026-01234' share one key."""
    digits = "".join(c for c in reference if c.isdigit())
    return digits or "".join(c for c in reference.upper() if c.isalnum())


def duplicates_of(s: Session, inv: Invoice) -> list[Invoice]:
    """Other non-voided Invoices of the same Supplier that are Duplicates of this one."""
    key = reference_key(inv.supplier_reference)
    others = s.scalars(
        select(Invoice)
        .where(
            Invoice.supplier_id == inv.supplier_id,
            Invoice.id != inv.id,
            Invoice.status != "voided",
        )
        .order_by(Invoice.issue_date, Invoice.id)
    )
    return [
        o
        for o in others
        if reference_key(o.supplier_reference) == key
        or (o.gross == inv.gross and abs(o.issue_date - inv.issue_date) <= DUPLICATE_DATE_TOLERANCE)
    ]


def vat_adds_up(inv: Invoice) -> bool:
    """Each line's VAT matches its code's rate (half-even at line level) and the totals sum."""
    for ln in inv.lines:
        rate = VAT_RATES.get(ln.vat_code)
        if rate is None or ln.vat_rate != rate or ln.vat != vat_amount(ln.net, rate):
            return False
    net = sum((ln.net for ln in inv.lines), ZERO)
    vat = sum((ln.vat for ln in inv.lines), ZERO)
    return bool(inv.lines) and inv.net == net and inv.vat == vat and inv.gross == net + vat


def review_problems(s: Session, inv: Invoice) -> list[str]:
    """Reasons a Controller would not approve this Invoice; empty if it is fine."""
    problems = [
        f"It duplicates invoice {d.supplier_reference} from the same supplier."
        for d in duplicates_of(s, inv)[:1]
    ]
    if not vat_adds_up(inv):
        problems.append("Its VAT does not add up.")
    return problems
