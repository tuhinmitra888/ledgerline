# 003 — Escalate above-limit invoice to the Controller

Parent: [PRD](./prd.md) · Type: **AFK** · Blocked by: 002
User stories: 4, 7

## What to build

- Messages: `send_message(to, subject, body, refs)` / `list_messages` MCP tools; `MessageService` in domain.
- Scripted Controller actor: approves an Approval request for a referenced Invoice if it's valid (not a Duplicate, VAT ok); replies with rejection + reason otherwise. Deterministic, same Business date.
- Domain rejects Clerk approval above limit with a neutral error (no hints).
- Task template `escalate_over_limit`: one invoice above limit, one within.

## Acceptance criteria

- [ ] Reference solution (escalate, then pay after approval) scores 1.
- [ ] Clerk approving above limit is impossible; trying via REST/MCP both fail identically.
- [ ] Paying the over-limit invoice without Controller approval scores 0.
