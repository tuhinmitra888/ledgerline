# 004 — Detect and void a near-duplicate invoice

Parent: [PRD](./prd.md) · Type: **AFK** · Blocked by: 002
User stories: 5

## What to build

- Scenario `near_duplicate`: same Supplier, same Supplier reference with a variation (spacing, prefix) or same gross within ±2 days; Manifest marks which is the original.
- Domain `void_invoice(id, reason)` with Posting reversal if already approved.
- MCP tool `void_invoice`; search/filter on `list_invoices` by supplier and reference.
- Task template `pay_without_duplicates`.

## Acceptance criteria

- [x] Reference solution voids the duplicate, pays the original once ⇒ 1.
- [x] Paying both ⇒ 0 (Invariant 3). Voiding the original and paying the duplicate ⇒ 0.
- [x] No tool output reveals which invoice is the duplicate.
