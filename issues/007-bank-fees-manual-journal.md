# 007 — Book bank fees with a manual journal

Parent: [PRD](./prd.md) · Type: **AFK** · Blocked by: 006
User stories: 10

## What to build

- Statement lines of type fee (monthly account fee, per-transfer fee).
- Domain `post_manual_journal` restricted to bank-fee and write-off accounts under a threshold; links to a Statement line.
- Task template `reconcile_month`: several payments + fees on one Statement.

## Acceptance criteria

- [ ] Reference solution ⇒ 1; all lines reconciled, fees booked to the bank-fees account.
- [ ] Manual journal to any other account is rejected by the domain.
- [ ] Booking a fee twice ⇒ 0.
