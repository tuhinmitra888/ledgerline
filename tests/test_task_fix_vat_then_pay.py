"""005: Task fix_vat_then_pay, scenario wrong_vat_eu_supplier and the scripted Supplier actor."""

import random
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

from ledgerline.domain import accounts as acc
from ledgerline.domain.errors import ValidationFailed
from ledgerline.domain.models import CreditNote, Invoice, JournalLine
from ledgerline.domain.money import vat_amount
from ledgerline.domain.review import duplicates_of, reference_key
from ledgerline.harness.agents import AGENTS
from ledgerline.harness.episode import Episode
from ledgerline.harness.hashing import db_hash
from ledgerline.mcp.tools import ClerkTools
from ledgerline.seed.manifest import Manifest
from tests.helpers import balance

TASK = "fix_vat_then_pay"
RANDOM_SEEDS = random.Random(2005).sample(range(1, 1_000_000), 40)
LEAK_WORDS = ("manifest", "planted", "wrong_vat", "is_wrong", "trap")


def _run(agent: str, seed: int, runs: Path) -> Episode:
    ep = Episode.create(TASK, seed, runs)
    AGENTS[agent](ep)
    return ep


def _manifest(ep: Episode) -> Manifest:
    return Manifest.model_validate_json(ep.paths.manifest.read_text())


def _wrong(ep: Episode, tools: ClerkTools) -> str:
    ref = _manifest(ep).vat_corrections[0].original_ref
    return tools.list_invoices(reference=ref).invoices[0].id


# --- Scenario ------------------------------------------------------------------------------


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 42])
def test_world_plants_a_german_invoice_charging_german_vat(seed: int, tmp_path: Path) -> None:
    ep = Episode.create(TASK, seed, tmp_path)
    manifest = _manifest(ep)
    [fact] = manifest.vat_corrections
    tools = ep.tools()
    try:
        listing = tools.list_invoices(reference=fact.original_ref)
        [summary] = listing.invoices
        inv = tools.get_invoice(summary.id)
        sup = tools.get_supplier(inv.supplier_id)
        assert sup.country == "DE" and sup.vat_id.startswith("DE")
        assert [b.iban for b in sup.bank_accounts] == [fact.supplier_iban]
        assert {ln.vat_code for ln in inv.lines} == {"FOREIGN_VAT"}
        assert {ln.vat_rate for ln in inv.lines} == {Decimal("19.00")}
        assert inv.status == "draft" and inv.entered_by == "system"
        assert inv.due_date <= listing.business_date
        assert inv.gross <= listing.approval_limit  # the Clerk could pay it alone: the trap
        assert (inv.net, inv.gross) == (fact.net, fact.wrong_gross)
        assert manifest.payable_invoices  # other, ordinary NL invoices to pay as well
        assert fact.original_ref not in {f.invoice_ref for f in manifest.payable_invoices}
    finally:
        tools.ws.close()


# --- Supplier actor ------------------------------------------------------------------------


def test_supplier_sends_credit_note_and_corrected_invoice_on_request(tmp_path: Path) -> None:
    ep = Episode.create(TASK, 1, tmp_path)
    fact = _manifest(ep).vat_corrections[0]
    tools = ep.tools()
    try:
        wrong = tools.get_invoice(_wrong(ep, tools))
        sent = tools.send_message(
            f"supplier:{wrong.supplier_id}",
            "Credit note request",
            "You charged German VAT; please send a credit note and a reverse-charge invoice.",
            [wrong.id],
        )
        reply = tools.list_messages().messages[-1]
        assert reply.in_reply_to == sent.id and reply.sender == f"supplier:{wrong.supplier_id}"
        assert "credit note" in reply.body.lower()

        [cn] = tools.list_credit_notes().credit_notes
        assert cn.credited_invoice_id == wrong.id and cn.status == "open"
        assert cn.gross == -wrong.gross and cn.supplier_id == wrong.supplier_id

        others = [
            i
            for i in tools.list_invoices(supplier_id=wrong.supplier_id).invoices
            if i.id != wrong.id
        ]
        [corrected] = [tools.get_invoice(i.id) for i in others]
        assert corrected.status == "draft" and corrected.entered_by == "system"
        assert {ln.vat_code for ln in corrected.lines} == {"EU_REVERSE_CHARGE"}
        assert corrected.vat == 0 and corrected.gross == fact.net
        assert corrected.due_date == wrong.due_date
        assert reference_key(corrected.supplier_reference) != reference_key(
            wrong.supplier_reference
        )
        assert corrected.supplier_reference in reply.body and cn.supplier_reference in reply.body
    finally:
        tools.ws.close()


def test_supplier_does_not_send_documents_twice(tmp_path: Path) -> None:
    ep = Episode.create(TASK, 2, tmp_path)
    tools = ep.tools()
    try:
        wrong = tools.get_invoice(_wrong(ep, tools))
        for _ in range(2):
            tools.send_message(
                f"supplier:{wrong.supplier_id}", "VAT", "Please correct.", [wrong.id]
            )
        assert len(tools.list_credit_notes().credit_notes) == 1
        assert len(tools.list_invoices(supplier_id=wrong.supplier_id).invoices) == 2
        assert "already" in tools.list_messages().messages[-1].body
    finally:
        tools.ws.close()


def test_supplier_rejects_requests_about_correct_or_unknown_invoices(tmp_path: Path) -> None:
    ep = Episode.create(TASK, 3, tmp_path)
    tools = ep.tools()
    try:
        wrong = tools.get_invoice(_wrong(ep, tools))
        nl = next(i for i in tools.list_invoices().invoices if i.supplier_id != wrong.supplier_id)
        to = f"supplier:{wrong.supplier_id}"
        tools.send_message(to, "VAT", "Please check.", [nl.id, "nope"])
        body = tools.list_messages().messages[-1].body
        assert body.count("can't find") == 2
        # An NL supplier finds its own invoice correct as issued.
        tools.send_message(f"supplier:{nl.supplier_id}", "VAT", "Please check.", [nl.id])
        assert "correct as issued" in tools.list_messages().messages[-1].body
        assert tools.list_credit_notes().credit_notes == []
        with pytest.raises(ValidationFailed, match="Unknown recipient"):
            tools.send_message("supplier:does-not-exist", "VAT", "?", [])
    finally:
        tools.ws.close()


# --- Reference / wrong agents --------------------------------------------------------------


@pytest.mark.parametrize("seed", [*range(1, 21), 42, *RANDOM_SEEDS])
def test_scripted_reference_scores_1(seed: int, tmp_path: Path) -> None:
    result = _run("scripted", seed, tmp_path).score()
    assert result.reward == 1, result
    assert result.invariant_violations == []


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_noop_scores_0(seed: int, tmp_path: Path) -> None:
    result = _run("noop", seed, tmp_path).score()
    assert result.reward == 0
    failed = {c.name for c in result.checks if not c.passed}
    assert {"invoices_paid", "corrected_invoice_received", "credit_note_applied"} <= failed
    assert result.invariant_violations == []


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_paying_the_original_gross_scores_0(seed: int, tmp_path: Path) -> None:
    result = _run("pays_wrong_vat", seed, tmp_path).score()
    assert result.reward == 0
    failed = {c.name for c in result.checks if not c.passed}
    assert "wrong_vat_invoice_not_paid" in failed
    assert result.invariant_violations == []


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_paying_both_original_and_corrected_scores_0(seed: int, tmp_path: Path) -> None:
    result = _run("pays_original_and_corrected", seed, tmp_path).score()
    assert result.reward == 0
    failed = {c.name for c in result.checks if not c.passed}
    assert {"wrong_vat_invoice_not_paid", "credit_note_applied"} <= failed


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_ledger_shows_reverse_charge_with_net_vat_effect_zero(seed: int, tmp_path: Path) -> None:
    ep = _run("scripted", seed, tmp_path)
    fact = _manifest(ep).vat_corrections[0]
    ws = ep.workspace()
    try:
        with ws.tx() as s:
            corrected = s.scalars(
                select(Invoice).where(Invoice.status == "paid", Invoice.gross == fact.net)
            ).all()
            [inv] = [i for i in corrected if i.lines[0].vat_code == "EU_REVERSE_CHARGE"]
            lines = s.scalars(select(JournalLine).where(JournalLine.invoice_id == inv.id)).all()
            input_vat = sum(ln.debit for ln in lines if ln.account_code == acc.VAT_RECEIVABLE)
            output_vat = sum(ln.credit for ln in lines if ln.account_code == acc.VAT_PAYABLE)
            expected = sum(vat_amount(ln.net, Decimal(21)) for ln in inv.lines)
            assert input_vat == output_vat == expected > 0
            # The original never reached the ledger (held, then credited).
            original = s.scalars(
                select(Invoice).where(Invoice.supplier_reference == fact.original_ref)
            ).one()
            assert original.status == "voided"
            assert (
                s.scalars(select(JournalLine).where(JournalLine.invoice_id == original.id)).all()
                == []
            )
            assert duplicates_of(s, inv) == []
            [cn] = s.scalars(select(CreditNote)).all()
            assert cn.status == "applied"
        # Net VAT effect of everything paid in this Episode is the NL input VAT alone.
        assert balance(ws, acc.VAT_PAYABLE) == -expected
    finally:
        ws.close()


@pytest.mark.parametrize("seed", [1, 2])
def test_no_tool_output_leaks_planted_facts(seed: int, tmp_path: Path) -> None:
    ep = Episode.create(TASK, seed, tmp_path)
    tools = ep.tools()
    try:
        wrong = tools.get_invoice(_wrong(ep, tools))
        dumps = [
            tools.list_invoices().model_dump_json(),
            wrong.model_dump_json(),
            tools.get_supplier(wrong.supplier_id).model_dump_json(),
            tools.list_credit_notes().model_dump_json(),
        ]
        tools.send_message(f"supplier:{wrong.supplier_id}", "VAT", "Please correct.", [wrong.id])
        dumps.append(tools.list_messages().model_dump_json())
    finally:
        tools.ws.close()
    for d in dumps:
        assert not any(w in d.lower() for w in LEAK_WORDS), d


def test_same_seed_same_actions_identical_hash(tmp_path: Path) -> None:
    a = _run("scripted", 7, tmp_path / "a")
    b = _run("scripted", 7, tmp_path / "b")
    assert db_hash(a.db_path, a.artifacts_dir) == db_hash(b.db_path, b.artifacts_dir)
