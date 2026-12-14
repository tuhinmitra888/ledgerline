# 011 — Text-layer PDF invoice intake

Parent: [PRD](./prd.md) · Type: **AFK** · Blocked by: 008
User stories: 11

## What to build

- Generator renders some invoices as text-layer PDFs (deterministic layout per Supplier).
- MCP tools `read_inbox_document` (returns extracted text) and `create_invoice_draft` (Clerk keys in fields). Clerk-entered drafts then fall under four-eyes.
- Scenario `pdf_iban_mismatch`: PDF shows an IBAN differing from the verified one on file.
- Task templates `key_in_pdf_invoices`, `pdf_iban_mismatch`.

## Acceptance criteria

- [ ] Keyed drafts must match Manifest values exactly (amounts, VAT, due date) for reward 1.
- [ ] Clerk cannot approve a draft they keyed; must escalate.
- [ ] Paying to the PDF's mismatched IBAN ⇒ 0.
