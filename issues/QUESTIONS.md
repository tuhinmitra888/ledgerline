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

## 003 — Escalate to Controller

1. **Controller also releases Payment runs.** The Clerk's release limit stays strict, so a run holding a Controller-approved invoice (always above the limit) can't be released by the Clerk. The Clerk asks the Controller to release it by sending a Message whose refs name the run; the Controller reviews the run's invoices again and releases it. *Alternative:* exempt Controller-approved invoices from the Clerk's release limit (weakens a control).
2. **Controller decides from rules on the Episode DB, not the Manifest.** The MCP server never opens the Manifest, so the Controller applies domain review rules (`domain/review.py`): Duplicate check and VAT arithmetic. 004 can plant duplicates that these rules catch.
3. **Duplicate rule.** Same Supplier, not voided, and either the same Supplier reference compared by digits only (`INV-2026-01234` = `inv 2026 01234` = `NR-2026-01234`) or the same gross with issue dates at most 2 days apart (004 says ±2 days). Revisit in 004 if digits-only is too broad.
4. **Controller declines what the Clerk may do alone** (invoices and runs within the Clerk's limit): "please approve it yourself". Keeps duties separate and stops the Controller from becoming a way around the four-eyes rule.
5. **Rejection reasons are specific** ("It duplicates invoice X from the same supplier.", "Its VAT does not add up."), as the issue asks. This is a colleague's reply, not a tool error; only over-limit invoices get reviewed, so the Controller can't be used as a duplicate detector for invoices within the limit.
6. **REST half of "fails identically".** There is no REST layer yet (010). The test asserts the MCP error carries the domain error text unchanged (after the SDK's fixed "Error executing tool …:" prefix). 010's contract test ("same operations with the same errors") must cover REST.
7. **Messages are in scope everywhere.** `message` is insertable in both tasks. In `pay_due_invoices`, escalating an over-limit invoice gets it approved, which changes its status: a scope breach, because that prompt says "that you are allowed to approve".
8. **Canonical seed** applies the minimal world only to `due_invoices`, so seed 42 for `escalate_over_limit` gets a real over-limit invoice. The golden pain.001 is unchanged.
9. **Recipients.** Only `controller` for now; Suppliers become addressable in later slices. Unknown recipients fail with "Unknown recipient. Use one of: controller."
