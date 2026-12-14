# 001 — Golden path: pay one invoice end to end

Parent: [PRD](./prd.md) · Type: **HITL** (review posting rules and verifier before done) · Blocked by: none
User stories: 1, 2, 3, 12, 14, 15, 19

## What to build

The thinnest slice through every layer:

- **Seed:** `generate(seed, [ScenarioSpec("one_payable_invoice")])` creates one Company (NL, EUR), a minimal chart of accounts, one Supplier with one verified Bank account, and one Inbox item as Peppol UBL XML under the Approval limit, due on or before the Business date. Writes SQLite file + Manifest (`{invoice_ref, supplier_iban, gross}`).
- **Peppol:** parse the UBL into an Invoice draft (entered by the system user, so the Clerk may approve).
- **Domain:** `approve_invoice` (Clerk, within limit, four-eyes) posts expense/VAT/AP; `create_payment_run`, `release_payment_run`, `send_payment_run` post AP/bank-clearing and mark Invoice `paid`.
- **ISO 20022:** `send_payment_run` writes a pain.001 that validates against the bundled XSD.
- **MCP:** tools `list_invoices`, `get_invoice`, `get_supplier`, `approve_invoice`, `create_payment_run`, `release_payment_run`, `send_payment_run`.
- **Task template** `pay_one_invoice`: prompt "Pay all approved-able invoices due today.", reference solution, verifier.
- **Verify:** Result type; Invariants 1, 2, 3, 4, 5, 7; task checks: invoice paid once, to Manifest IBAN, amount = gross, pain.001 valid.
- **Harness/CLI:** `ledgerline episode --task pay_one_invoice --seed N --agent scripted|noop`.

## Acceptance criteria

- [ ] Scripted reference agent scores reward 1 on seeds 1–20.
- [ ] Do-nothing agent scores 0 with checks showing which failed.
- [ ] Paying to a different IBAN (tampered scripted agent) scores 0.
- [ ] Same seed + same actions ⇒ identical DB hash.
- [ ] Claude connected via `ledgerline mcp` completes the task on the Canonical seed.
- [ ] Episode creation < 2 s.
