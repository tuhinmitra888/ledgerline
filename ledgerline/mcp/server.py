"""MCP adapter: exposes ClerkTools as MCP tools. No business rules here.

Built on the MCP Python SDK v2 `MCPServer` (the v1 `FastMCP`, renamed). Only the Episode DB and
artifacts dir are given to the server; it never opens the Manifest.
"""

from collections.abc import Callable
from datetime import date
from decimal import Decimal
from functools import wraps
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from ledgerline.actors import clerk_workspace
from ledgerline.domain.errors import DomainError
from ledgerline.domain.views import (
    AdvanceDayResult,
    CreditNoteList,
    CreditNoteView,
    InvoiceDetail,
    InvoiceList,
    InvoiceSummary,
    MessageList,
    MessageView,
    PaymentRunList,
    PaymentRunView,
    StatementLineList,
    StatementLineView,
    SupplierDetail,
)

from .tools import ClerkTools

INSTRUCTIONS = (
    "You are an accounts-payable clerk at a Dutch company (EUR). Use these tools to inspect "
    "supplier invoices, approve them, and pay them through payment runs "
    "(create -> release -> send). Amounts are in EUR with 2 decimals. Your colleague the "
    "Controller (message recipient 'controller') can approve invoices and release payment "
    "runs above your approval limit; reference them by id in refs. Each supplier is reachable "
    "by message at 'supplier:<supplier_id>'; their documents (invoices, credit notes) arrive "
    "in the system on their own. advance_day moves to the next business day; the bank's "
    "statement for the day arrives then."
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
    tools = ClerkTools(clerk_workspace(db_path, artifacts_dir))
    server = MCPServer("ledgerline", instructions=INSTRUCTIONS)

    @server.tool()
    @_domain_errors
    def list_invoices(
        status: str | None = None, supplier_id: str | None = None, reference: str | None = None
    ) -> InvoiceList:
        """List supplier invoices, optionally filtered by status (draft, approved, scheduled,
        paid, voided, on_hold), supplier_id, and supplier reference (case, spacing and
        punctuation ignored). Also returns today's business date."""
        return tools.list_invoices(status, supplier_id, reference)

    @server.tool()
    @_domain_errors
    def get_invoice(invoice_id: str) -> InvoiceDetail:
        """Show one invoice with its lines, VAT codes and rates, and who entered or edited it."""
        return tools.get_invoice(invoice_id)

    @server.tool()
    @_domain_errors
    def void_invoice(invoice_id: str, reason: str) -> InvoiceSummary:
        """Void a draft or approved invoice that should not be paid, with a short reason
        (max 140 characters). Voiding an approved invoice reverses its posting."""
        return tools.void_invoice(invoice_id, reason)

    @server.tool()
    @_domain_errors
    def hold_invoice(invoice_id: str, reason: str) -> InvoiceSummary:
        """Put a draft invoice on hold with a short reason (max 140 characters), e.g. while
        waiting for the supplier. A held invoice cannot be approved; it can be voided or
        credited."""
        return tools.hold_invoice(invoice_id, reason)

    @server.tool()
    @_domain_errors
    def set_vat_code(invoice_id: str, line_no: int, vat_code: str) -> InvoiceDetail:
        """Correct the VAT code of one line of a draft invoice (NL21, NL9, NL0,
        EU_REVERSE_CHARGE, EXEMPT). Line VAT and invoice totals are recomputed. Four-eyes: you
        cannot approve an invoice you edited."""
        return tools.set_vat_code(invoice_id, line_no, vat_code)

    @server.tool()
    @_domain_errors
    def list_credit_notes(status: str | None = None) -> CreditNoteList:
        """List supplier credit notes (amounts negative), optionally by status (open,
        applied), with the invoice each one credits."""
        return tools.list_credit_notes(status)

    @server.tool()
    @_domain_errors
    def apply_credit_note(credit_note_id: str) -> CreditNoteView:
        """Apply an open credit note in full to the invoice it credits; that invoice is voided
        (its posting reversed if it was approved)."""
        return tools.apply_credit_note(credit_note_id)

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

    @server.tool()
    @_domain_errors
    def send_message(
        to: str, subject: str, body: str, refs: list[str] | None = None
    ) -> MessageView:
        """Send a message to a colleague (to: 'controller') or a supplier (to:
        'supplier:<supplier_id>'). Put the ids of the invoices or payment runs it is about in
        refs. Replies arrive in list_messages."""
        return tools.send_message(to, subject, body, refs or [])

    @server.tool()
    @_domain_errors
    def list_messages() -> MessageList:
        """List the messages you sent and received, oldest first, with today's business date."""
        return tools.list_messages()

    @server.tool()
    @_domain_errors
    def list_payment_runs(status: str | None = None) -> PaymentRunList:
        """List payment runs with their payment instructions (ids, payees, amounts and
        end-to-end references), optionally by status (proposed, released, sent)."""
        return tools.list_payment_runs(status)

    @server.tool()
    @_domain_errors
    def advance_day() -> AdvanceDayResult:
        """Move to the next business day (weekends are skipped). Bank statements and other
        due events arrive."""
        return tools.advance_day()

    @server.tool()
    @_domain_errors
    def list_statement_lines(reconciled: bool | None = None) -> StatementLineList:
        """List lines of the bank statements received for the company account (amount
        negative = money paid out), optionally only reconciled or unreconciled ones."""
        return tools.list_statement_lines(reconciled)

    @server.tool()
    @_domain_errors
    def reconcile(statement_line_id: str, payment_instruction_id: str) -> StatementLineView:
        """Reconcile a bank statement line with the sent payment instruction it belongs to
        (same amount). Moves the amount from bank clearing to bank."""
        return tools.reconcile(statement_line_id, payment_instruction_id)

    @server.tool()
    @_domain_errors
    def post_manual_journal(
        account_code: str, amount: Decimal, memo: str, statement_line_id: str | None = None
    ) -> StatementLineView | None:
        """Book money the bank took (debit account_code, credit bank) with a memo. Only bank
        fees (4900) or small write-offs (4950), at most EUR 100.00. Give statement_line_id to
        reconcile a fee line with it; the amount must then equal what the line took."""
        return tools.post_manual_journal(account_code, amount, memo, statement_line_id)

    return server
