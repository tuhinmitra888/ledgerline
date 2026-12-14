"""Clerk tool facade: the exact surface agents get. Thin: each method calls one domain service."""

from datetime import date

from ledgerline.domain.messages import MessageService
from ledgerline.domain.services import (
    ApprovalService,
    CreditNoteService,
    InvoiceService,
    PaymentService,
    SupplierService,
)
from ledgerline.domain.views import (
    CreditNoteList,
    CreditNoteView,
    InvoiceDetail,
    InvoiceList,
    InvoiceSummary,
    MessageList,
    MessageView,
    PaymentRunView,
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
