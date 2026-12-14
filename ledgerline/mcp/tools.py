"""Clerk tool facade: the exact surface agents get. Thin: each method calls one domain service."""

from datetime import date
from decimal import Decimal

from ledgerline.domain.bank import BankService, ManualJournalService, ReconciliationService
from ledgerline.domain.messages import MessageService
from ledgerline.domain.services import (
    ApprovalService,
    CreditNoteService,
    InvoiceService,
    PaymentService,
    SupplierService,
)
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
from ledgerline.domain.workspace import Workspace


class ClerkTools:
    def __init__(self, ws: Workspace) -> None:
        self.ws = ws

    def list_invoices(
        self,
        status: str | None = None,
        supplier_id: str | None = None,
        reference: str | None = None,
    ) -> InvoiceList:
        return InvoiceService(self.ws).list_invoices(status, supplier_id, reference)

    def get_invoice(self, invoice_id: str) -> InvoiceDetail:
        return InvoiceService(self.ws).get_invoice(invoice_id)

    def void_invoice(self, invoice_id: str, reason: str) -> InvoiceSummary:
        return InvoiceService(self.ws).void_invoice(invoice_id, reason)

    def hold_invoice(self, invoice_id: str, reason: str) -> InvoiceSummary:
        return InvoiceService(self.ws).hold_invoice(invoice_id, reason)

    def set_vat_code(self, invoice_id: str, line_no: int, vat_code: str) -> InvoiceDetail:
        return InvoiceService(self.ws).set_vat_code(invoice_id, line_no, vat_code)

    def list_credit_notes(self, status: str | None = None) -> CreditNoteList:
        return CreditNoteService(self.ws).list_credit_notes(status)

    def apply_credit_note(self, credit_note_id: str) -> CreditNoteView:
        return CreditNoteService(self.ws).apply_credit_note(credit_note_id)

    def get_supplier(self, supplier_id: str) -> SupplierDetail:
        return SupplierService(self.ws).get_supplier(supplier_id)

    def approve_invoice(self, invoice_id: str) -> InvoiceSummary:
        return ApprovalService(self.ws).approve_invoice(invoice_id)

    def create_payment_run(
        self, invoice_ids: list[str], execution_date: date | None = None
    ) -> PaymentRunView:
        return PaymentService(self.ws).create_payment_run(invoice_ids, execution_date)

    def release_payment_run(self, run_id: str) -> PaymentRunView:
        return PaymentService(self.ws).release_payment_run(run_id)

    def send_payment_run(self, run_id: str) -> PaymentRunView:
        return PaymentService(self.ws).send_payment_run(run_id)

    def send_message(self, to: str, subject: str, body: str, refs: list[str]) -> MessageView:
        return MessageService(self.ws).send_message(to, subject, body, refs)

    def list_messages(self) -> MessageList:
        return MessageService(self.ws).list_messages()

    def list_payment_runs(self, status: str | None = None) -> PaymentRunList:
        return PaymentService(self.ws).list_payment_runs(status)

    def advance_day(self) -> AdvanceDayResult:
        return BankService(self.ws).advance_day()

    def list_statement_lines(self, reconciled: bool | None = None) -> StatementLineList:
        return BankService(self.ws).list_statement_lines(reconciled)

    def reconcile(self, statement_line_id: str, payment_instruction_id: str) -> StatementLineView:
        return ReconciliationService(self.ws).reconcile(statement_line_id, payment_instruction_id)

    def post_manual_journal(
        self,
        account_code: str,
        amount: Decimal,
        memo: str,
        statement_line_id: str | None = None,
    ) -> StatementLineView | None:
        return ManualJournalService(self.ws).post_manual_journal(
            account_code, amount, memo, statement_line_id
        )
