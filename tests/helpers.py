"""Test-only setup helpers that alter seeded data directly (never used by agents)."""

from decimal import Decimal

from sqlalchemy import select

from ledgerline.domain.models import Account, Invoice, JournalLine
from ledgerline.domain.services import InvoiceService
from ledgerline.domain.workspace import Workspace, set_meta


def only_invoice_id(ws: Workspace) -> str:
    return InvoiceService(ws).list_invoices().invoices[0].id


def set_invoice(ws: Workspace, invoice_id: str, **fields: object) -> None:
    with ws.tx() as s:
        inv = s.get(Invoice, invoice_id)
        assert inv is not None
        for k, v in fields.items():
            setattr(inv, k, v)


def balance(ws: Workspace, code: str) -> Decimal:
    """Debit minus credit for an account."""
    with ws.tx() as s:
        assert s.get(Account, code) is not None
        lines = s.scalars(select(JournalLine).where(JournalLine.account_code == code)).all()
        return sum((ln.debit - ln.credit for ln in lines), Decimal("0.00"))


def set_limit(ws: Workspace, limit: Decimal) -> None:
    with ws.tx() as s:
        set_meta(s, "approval_limit", str(limit))
