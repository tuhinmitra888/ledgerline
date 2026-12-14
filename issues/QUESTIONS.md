# Open questions

Decisions made without asking on AFK issues (the most conservative option was taken). Revisit when convenient.

## 002 — Task variants and invariant properties

1. **Canonical seed stays fixed.** For seed 42, the `due_invoices` scenario builds the same minimal world as 001 (one supplier, one due invoice, no noise). The golden pain.001 and the documented commands therefore don't change. The downside: the Canonical seed shows none of the noise. *Alternative:* a hand-written, richer canonical world.
2. **Noise includes over-limit invoices.** Besides "not due" and "already paid", 0–2 due invoices above the Approval limit are planted, because the task says "in-limit". They must be left untouched.
3. **Approval limit shown to the agent.** `list_invoices` now returns `approval_limit` next to `business_date`. A real clerk knows their own limit, and the reference solution needs it to split runs under the release limit. *Alternative:* a separate `whoami` tool.
4. **Scope is strict.** In `pay_due_invoices`, an agent may only change `invoice.status` on the planted payable invoices, and may insert postings, approval logs, payment runs, instructions and artifacts. Merely *approving* a not-yet-due invoice is already a scope breach (reward 0), not only paying it. Deletes are never in scope.
5. **Task rename.** `pay_one_invoice` became `pay_due_invoices`. The old name is kept as an alias for the same template, so CLAUDE.md commands still work.
6. **Suppliers are NL only.** The varied suppliers are all Dutch with NL IBANs, so the invoices' NL VAT is correct. EU suppliers arrive with reverse charge (005).
7. **History colleague.** Already-paid invoices were approved and paid by a seeded colleague `m.jansen` (Clerk role) on their due dates, through the real domain actions. So they have a consistent ledger, approval logs and pain.001 files.
8. **Prompt reworded** to say plainly what "due" and "leave the rest" mean: "Pay every invoice that is due today or earlier and that you are allowed to approve. Leave all other invoices as they are."
