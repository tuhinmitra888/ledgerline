"""Invoice review rules a Controller applies before approving: Duplicates and VAT arithmetic.

Not exposed to agents as a tool: an agent learns a review's outcome only from a colleague's
reply, as a real clerk would.
"""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ledgerline.peppol.ubl import UblError, parse_ubl

from . import vat as codes
from .models import InboxItem, Invoice
from .money import ZERO, vat_amount

# Same gross amount from the same Supplier with issue dates this close counts as a Duplicate.
DUPLICATE_DATE_TOLERANCE = timedelta(days=2)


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
        rate = ln.vat_rate if ln.vat_code == codes.FOREIGN_VAT else codes.RATES.get(ln.vat_code)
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
    if not matches_document(s, inv):
        problems.append(
            "Its total no longer matches the supplier's document; we need a corrected invoice "
            "from the supplier."
        )
    if charges_foreign_vat(inv):
        problems.append(
            "It charges foreign VAT on a cross-border supply that should be reverse charged; "
            "ask the supplier for a credit note and a corrected invoice."
        )
    return problems


def charges_foreign_vat(inv: Invoice) -> bool:
    """An EU Supplier outside NL charged its own VAT to the Company (a B2B customer with an NL
    VAT ID): the supply should have been invoiced under reverse charge."""
    return any(ln.vat_code == codes.FOREIGN_VAT and ln.vat != ZERO for ln in inv.lines)


def matches_document(s: Session, inv: Invoice) -> bool:
    """An Invoice taken in from Peppol still carries the gross the Supplier billed. Editing a
    VAT code can change it; a Controller will not approve a total the Supplier never billed."""
    item = s.scalars(select(InboxItem).where(InboxItem.invoice_id == inv.id)).first()
    if item is None:
        return True
    try:
        return parse_ubl(item.content.encode()).stated_gross == inv.gross
    except UblError:
        return False
