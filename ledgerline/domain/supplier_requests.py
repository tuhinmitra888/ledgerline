"""Supplier requests: how a Supplier answers a Clerk's Message about its Invoices.

The acting user is the Supplier (`supplier:<supplier_id>`). For each Invoice named in refs it
checks its own document by rule, never from the Manifest or an LLM:

- An EU Supplier outside NL that charged its own VAT (FOREIGN_VAT) to the Company should have
  invoiced under reverse charge. It agrees and sends, as Peppol documents into the Inbox, a full
  Credit note for the Invoice and a corrected Invoice with the same lines under reverse charge
  (0% VAT, gross = net) and the same due date. It does this once per Invoice.
- Otherwise the Invoice is correct as issued.

Documents land the same Business date (Advance day is a later slice). Reference numbers come
from a hash of the original reference, so the same actions give the same documents.
"""

import hashlib
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ledgerline.peppol.ubl import UblLineSpec, UblParty, write_ubl, write_ubl_credit_note

from . import vat as codes
from .errors import PermissionDenied
from .models import Company, CreditNote, InboxItem, Invoice, Supplier
from .review import charges_foreign_vat, reference_key
from .workspace import Workspace, clock, next_id

ADDRESS_PREFIX = "supplier:"


def address(supplier_id: str) -> str:
    return f"{ADDRESS_PREFIX}{supplier_id}"


def _number(text: str, salt: str, taken: set[str], fmt: str) -> str:
    """A 5-digit document number derived from text; bumped until its key is unused."""
    n = int(hashlib.sha256(f"{salt}:{text}".encode()).hexdigest()[:8], 16) % 90000 + 10000
    while reference_key(fmt.format(n=n)) in taken:
        n = n + 1 if n < 99999 else 10000
    return fmt.format(n=n)


def _party(sup: Supplier) -> UblParty:
    return UblParty(name=sup.name, vat_id=sup.vat_id, country=sup.country)


class SupplierRequestService:
    """Answers as the Supplier whose address is the acting user's id."""

    def __init__(self, ws: Workspace) -> None:
        if not ws.actor.user_id.startswith(ADDRESS_PREFIX) or ws.actor.role.can_approve:
            raise PermissionDenied("Only a supplier can answer supplier requests.")
        self.ws = ws
        self.supplier_id = ws.actor.user_id.removeprefix(ADDRESS_PREFIX)

    def answer(self, refs: list[str]) -> tuple[str, list[str]]:
        """The reply body, and the ids of new Inbox items to be taken in."""
        if not refs:
            return (
                "Which invoice is this about? Please put the invoice id in refs.",
                [],
            )
        lines: list[str] = []
        items: list[str] = []
        for ref in dict.fromkeys(refs):
            with self.ws.tx() as s:
                text, new = self._one(s, ref)
            lines.append(text)
            items += new
        return "\n".join(lines), items

    def _one(self, s: Session, ref: str) -> tuple[str, list[str]]:
        inv = s.get(Invoice, ref)
        sup = s.get(Supplier, self.supplier_id)
        assert sup is not None
        if inv is None or inv.supplier_id != sup.id:
            return f"{ref}: we can't find this invoice in our records.", []
        label = f"Invoice {inv.supplier_reference}"
        sent = s.scalars(
            select(CreditNote).where(
                CreditNote.supplier_id == sup.id,
                CreditNote.credited_reference == inv.supplier_reference,
            )
        ).first()
        if sent is not None:
            return f"{label}: we already sent credit note {sent.supplier_reference} for it.", []
        if not (
            sup.country != "NL" and sup.country in codes.EU_COUNTRIES and charges_foreign_vat(inv)
        ):
            return f"{label}: we have checked it and it is correct as issued.", []
        if inv.status == "paid":
            return (
                f"{label}: you are right that it should be reverse charged, but it has already "
                "been paid. Please contact our accounts department about a refund.",
                [],
            )
        return self._correct(s, sup, inv)

    def _correct(self, s: Session, sup: Supplier, inv: Invoice) -> tuple[str, list[str]]:
        today = clock(s).today()
        company = s.scalars(select(Company)).one()
        customer = UblParty(name=company.name, vat_id=company.vat_id, country=company.country)
        taken = {
            reference_key(r)
            for r in s.scalars(
                select(Invoice.supplier_reference).where(Invoice.supplier_id == sup.id)
            )
        }
        prefix = inv.supplier_reference.split("-")[0] if "-" in inv.supplier_reference else "INV"
        corrected_ref = _number(
            inv.supplier_reference, "corrected", taken, prefix + f"-{today.year}-{{n:05d}}"
        )
        cn_taken = {
            reference_key(r)
            for r in s.scalars(
                select(CreditNote.supplier_reference).where(CreditNote.supplier_id == sup.id)
            )
        }
        cn_ref = _number(inv.supplier_reference, "credit", cn_taken, f"CN-{today.year}-{{n:05d}}")
        account = next(a for a in sup.bank_accounts if a.active)
        credit = write_ubl_credit_note(
            cn_ref,
            today,
            inv.supplier_reference,
            _party(sup),
            customer,
            [
                UblLineSpec(
                    description=ln.description,
                    net=ln.net,
                    percent=ln.vat_rate,
                    category="S" if ln.vat_rate > 0 else "Z",
                )
                for ln in inv.lines
            ],
        )
        corrected = write_ubl(
            corrected_ref,
            today,
            inv.due_date,
            _party(sup),
            customer,
            account.iban,
            account.bic,
            [
                UblLineSpec(
                    description=ln.description, net=ln.net, percent=Decimal(0), category="AE"
                )
                for ln in inv.lines
            ],
        )
        items = []
        for xml in (credit, corrected):
            items.append(next_id(s))
            s.add(
                InboxItem(
                    id=items[-1],
                    received_on=today,
                    format="peppol_ubl",
                    content=xml.decode(),
                    status="new",
                    invoice_id=None,
                )
            )
        body = (
            f"Invoice {inv.supplier_reference}: you are right, as a cross-border B2B service it is "
            f"reverse charged. We have sent credit note {cn_ref} cancelling it in full and "
            f"corrected invoice {corrected_ref} (reverse charge, no VAT) to your Peppol inbox."
        )
        return body, items
