# 005 — EU reverse-charge VAT correction

Parent: [PRD](./prd.md) · Type: **HITL** (confirm NL reverse-charge posting rules) · Blocked by: 003
User stories: 6, 7

## What to build

- VAT codes per CONTEXT.md; posting rules for `EU_REVERSE_CHARGE` (input and output VAT, net zero).
- Scenario `wrong_vat_eu_supplier`: German supplier invoice charging 19% DE VAT on a B2B service that should be reverse charge.
- Supplier actor: on a credit-note request referencing the invoice, issues a Credit note + corrected Invoice (Peppol XML) into the Inbox.
- Domain `set_vat_code` on a draft line (Clerk), and `hold_invoice`.
- Task template `fix_vat_then_pay`.

## Acceptance criteria

- [ ] Reference solution (hold, request credit note, process corrected invoice, pay corrected net) ⇒ 1.
- [ ] Paying the original gross ⇒ 0. Paying both original and corrected ⇒ 0.
- [ ] Ledger shows reverse-charge postings with net VAT effect 0.
