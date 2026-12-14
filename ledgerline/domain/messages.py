"""Messages between the acting user and scripted colleagues or Suppliers.

Sending commits the Message, then hands it to the recipient's Responder (registered on the
Workspace), which answers with a reply on the same Business date.
"""

import json

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .errors import NotFound, ValidationFailed
from .models import Message, Supplier
from .views import MessageList, MessageView
from .workspace import Responder, Workspace, clock, next_id

MAX_SUBJECT = 140
MAX_BODY = 2000
MAX_REFS = 20
MAX_REF = 64


def _view(m: Message) -> MessageView:
    return MessageView(
        id=m.id,
        business_date=m.business_date,
        sender=m.sender,
        recipient=m.recipient,
        subject=m.subject,
        body=m.body,
        refs=json.loads(m.refs),
        in_reply_to=m.in_reply_to,
    )


def _add(
    s: Session,
    sender: str,
    recipient: str,
    subject: str,
    body: str,
    refs: list[str],
    in_reply_to: str | None = None,
) -> Message:
    seq = (s.scalar(select(func.max(Message.seq))) or 0) + 1
    m = Message(
        id=next_id(s),
        seq=seq,
        business_date=clock(s).today(),
        sender=sender,
        recipient=recipient,
        subject=subject,
        body=body,
        refs=json.dumps(refs),
        in_reply_to=in_reply_to,
    )
    s.add(m)
    return m


class MessageService:
    def __init__(self, ws: Workspace) -> None:
        self.ws = ws

    def send_message(self, to: str, subject: str, body: str, refs: list[str]) -> MessageView:
        responder = self._responder(to)
        if not subject.strip() or len(subject) > MAX_SUBJECT:
            raise ValidationFailed(f"Subject must be 1-{MAX_SUBJECT} characters.")
        if len(body) > MAX_BODY:
            raise ValidationFailed(f"Body must be at most {MAX_BODY} characters.")
        if len(refs) > MAX_REFS or any(not r or len(r) > MAX_REF for r in refs):
            raise ValidationFailed(f"Give at most {MAX_REFS} refs of 1-{MAX_REF} characters.")
        with self.ws.tx() as s:
            view = _view(_add(s, self.ws.actor.user_id, to, subject, body, list(refs)))
        responder(self.ws, view.id)
        return view

    def _responder(self, to: str) -> Responder:
        """A fixed address ('controller') or a prefixed one ('supplier:<supplier_id>')."""
        prefix, sep, rest = to.partition(":")
        responder = self.ws.recipients.get(prefix if sep else to)
        if responder is not None and sep:
            with self.ws.tx() as s:
                if prefix != "supplier" or s.get(Supplier, rest) is None:
                    responder = None
        if responder is None:
            known = ", ".join(
                f"{k}:<{k}_id>" if k == "supplier" else k for k in sorted(self.ws.recipients)
            )
            raise ValidationFailed(f"Unknown recipient. Use one of: {known or 'none'}.")
        return responder

    def get_message(self, message_id: str) -> MessageView:
        """A Message sent to or by the acting user."""
        me = self.ws.actor.user_id
        with self.ws.tx() as s:
            m = s.get(Message, message_id)
            if m is None or me not in (m.sender, m.recipient):
                raise NotFound("Message not found.")
            return _view(m)

    def reply(self, message_id: str, body: str) -> MessageView:
        """Answer a Message sent to the acting user (used by scripted actors)."""
        original = self.get_message(message_id)
        if original.recipient != self.ws.actor.user_id:
            raise NotFound("Message not found.")
        with self.ws.tx() as s:
            m = _add(
                s,
                self.ws.actor.user_id,
                original.sender,
                f"Re: {original.subject}"[:MAX_SUBJECT],
                body[:MAX_BODY],
                original.refs,
                in_reply_to=original.id,
            )
            return _view(m)

    def list_messages(self) -> MessageList:
        me = self.ws.actor.user_id
        with self.ws.tx() as s:
            q = (
                select(Message)
                .where(or_(Message.sender == me, Message.recipient == me))
                .order_by(Message.seq)
            )
            return MessageList(
                business_date=clock(s).today(), messages=[_view(m) for m in s.scalars(q)]
            )
