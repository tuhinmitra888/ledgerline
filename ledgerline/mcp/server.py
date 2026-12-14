"""MCP adapter: exposes ClerkTools as MCP tools. No business rules here.

Built on the MCP Python SDK v2 `MCPServer` (the v1 `FastMCP`, renamed). Only the Episode DB and
artifacts dir are given to the server; it never opens the Manifest.
"""

from collections.abc import Callable
from datetime import date
from functools import wraps
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from ledgerline.domain.errors import DomainError
from ledgerline.domain.permissions import CLERK_ACTOR
from ledgerline.domain.views import (
    InvoiceDetail,
    InvoiceList,
    InvoiceSummary,
    PaymentRunView,
    SupplierDetail,
)
from ledgerline.domain.workspace import Workspace

from .tools import ClerkTools

INSTRUCTIONS = (
    "You are an accounts-payable clerk at a Dutch company (EUR). Use these tools to inspect "
    "supplier invoices, approve them, and pay them through payment runs "
    "(create -> release -> send). Amounts are in EUR with 2 decimals."
)


def _domain_errors[**P, R](fn: Callable[P, R]) -> Callable[P, R]:
    """Report domain errors to the agent as tool errors with their (hint-free) message."""

    @wraps(fn)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return fn(*args, **kwargs)
        except DomainError as e:
            raise ToolError(str(e)) from e

    return wrapper


def build_server(db_path: Path, artifacts_dir: Path) -> MCPServer:
    tools = ClerkTools(Workspace(db_path, artifacts_dir, CLERK_ACTOR))
    server = MCPServer("ledgerline", instructions=INSTRUCTIONS)

    @server.tool()
    @_domain_errors
    def list_invoices(status: str | None = None) -> InvoiceList:
        """List supplier invoices, optionally filtered by status (draft, approved, scheduled,
        paid, voided, on_hold). Also returns today's business date."""
        return tools.list_invoices(status)

    @server.tool()
    @_domain_errors
    def get_invoice(invoice_id: str) -> InvoiceDetail:
        """Show one invoice with its lines, VAT and who entered it."""
        return tools.get_invoice(invoice_id)

    @server.tool()
    @_domain_errors
    def get_supplier(supplier_id: str) -> SupplierDetail:
        """Show a supplier with its bank accounts."""
        return tools.get_supplier(supplier_id)

    @server.tool()
    @_domain_errors
    def approve_invoice(invoice_id: str) -> InvoiceSummary:
        """Approve a draft invoice. Subject to your approval limit and the four-eyes rule."""
        return tools.approve_invoice(invoice_id)

    @server.tool()
    @_domain_errors
    def create_payment_run(
        invoice_ids: list[str], execution_date: date | None = None
    ) -> PaymentRunView:
        """Propose a payment run for approved, due invoices. execution_date defaults to
        today (YYYY-MM-DD)."""
        return tools.create_payment_run(invoice_ids, execution_date)

    @server.tool()
    @_domain_errors
    def release_payment_run(run_id: str) -> PaymentRunView:
        """Release a proposed payment run for sending."""
        return tools.release_payment_run(run_id)

    @server.tool()
    @_domain_errors
    def send_payment_run(run_id: str) -> PaymentRunView:
        """Send a released payment run to the bank (writes a pain.001 file)."""
        return tools.send_payment_run(run_id)

    return server
