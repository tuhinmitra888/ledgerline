"""Scripted Supplier actor: answers Messages sent to `supplier:<supplier_id>` on the same
Business date. Deterministic: its replies and documents come from the domain's supplier-request
rules, never from an LLM. New Peppol documents are taken in by the system (the Peppol access
point), so they appear as drafts entered by `system`."""

from ledgerline.domain.messages import MessageService
from ledgerline.domain.permissions import SUPPLIER, SYSTEM_ACTOR, Actor
from ledgerline.domain.services import InvoiceService
from ledgerline.domain.supplier_requests import ADDRESS_PREFIX, SupplierRequestService
from ledgerline.domain.workspace import Workspace

PREFIX = ADDRESS_PREFIX.rstrip(":")


def respond(sender_ws: Workspace, message_id: str) -> None:
    request = MessageService(sender_ws).get_message(message_id)
    ws = Workspace(sender_ws.db_path, sender_ws.artifacts_dir, Actor(request.recipient, SUPPLIER))
    system = Workspace(sender_ws.db_path, sender_ws.artifacts_dir, SYSTEM_ACTOR)
    try:
        body, items = SupplierRequestService(ws).answer(request.refs)
        for item_id in items:
            InvoiceService(system).intake_inbox_item(item_id)
        MessageService(ws).reply(message_id, body)
    finally:
        ws.close()
        system.close()
