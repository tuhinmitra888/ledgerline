"""005: VAT codes, reverse-charge and foreign-VAT postings, hold, set_vat_code, credit notes."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from ledgerline.domain import accounts as acc
from ledgerline.domain.errors import InvalidState, PermissionDenied, ValidationFailed
from ledgerline.domain.iban import make_iban
from ledgerline.domain.models import CreditNote, InboxItem, Invoice, Supplier, SupplierBankAccount
from ledgerline.domain.permissions import SYSTEM_ACTOR
from ledgerline.domain.services import (
    ApprovalService,
    CreditNoteService,
    InvoiceService,
    PaymentService,
)
from ledgerline.domain.workspace import Workspace, clock, next_id
from ledgerline.peppol.ubl import (
    UblLineSpec,
    UblParty,
    parse_ubl,
    parse_ubl_credit_note,
    write_ubl,
    write_ubl_credit_note,
)
from ledgerline.seed.generator import COMPANY
from ledgerline.verify.invariants import check_invariants
from tests.helpers import balance

DE = UblParty(name="Rheinwerk Consulting GmbH", vat_id="DE811907980", country="DE")
DE_IBAN = make_iban("DE", "370400440532013000")
COMPANY_DATE = date(2026, 3, 2)


def _system(ws: Workspace) -> Workspace:
    return Workspace(ws.db_path, ws.artifacts_dir, SYSTEM_ACTOR)


def _deliver(ws: Workspace, xml: bytes) -> str:
    """Put a Peppol document in the Inbox and take it in as the system (access point)."""
    with ws.tx() as s:
        item_id = next_id(s)
        s.add(
            InboxItem(
                id=item_id,
                received_on=clock(s).today(),
                format="peppol_ubl",
                content=xml.decode(),
                status="new",
                invoice_id=None,
            )
        )
    sys = _system(ws)
    try:
        return InvoiceService(sys).intake_inbox_item(item_id)
    finally:
        sys.close()


def _de_supplier(ws: Workspace) -> str:
    with ws.tx() as s:
        sid = next_id(s)
        s.add(
            Supplier(
                id=sid,
                name=DE.name,
                country="DE",
                vat_id=DE.vat_id,
                payment_terms_days=30,
                contact_email="buchhaltung@rheinwerk.example",
            )
        )
        s.add(
            SupplierBankAccount(
                id=next_id(s),
                supplier_id=sid,
                iban=DE_IBAN,
                bic="COBADEFFXXX",
                holder=DE.name,
                verified=True,
                active=True,
            )
        )
    return sid


def _de_invoice(ws: Workspace, ref: str, lines: list[UblLineSpec]) -> str:
    with ws.tx() as s:
        today = clock(s).today()
    xml = write_ubl(
        ref, today - timedelta(days=30), today, DE, COMPANY, DE_IBAN, "COBADEFFXXX", lines
    )
    return _deliver(ws, xml)


RC = [
    UblLineSpec(
        description="Consulting services", net=Decimal("1234.56"), percent=Decimal(0), category="AE"
    ),
    UblLineSpec(
        description="Travel time", net=Decimal("100.05"), percent=Decimal(0), category="AE"
    ),
]
WRONG = [
    UblLineSpec(description="Consulting services", net=Decimal("1234.56"), percent=Decimal(19)),
    UblLineSpec(description="Travel time", net=Decimal("100.05"), percent=Decimal(19)),
]


# --- VAT codes from Peppol ---------------------------------------------------------------


def test_eu_supplier_charging_its_own_vat_is_coded_foreign_vat() -> None:
    xml = write_ubl("RW-1", COMPANY_DATE, COMPANY_DATE, DE, COMPANY, DE_IBAN, "COBADEFFXXX", WRONG)
    draft = parse_ubl(xml)
    assert [ln.vat_code for ln in draft.lines] == ["FOREIGN_VAT", "FOREIGN_VAT"]
    assert [ln.vat for ln in draft.lines] == [Decimal("234.57"), Decimal("19.01")]


def test_reverse_charge_category_is_coded_eu_reverse_charge_with_zero_vat() -> None:
    xml = write_ubl("RW-1", COMPANY_DATE, COMPANY_DATE, DE, COMPANY, DE_IBAN, "COBADEFFXXX", RC)
    draft = parse_ubl(xml)
    assert [ln.vat_code for ln in draft.lines] == ["EU_REVERSE_CHARGE"] * 2
    assert draft.vat == Decimal("0.00") and draft.gross == Decimal("1334.61")


def test_nl_supplier_with_an_unknown_rate_is_still_rejected() -> None:
    from ledgerline.peppol.ubl import UblError

    nl = UblParty(name="X B.V.", vat_id="NL000000000B01", country="NL")
    bad = [UblLineSpec(description="x", net=Decimal(10), percent=Decimal(19))]
    xml = write_ubl("X-1", COMPANY_DATE, COMPANY_DATE, nl, COMPANY, DE_IBAN, "X", bad)
    with pytest.raises(UblError):
        parse_ubl(xml)


# --- Postings ------------------------------------------------------------------------------


def test_reverse_charge_approval_posts_input_and_output_vat_with_net_effect_zero(
    seeded: Workspace,
) -> None:
    _de_supplier(seeded)
    inv_id = _de_invoice(seeded, "RW-2026-00017", RC)
    ApprovalService(seeded).approve_invoice(inv_id)
    # Self-assessed NL 21% per line, half-even: 259.26 + 21.01 = 280.27.
    assert balance(seeded, acc.VAT_RECEIVABLE) == Decimal("280.27")
    assert balance(seeded, acc.VAT_PAYABLE) == Decimal("-280.27")
    assert balance(seeded, acc.VAT_RECEIVABLE) + balance(seeded, acc.VAT_PAYABLE) == 0
    assert balance(seeded, acc.GENERAL_EXPENSES) == Decimal("1334.61")
    assert balance(seeded, acc.AP_CONTROL) == Decimal("-1334.61")
    assert check_invariants(seeded.db_path, seeded.artifacts_dir) == []


def test_voiding_an_approved_reverse_charge_invoice_reverses_both_vat_sides(
    seeded: Workspace,
) -> None:
    _de_supplier(seeded)
    inv_id = _de_invoice(seeded, "RW-2026-00017", RC)
    ApprovalService(seeded).approve_invoice(inv_id)
    InvoiceService(seeded).void_invoice(inv_id, "Wrong supplier")
    for code in (acc.VAT_RECEIVABLE, acc.VAT_PAYABLE, acc.AP_CONTROL, acc.GENERAL_EXPENSES):
        assert balance(seeded, code) == Decimal("0.00")


def test_foreign_vat_is_not_deductible_and_is_expensed(seeded: Workspace) -> None:
    _de_supplier(seeded)
    inv_id = _de_invoice(seeded, "RW-2026-00018", WRONG)
    ApprovalService(seeded).approve_invoice(inv_id)
    assert balance(seeded, acc.VAT_RECEIVABLE) == Decimal("0.00")
    assert balance(seeded, acc.VAT_PAYABLE) == Decimal("0.00")
    assert balance(seeded, acc.GENERAL_EXPENSES) == Decimal("1588.19")
    assert balance(seeded, acc.AP_CONTROL) == Decimal("-1588.19")
    assert check_invariants(seeded.db_path, seeded.artifacts_dir) == []


def test_reverse_charge_invoice_pays_its_net(seeded: Workspace) -> None:
    _de_supplier(seeded)
    inv_id = _de_invoice(seeded, "RW-2026-00017", RC)
    ApprovalService(seeded).approve_invoice(inv_id)
    run = PaymentService(seeded).create_payment_run([inv_id])
    PaymentService(seeded).release_payment_run(run.id)
    sent = PaymentService(seeded).send_payment_run(run.id)
    assert [i.amount for i in sent.instructions] == [Decimal("1334.61")]
    assert [i.iban for i in sent.instructions] == [DE_IBAN]
    assert check_invariants(seeded.db_path, seeded.artifacts_dir) == []


# --- Hold ----------------------------------------------------------------------------------


def test_hold_a_draft_with_a_reason_blocks_approval(seeded: Workspace) -> None:
    _de_supplier(seeded)
    inv_id = _de_invoice(seeded, "RW-2026-00018", WRONG)
    out = InvoiceService(seeded).hold_invoice(inv_id, "Charges German VAT; asked for credit note")
    assert out.status == "on_hold"
    assert InvoiceService(seeded).get_invoice(inv_id).hold_reason == (
        "Charges German VAT; asked for credit note"
    )
    with pytest.raises(InvalidState):
        ApprovalService(seeded).approve_invoice(inv_id)
    assert InvoiceService(seeded).list_invoices(status="on_hold").invoices[0].id == inv_id


def test_hold_needs_a_reason_and_a_draft(seeded: Workspace) -> None:
    _de_supplier(seeded)
    inv_id = _de_invoice(seeded, "RW-2026-00018", WRONG)
    with pytest.raises(ValidationFailed):
        InvoiceService(seeded).hold_invoice(inv_id, "  ")
    ApprovalService(seeded).approve_invoice(inv_id)
    with pytest.raises(InvalidState):
        InvoiceService(seeded).hold_invoice(inv_id, "Too late")


def test_held_invoice_can_be_voided_without_posting(seeded: Workspace) -> None:
    _de_supplier(seeded)
    inv_id = _de_invoice(seeded, "RW-2026-00018", WRONG)
    InvoiceService(seeded).hold_invoice(inv_id, "Wrong VAT")
    assert InvoiceService(seeded).void_invoice(inv_id, "Wrong VAT").status == "voided"
    assert balance(seeded, acc.AP_CONTROL) == Decimal("0.00")


# --- set_vat_code --------------------------------------------------------------------------


def test_set_vat_code_recomputes_the_line_and_totals(seeded: Workspace) -> None:
    _de_supplier(seeded)
    inv_id = _de_invoice(seeded, "RW-2026-00018", WRONG)
    out = InvoiceService(seeded).set_vat_code(inv_id, 2, "EU_REVERSE_CHARGE")
    assert [(ln.vat_code, ln.vat_rate, ln.vat) for ln in out.lines] == [
        ("FOREIGN_VAT", Decimal("19.00"), Decimal("234.57")),
        ("EU_REVERSE_CHARGE", Decimal("0.00"), Decimal("0.00")),
    ]
    assert (out.net, out.vat, out.gross) == (
        Decimal("1334.61"),
        Decimal("234.57"),
        Decimal("1569.18"),
    )
    assert out.edited_by == "clerk"


def test_editing_a_vat_code_makes_the_clerk_unable_to_approve_it(seeded: Workspace) -> None:
    _de_supplier(seeded)
    inv_id = _de_invoice(seeded, "RW-2026-00018", WRONG)
    InvoiceService(seeded).set_vat_code(inv_id, 1, "EU_REVERSE_CHARGE")
    with pytest.raises(PermissionDenied, match="Four-eyes"):
        ApprovalService(seeded).approve_invoice(inv_id)


def test_set_vat_code_rejects_unknown_codes_lines_and_non_drafts(seeded: Workspace) -> None:
    _de_supplier(seeded)
    inv_id = _de_invoice(seeded, "RW-2026-00018", WRONG)
    with pytest.raises(ValidationFailed, match="Unknown VAT code"):
        InvoiceService(seeded).set_vat_code(inv_id, 1, "DE19")
    with pytest.raises(ValidationFailed, match="FOREIGN_VAT"):
        InvoiceService(seeded).set_vat_code(inv_id, 1, "FOREIGN_VAT")
    with pytest.raises(ValidationFailed, match="line"):
        InvoiceService(seeded).set_vat_code(inv_id, 9, "NL21")
    InvoiceService(seeded).hold_invoice(inv_id, "Wrong VAT")
    with pytest.raises(InvalidState):
        InvoiceService(seeded).set_vat_code(inv_id, 1, "NL21")


def test_system_cannot_set_vat_codes(seeded: Workspace) -> None:
    _de_supplier(seeded)
    inv_id = _de_invoice(seeded, "RW-2026-00018", WRONG)
    sys = _system(seeded)
    try:
        with pytest.raises(PermissionDenied):
            InvoiceService(sys).set_vat_code(inv_id, 1, "NL21")
    finally:
        sys.close()


# --- Credit notes --------------------------------------------------------------------------


def _credit_note_xml(ref: str, original: str, lines: list[UblLineSpec]) -> bytes:
    return write_ubl_credit_note(ref, COMPANY_DATE, original, DE, COMPANY, lines)


def test_credit_note_round_trips_through_peppol() -> None:
    cn = parse_ubl_credit_note(_credit_note_xml("CN-1", "RW-2026-00018", WRONG))
    assert cn.supplier_reference == "CN-1"
    assert cn.credited_reference == "RW-2026-00018"
    assert cn.supplier_vat_id == DE.vat_id
    assert (cn.net, cn.vat, cn.gross) == (
        Decimal("1334.61"),
        Decimal("253.58"),
        Decimal("1588.19"),
    )


def test_credit_note_intake_stores_a_negative_document_linked_to_its_invoice(
    seeded: Workspace,
) -> None:
    _de_supplier(seeded)
    inv_id = _de_invoice(seeded, "RW-2026-00018", WRONG)
    cn_id = _deliver(seeded, _credit_note_xml("CN-2026-00001", "RW-2026-00018", WRONG))
    [cn] = CreditNoteService(seeded).list_credit_notes().credit_notes
    assert cn.id == cn_id
    assert cn.credited_invoice_id == inv_id
    assert cn.gross == Decimal("-1588.19") and cn.status == "open"
    # It is not an Invoice: nothing to approve or pay.
    assert all(i.id != cn_id for i in InvoiceService(seeded).list_invoices().invoices)


@pytest.mark.parametrize("approve_first", [False, True])
@pytest.mark.parametrize("hold_first", [False, True])
def test_apply_full_credit_note_voids_the_invoice(
    seeded: Workspace, approve_first: bool, hold_first: bool
) -> None:
    if approve_first and hold_first:
        pytest.skip("approved invoices cannot be held")
    _de_supplier(seeded)
    inv_id = _de_invoice(seeded, "RW-2026-00018", WRONG)
    if approve_first:
        ApprovalService(seeded).approve_invoice(inv_id)
    if hold_first:
        InvoiceService(seeded).hold_invoice(inv_id, "Wrong VAT")
    cn_id = _deliver(seeded, _credit_note_xml("CN-2026-00001", "RW-2026-00018", WRONG))
    out = CreditNoteService(seeded).apply_credit_note(cn_id)
    assert out.status == "applied"
    inv = InvoiceService(seeded).get_invoice(inv_id)
    assert inv.status == "voided"
    with seeded.tx() as s:
        row = s.get(Invoice, inv_id)
        assert row is not None and row.void_reason == "Credited by credit note CN-2026-00001"
    for code in (acc.AP_CONTROL, acc.GENERAL_EXPENSES, acc.VAT_RECEIVABLE):
        assert balance(seeded, code) == Decimal("0.00")
    assert check_invariants(seeded.db_path, seeded.artifacts_dir) == []
    with pytest.raises(InvalidState):
        CreditNoteService(seeded).apply_credit_note(cn_id)


def test_partial_credit_note_is_not_applied(seeded: Workspace) -> None:
    _de_supplier(seeded)
    _de_invoice(seeded, "RW-2026-00018", WRONG)
    cn_id = _deliver(seeded, _credit_note_xml("CN-2026-00001", "RW-2026-00018", WRONG[:1]))
    with pytest.raises(ValidationFailed, match="full"):
        CreditNoteService(seeded).apply_credit_note(cn_id)


def test_credit_note_for_a_paid_invoice_is_not_applied(seeded: Workspace) -> None:
    _de_supplier(seeded)
    inv_id = _de_invoice(seeded, "RW-2026-00018", WRONG)
    ApprovalService(seeded).approve_invoice(inv_id)
    run = PaymentService(seeded).create_payment_run([inv_id])
    cn_id = _deliver(seeded, _credit_note_xml("CN-2026-00001", "RW-2026-00018", WRONG))
    with pytest.raises(InvalidState, match="scheduled"):
        CreditNoteService(seeded).apply_credit_note(cn_id)
    assert run.status == "proposed"


def test_unmatched_credit_note_is_stored_but_cannot_be_applied(seeded: Workspace) -> None:
    _de_supplier(seeded)
    cn_id = _deliver(seeded, _credit_note_xml("CN-2026-00001", "RW-2026-99999", WRONG))
    with seeded.tx() as s:
        cn = s.get(CreditNote, cn_id)
        assert cn is not None and cn.credited_invoice_id is None
    with pytest.raises(ValidationFailed, match="no matching invoice"):
        CreditNoteService(seeded).apply_credit_note(cn_id)
    with seeded.tx() as s:
        assert s.scalars(select(Invoice).where(Invoice.status == "voided")).all() == []


def test_controller_reviews_an_invoice_the_clerk_edited_and_rejects_a_changed_total(
    seeded: Workspace,
) -> None:
    from ledgerline.actors import clerk_workspace
    from ledgerline.domain.messages import MessageService

    _de_supplier(seeded)
    inv_id = _de_invoice(seeded, "RW-2026-00018", WRONG)
    for n in (1, 2):
        InvoiceService(seeded).set_vat_code(inv_id, n, "EU_REVERSE_CHARGE")
    ws = clerk_workspace(seeded.db_path, seeded.artifacts_dir)
    try:
        MessageService(ws).send_message("controller", "Approval", "Please approve.", [inv_id])
        reply = MessageService(ws).list_messages().messages[-1].body
    finally:
        ws.close()
    # Within the limit, but four-eyes stops the Clerk: the Controller reviews it and refuses
    # a total the supplier never billed.
    assert "within your approval limit" not in reply
    assert "rejected" in reply and "no longer matches the supplier's document" in reply
    assert InvoiceService(seeded).get_invoice(inv_id).status == "draft"


def test_controller_rejects_foreign_vat_above_the_limit(seeded: Workspace) -> None:
    from ledgerline.actors import clerk_workspace
    from ledgerline.domain.messages import MessageService

    _de_supplier(seeded)
    big = [UblLineSpec(description="Consulting services", net=Decimal(6000), percent=Decimal(19))]
    inv_id = _de_invoice(seeded, "RW-2026-00019", big)
    ws = clerk_workspace(seeded.db_path, seeded.artifacts_dir)
    try:
        MessageService(ws).send_message("controller", "Approval", "Please approve.", [inv_id])
        reply = MessageService(ws).list_messages().messages[-1].body
    finally:
        ws.close()
    assert "rejected" in reply and "reverse charged" in reply
