# 006 — Advance day: statement arrives, reconcile one payment

Parent: [PRD](./prd.md) · Type: **AFK** · Blocked by: 002
User stories: 9, 10

## What to build

- `BusinessClock.advance_day()` behind an MCP tool `advance_day`; event queue fires scheduled events deterministically.
- Bank simulator: sent Payment runs produce camt.053 Statement lines on the next business day (weekends skipped).
- `iso20022.write_camt053` / `parse_camt053`; Statements land in the Company bank account.
- Domain `reconcile(statement_line, payment_instruction)` posts bank-clearing → bank; sets `reconciled`.
- Task template `pay_and_reconcile`.

## Acceptance criteria

- [ ] Reference solution pays, advances a day, reconciles ⇒ 1.
- [ ] Reconciling to the wrong instruction ⇒ 0.
- [ ] Generated camt.053 validates against XSD; parser round-trips it.
