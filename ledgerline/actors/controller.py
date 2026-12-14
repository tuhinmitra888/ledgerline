"""Scripted Controller: answers Approval requests on the same Business date. Deterministic:
its decisions come from the domain's approval-request rules, never from an LLM."""

from ledgerline.domain.approval_requests import ApprovalRequestService
from ledgerline.domain.messages import MessageService
from ledgerline.domain.permissions import CONTROLLER_ACTOR
from ledgerline.domain.workspace import Workspace

ADDRESS = "controller"


def respond(sender_ws: Workspace, message_id: str) -> None:
    ws = Workspace(sender_ws.db_path, sender_ws.artifacts_dir, CONTROLLER_ACTOR)
    try:
        request = MessageService(ws).get_message(message_id)
        body = ApprovalRequestService(ws).answer(request.refs, request.sender)
        MessageService(ws).reply(message_id, body)
    finally:
        ws.close()
