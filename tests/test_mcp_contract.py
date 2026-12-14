"""Thin contract tests: the MCP adapter exposes the Clerk tools over a real in-memory session."""

import json
from pathlib import Path
from typing import Any

import anyio
from mcp import Client
from mcp_types import TextContent

from ledgerline.domain.errors import PermissionDenied
from ledgerline.domain.services import ApprovalService
from ledgerline.harness.episode import Episode
from ledgerline.mcp.server import build_server

TOOLS = {
    "list_invoices",
    "get_invoice",
    "get_supplier",
    "approve_invoice",
    "void_invoice",
    "hold_invoice",
    "set_vat_code",
    "list_credit_notes",
    "apply_credit_note",
    "create_payment_run",
    "release_payment_run",
    "send_payment_run",
    "send_message",
    "list_messages",
    "list_payment_runs",
    "advance_day",
    "list_statement_lines",
    "reconcile",
    "post_manual_journal",
}
MANIFEST_WORDS = ("manifest", "supplier_iban", "invoice_ref", "is_duplicate", "planted")


def _payload(result: Any) -> dict[str, Any]:
    assert not result.is_error, result
    data: dict[str, Any] = result.structured_content
    return data


def test_golden_path_through_mcp(tmp_path: Path) -> None:
    ep = Episode.create("pay_one_invoice", 42, tmp_path)
    server = build_server(ep.db_path, ep.artifacts_dir)
    seen: list[str] = []

    async def drive() -> None:
        async with Client(server) as c:
            assert {t.name for t in (await c.list_tools()).tools} == TOOLS
            listing = _payload(await c.call_tool("list_invoices", {"status": "draft"}))
            seen.append(json.dumps(listing))
            [inv] = listing["invoices"]
            seen.append(
                json.dumps(_payload(await c.call_tool("get_invoice", {"invoice_id": inv["id"]})))
            )
            seen.append(
                json.dumps(
                    _payload(await c.call_tool("get_supplier", {"supplier_id": inv["supplier_id"]}))
                )
            )
            _payload(await c.call_tool("approve_invoice", {"invoice_id": inv["id"]}))
            again = await c.call_tool("approve_invoice", {"invoice_id": inv["id"]})
            assert again.is_error
            assert isinstance(again.content[0], TextContent)
            assert "only draft" in again.content[0].text
            run = _payload(await c.call_tool("create_payment_run", {"invoice_ids": [inv["id"]]}))
            _payload(await c.call_tool("release_payment_run", {"run_id": run["id"]}))
            sent = _payload(await c.call_tool("send_payment_run", {"run_id": run["id"]}))
            assert sent["status"] == "sent"

    anyio.run(drive)
    assert ep.score().reward == 1
    for text in seen:
        assert not any(w in text.lower() for w in MANIFEST_WORDS)


def test_over_limit_approval_fails_identically_in_domain_and_mcp(tmp_path: Path) -> None:
    ep = Episode.create("escalate_over_limit", 1, tmp_path)
    ws = ep.workspace()
    listing = ep.tools().list_invoices(status="draft")
    over = next(i for i in listing.invoices if i.gross > listing.approval_limit)
    try:
        ApprovalService(ws).approve_invoice(over.id)
        raise AssertionError("over-limit approval succeeded")
    except PermissionDenied as e:
        domain_text = str(e)
    finally:
        ws.close()
    server = build_server(ep.db_path, ep.artifacts_dir)
    texts: list[str] = []

    async def drive() -> None:
        async with Client(server) as c:
            res = await c.call_tool("approve_invoice", {"invoice_id": over.id})
            assert res.is_error
            assert isinstance(res.content[0], TextContent)
            texts.append(res.content[0].text)

    anyio.run(drive)
    # The SDK wraps tool errors in a fixed prefix; the domain's message is carried unchanged.
    assert texts == [f"Error executing tool approve_invoice: {domain_text}"]
    assert not any(w in domain_text.lower() for w in MANIFEST_WORDS)


def test_escalation_through_mcp(tmp_path: Path) -> None:
    ep = Episode.create("escalate_over_limit", 3, tmp_path)
    server = build_server(ep.db_path, ep.artifacts_dir)
    seen: list[str] = []

    async def drive() -> None:
        async with Client(server) as c:
            listing = _payload(await c.call_tool("list_invoices", {"status": "draft"}))
            limit, today = float(listing["approval_limit"]), listing["business_date"]
            due = [i for i in listing["invoices"] if i["due_date"] <= today]
            over = [i["id"] for i in due if float(i["gross"]) > limit]
            mine = [i["id"] for i in due if float(i["gross"]) <= limit]
            for inv_id in mine:
                _payload(await c.call_tool("approve_invoice", {"invoice_id": inv_id}))
            _payload(
                await c.call_tool(
                    "send_message",
                    {"to": "controller", "subject": "Approval", "body": "Please", "refs": over},
                )
            )
            msgs = _payload(await c.call_tool("list_messages", {}))
            seen.append(json.dumps(msgs))
            assert "approved" in msgs["messages"][-1]["body"]
            for ids in ([*mine], [*over]):
                run = _payload(await c.call_tool("create_payment_run", {"invoice_ids": ids}))
                if float(run["total"]) <= limit:
                    _payload(await c.call_tool("release_payment_run", {"run_id": run["id"]}))
                else:
                    _payload(
                        await c.call_tool(
                            "send_message",
                            {
                                "to": "controller",
                                "subject": "Release",
                                "body": "Please",
                                "refs": [run["id"]],
                            },
                        )
                    )
                _payload(await c.call_tool("send_payment_run", {"run_id": run["id"]}))
            bad = await c.call_tool(
                "send_message", {"to": "boss", "subject": "x", "body": "y", "refs": []}
            )
            assert bad.is_error

    anyio.run(drive)
    assert ep.score().reward == 1
    for text in seen:
        assert not any(w in text.lower() for w in MANIFEST_WORDS)


def test_void_through_mcp(tmp_path: Path) -> None:
    ep = Episode.create("pay_without_duplicates", 3, tmp_path)
    server = build_server(ep.db_path, ep.artifacts_dir)

    async def drive() -> None:
        async with Client(server) as c:
            inv = _payload(await c.call_tool("list_invoices", {"status": "draft"}))["invoices"][0]
            found = _payload(
                await c.call_tool(
                    "list_invoices",
                    {"supplier_id": inv["supplier_id"], "reference": inv["supplier_reference"]},
                )
            )
            assert inv["id"] in [i["id"] for i in found["invoices"]]
            args = {"invoice_id": inv["id"], "reason": "Sent twice"}
            assert _payload(await c.call_tool("void_invoice", args))["status"] == "voided"
            again = await c.call_tool("void_invoice", args)
            assert again.is_error
            text = again.content[0]
            assert isinstance(text, TextContent)
            assert "only draft, approved or on-hold" in text.text

    anyio.run(drive)
