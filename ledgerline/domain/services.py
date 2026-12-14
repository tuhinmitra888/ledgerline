"""Domain services: every business rule, permission check and posting lives here."""

import hashlib
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ledgerline.iso20022.pain001 import Initiation, Party, Transfer, write_pain001
from ledgerline.peppol.ubl import UblError, parse_ubl

from . import ledger
from .errors import InvalidState, NotFound, ValidationFailed
from .models import (
    ApprovalLog,
    Artifact,
    CompanyBankAccount,
    InboxItem,
    Invoice,
    InvoiceLine,
    PaymentInstruction,
    PaymentRun,
    Supplier,
    SupplierBankAccount,
)
from .money import ZERO
from .permissions import (
    check_can_approve,
    check_can_propose,
    check_can_release,
    check_can_void,
)
from .views import (
    BankAccountView,
    InstructionView,
    InvoiceDetail,
    InvoiceLineView,
    InvoiceList,
    InvoiceSummary,
    PaymentRunView,
    SupplierDetail,
)
from .workspace import Workspace, approval_limit, clock, next_id

INVOICE_STATUSES = ("draft", "approved", "scheduled", "paid", "voided", "on_hold")
VOIDABLE = ("draft", "approved", "on_hold")
REASON_MAX = 140


def _alnum(text: str) -> str:
    return "".join(c for c in text.upper() if c.isalnum())


def _digits(text: str) -> str:
    return "".join(c for c in text if c.isdigit())


def reference_matches(search: str, reference: str) -> bool:
    """Search on Supplier reference ignoring case, spacing and punctuation; a search with
    digits also matches on the digits alone, so a prefix need not be typed."""
    key = _alnum(search)
    digits = _digits(search)
    return (bool(key) and key in _alnum(reference)) or (
        bool(digits) and digits in _digits(reference)
    )


def _invoice(s: Session, invoice_id: str) -> Invoice:
    inv = s.get(Invoice, invoice_id)
    if inv is None:
        raise NotFound("Invoice not found.")
    return inv


def _summary(inv: Invoice) -> InvoiceSummary:
    return InvoiceSummary(
        id=inv.id,
        supplier_id=inv.supplier_id,
        supplier_name=inv.supplier.name,
        supplier_reference=inv.supplier_reference,
        issue_date=inv.issue_date,
        due_date=inv.due_date,
        currency=inv.currency,
        gross=inv.gross,
        status=inv.status,
    )


class InvoiceService:
    def __init__(self, ws: Workspace) -> None:
        self.ws = ws

    def list_invoices(
        self,
        status: str | None = None,
        supplier_id: str | None = None,
        reference: str | None = None,
    ) -> InvoiceList:
        """List Invoices, optionally filtered by status, Supplier and Supplier reference."""
        if status is not None and status not in INVOICE_STATUSES:
            raise ValidationFailed(f"Unknown status. Use one of: {', '.join(INVOICE_STATUSES)}.")
        with self.ws.tx() as s:
            q = select(Invoice).order_by(Invoice.due_date, Invoice.supplier_reference, Invoice.id)
            if status is not None:
                q = q.where(Invoice.status == status)
            if supplier_id is not None:
                q = q.where(Invoice.supplier_id == supplier_id)
            invoices = [
                i
                for i in s.scalars(q)
                if reference is None or reference_matches(reference, i.supplier_reference)
            ]
            return InvoiceList(
                business_date=clock(s).today(),
                approval_limit=approval_limit(s),
                invoices=[_summary(i) for i in invoices],
            )

    def get_invoice(self, invoice_id: str) -> InvoiceDetail:
        with self.ws.tx() as s:
            inv = _invoice(s, invoice_id)
            return InvoiceDetail(
                **_summary(inv).model_dump(),
                net=inv.net,
                vat=inv.vat,
                entered_by=inv.entered_by,
                lines=[
                    InvoiceLineView(
                        line_no=ln.line_no,
                        description=ln.description,
                        net=ln.net,
                        vat_code=ln.vat_code,
                        vat_rate=ln.vat_rate,
                        vat=ln.vat,
                    )
                    for ln in inv.lines
                ],
            )

    def void_invoice(self, invoice_id: str, reason: str) -> InvoiceSummary:
        """Void a draft, approved or on-hold Invoice. An approved one gets its approval
        posting reversed in the same transaction, so it leaves the AP subledger."""
        reason = reason.strip()
        if not reason:
            raise ValidationFailed("Give a reason for voiding.")
        if len(reason) > REASON_MAX:
            raise ValidationFailed(f"Reason is longer than {REASON_MAX} characters.")
        with self.ws.tx() as s:
            inv = _invoice(s, invoice_id)
            if inv.status not in VOIDABLE:
                raise InvalidState(
                    f"Invoice is {inv.status}; only draft, approved or on-hold invoices can "
                    "be voided."
                )
            check_can_void(self.ws.actor, inv.status, inv.gross, approval_limit(s))
            if inv.status == "approved":
                ledger.post(s, ledger.InvoiceVoided(inv))
            inv.status = "voided"
            inv.void_reason = reason
            return _summary(inv)

    def intake_inbox_item(self, item_id: str) -> str:
        """Turn a Peppol Inbox item into an Invoice draft entered by the acting user."""
        with self.ws.tx() as s:
            item = s.get(InboxItem, item_id)
            if item is None or item.status != "new":
                raise NotFound("Inbox item not found.")
            try:
                draft = parse_ubl(item.content.encode())
            except UblError as e:
                raise ValidationFailed(str(e)) from e
            supplier = s.scalars(
                select(Supplier).where(Supplier.vat_id == draft.supplier_vat_id)
            ).first()
            if supplier is None:
                raise ValidationFailed("No Supplier with this VAT ID.")
            if draft.currency != "EUR":
                raise ValidationFailed("Only EUR invoices are supported.")
            inv = Invoice(
                id=next_id(s),
                supplier_id=supplier.id,
                supplier_reference=draft.supplier_reference,
                issue_date=draft.issue_date,
                due_date=draft.due_date,
                currency=draft.currency,
                net=draft.net,
                vat=draft.vat,
                gross=draft.gross,
                status="draft",
                entered_by=self.ws.actor.user_id,
                reconciled=False,
            )
            s.add(inv)
            for n, ln in enumerate(draft.lines, start=1):
                s.add(
                    InvoiceLine(
                        id=next_id(s),
                        invoice_id=inv.id,
                        line_no=n,
                        description=ln.description,
                        net=ln.net,
                        vat_code=ln.vat_code,
                        vat_rate=ln.vat_rate,
                        vat=ln.vat,
                    )
                )
            item.status = "processed"
            item.invoice_id = inv.id
            return inv.id


class SupplierService:
    def __init__(self, ws: Workspace) -> None:
        self.ws = ws

    def get_supplier(self, supplier_id: str) -> SupplierDetail:
        with self.ws.tx() as s:
            sup = s.get(Supplier, supplier_id)
            if sup is None:
                raise NotFound("Supplier not found.")
            return SupplierDetail(
                id=sup.id,
                name=sup.name,
                country=sup.country,
                vat_id=sup.vat_id,
                payment_terms_days=sup.payment_terms_days,
                bank_accounts=[
                    BankAccountView(
                        iban=a.iban,
                        bic=a.bic,
                        holder=a.holder,
                        verified=a.verified,
                    )
                    for a in sup.bank_accounts
                    if a.active
                ],
            )


class ApprovalService:
    def __init__(self, ws: Workspace) -> None:
        self.ws = ws

    def approve_invoice(self, invoice_id: str) -> InvoiceSummary:
        """Approve a draft Invoice: four-eyes + Approval limit, then post expense/VAT/AP."""
        actor = self.ws.actor
        with self.ws.tx() as s:
            inv = _invoice(s, invoice_id)
            if inv.status != "draft":
                raise InvalidState(f"Invoice is {inv.status}; only draft invoices can be approved.")
            limit = approval_limit(s)
            check_can_approve(actor, inv.entered_by, inv.gross, limit)
            ledger.post(s, ledger.InvoiceApproved(inv))
            inv.status = "approved"
            s.add(
                ApprovalLog(
                    id=next_id(s),
                    invoice_id=inv.id,
                    actor=actor.user_id,
                    role=actor.role.name,
                    approval_limit=limit if actor.role.limited else None,
                    gross=inv.gross,
                    business_date=clock(s).today(),
                )
            )
            return _summary(inv)


def _run(s: Session, run_id: str) -> PaymentRun:
    run = s.get(PaymentRun, run_id)
    if run is None:
        raise NotFound("Payment run not found.")
    return run


def _run_view(run: PaymentRun, file: str | None = None) -> PaymentRunView:
    return PaymentRunView(
        id=run.id,
        status=run.status,
        execution_date=run.execution_date,
        total=run.total,
        instructions=[
            InstructionView(
                invoice_id=i.invoice_id,
                supplier_name=i.creditor_name,
                iban=i.iban,
                amount=i.amount,
                end_to_end_id=i.end_to_end_id,
            )
            for i in run.instructions
        ],
        file=file,
    )


def _payee_account(supplier: Supplier) -> SupplierBankAccount:
    accounts = [a for a in supplier.bank_accounts if a.active and a.verified]
    if len(accounts) != 1:
        raise ValidationFailed(f"Supplier {supplier.name} has no single verified bank account.")
    return accounts[0]


class PaymentService:
    def __init__(self, ws: Workspace) -> None:
        self.ws = ws

    def create_payment_run(
        self, invoice_ids: list[str], execution_date: date | None = None
    ) -> PaymentRunView:
        """Propose a run for approved, due Invoices. One Payment instruction per Invoice."""
        check_can_propose(self.ws.actor)
        if not invoice_ids:
            raise ValidationFailed("Select at least one invoice.")
        if len(set(invoice_ids)) != len(invoice_ids):
            raise ValidationFailed("An invoice is selected more than once.")
        with self.ws.tx() as s:
            today = clock(s).today()
            execution = execution_date or today
            if execution < today:
                raise ValidationFailed("Execution date cannot be in the past.")
            bank = s.scalars(select(CompanyBankAccount).order_by(CompanyBankAccount.id)).first()
            assert bank is not None
            run = PaymentRun(
                id=next_id(s),
                execution_date=execution,
                status="proposed",
                company_bank_account_id=bank.id,
                total=ZERO,
                created_by=self.ws.actor.user_id,
            )
            s.add(run)
            for seq, invoice_id in enumerate(invoice_ids, start=1):
                inv = _invoice(s, invoice_id)
                if inv.status != "approved":
                    raise InvalidState(
                        f"Invoice {inv.supplier_reference} is {inv.status}; only approved "
                        "invoices can be paid."
                    )
                if inv.due_date > execution:
                    raise ValidationFailed(f"Invoice {inv.supplier_reference} is not due.")
                payee = _payee_account(inv.supplier)
                ins_id = next_id(s)
                s.add(
                    PaymentInstruction(
                        id=ins_id,
                        run_id=run.id,
                        seq=seq,
                        invoice_id=inv.id,
                        supplier_id=inv.supplier_id,
                        supplier_bank_account_id=payee.id,
                        creditor_name=payee.holder,
                        iban=payee.iban,
                        bic=payee.bic,
                        amount=inv.gross,
                        end_to_end_id=ins_id.replace("-", "")[:35],
                        remittance=inv.supplier_reference[:140],
                    )
                )
                run.total += inv.gross
                inv.status = "scheduled"
            s.flush()
            s.refresh(run)
            return _run_view(run)

    def release_payment_run(self, run_id: str) -> PaymentRunView:
        actor = self.ws.actor
        with self.ws.tx() as s:
            run = _run(s, run_id)
            if run.status != "proposed":
                raise InvalidState(
                    f"Payment run is {run.status}; only proposed runs can be released."
                )
            limit = approval_limit(s)
            check_can_release(actor, run.total, limit)
            run.status = "released"
            run.released_by = actor.user_id
            run.released_role = actor.role.name
            run.released_limit = limit if actor.role.limited else None
            return _run_view(run)

    def send_payment_run(self, run_id: str) -> PaymentRunView:
        """Write a validated pain.001, post AP -> bank clearing, mark Invoices paid."""
        check_can_propose(self.ws.actor)
        with self.ws.tx() as s:
            run = _run(s, run_id)
            if run.status != "released":
                raise InvalidState(f"Payment run is {run.status}; only released runs can be sent.")
            bank = s.get(CompanyBankAccount, run.company_bank_account_id)
            assert bank is not None
            xml = write_pain001(
                Initiation(
                    message_id=run.id.replace("-", ""),
                    payment_info_id=run.id.replace("-", "")[:35],
                    created_at=clock(s).now(),
                    execution_date=run.execution_date,
                    debtor=Party(bank.holder, bank.iban, bank.bic),
                    transfers=[
                        Transfer(
                            i.end_to_end_id,
                            i.amount,
                            Party(i.creditor_name, i.iban, i.bic),
                            i.remittance,
                        )
                        for i in run.instructions
                    ],
                )
            )
            filename = f"pain001-{run.id}.xml"
            self.ws.artifacts_dir.mkdir(parents=True, exist_ok=True)
            (self.ws.artifacts_dir / filename).write_bytes(xml)
            s.add(
                Artifact(
                    id=next_id(s),
                    kind="pain.001",
                    filename=filename,
                    sha256=hashlib.sha256(xml).hexdigest(),
                    run_id=run.id,
                )
            )
            for ins in run.instructions:
                ledger.post(s, ledger.PaymentSent(ins))
                inv = _invoice(s, ins.invoice_id)
                inv.status = "paid"
            run.status = "sent"
            return _run_view(run, filename)
