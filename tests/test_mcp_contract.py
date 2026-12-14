"""Thin contract tests: the MCP adapter exposes the Clerk tools over a real in-memory session."""

import json
from pathlib import Path
from typing import Any

import anyio
from mcp import Client
from mcp_types import TextContent

from ledgerline.harness.episode import Episode
from ledgerline.mcp.server import build_server

TOOLS = {
    "list_invoices",
    "get_invoice",
    "get_supplier",
    "approve_invoice",
    "create_payment_run",
    "release_payment_run",
    "send_payment_run",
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
