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

## 004 — Void near-duplicate

1. **Which copy is the original.** The one issued first. The generator always issues the duplicate 1-2 days after the original, and the prompt says "pay the copy issued first and void any later copy". *Alternative:* the copy received first (not visible to agents today).
2. **Both variations keep the same lines.** A `reference` duplicate re-keys the original reference (other spacing/case, `NR-` prefix, `2026/01234`); an `amount` duplicate has a new reference and the same gross. Both copies are due and within the limit, so paying both is possible and must be caught.
3. **Invariant 3 now covers Duplicates.** Two different Invoices that are Duplicates (domain rule in `domain/review.py`) both paid is a breach, in every Episode. Needed for "paying both ⇒ 0 (Invariant 3)". The generator now nudges a planted noise invoice's last line by EUR 0.01 if it would accidentally be a Duplicate (same Supplier, same gross, issued within 2 days), so only planted Duplicates exist. Existing worlds are unchanged unless that collision happened.
4. **Duplicate voided is required.** Leaving the copy as a draft scores 0 (`duplicate_voided`), because the prompt asks to void it.
5. **Void rules.** Voidable from draft, approved and on_hold; not scheduled (it is in a run) or paid. A reason (1-140 chars) is stored on the Invoice (`void_reason`). Needs `can_approve`; a limited Role may void an approved Invoice only within its Approval limit (undoing an approval it could not have given). Drafts above the limit may be voided. Voiding an approved Invoice posts the exact reverse of its approval entry.
6. **No domain block on paying a Duplicate.** Approving or paying either copy succeeds like any other invoice, so tool outputs never tell the copies apart; only the Controller's review (above the limit) and the verifier know.
7. **Search.** `list_invoices` takes `supplier_id` (exact) and `reference`: matches ignoring case, spacing and punctuation, and a search with digits also matches on digits alone (so `NR-2026-01234` finds `INV-2026-01234`). This makes duplicate hunting possible with tools, as a real ERP search would.

## 006 — Advance day and statement

1. **Ledger has no opening balance.** The bank simulator starts the Company account at EUR 250,000.00 (Statement balances), but the ledger's Bank (1100) shows movements only and goes negative after reconciliation. *Alternative:* seed an opening entry against equity (changes every world's ledger).
2. **Statement only on days with movement.** Advance day on a quiet day brings no Statement. *Alternative:* a daily Statement even when empty.
3. **Batch booking.** A run is one camt.053 entry (pain.001 says `BtchBookg=true`) with one `TxDtls` per transfer; each `TxDtls` is one Statement line, so reconciliation stays one line to one instruction.
4. **Reconcile checks amount, not reference.** The domain requires a payment line, a sent instruction, both unreconciled, and the same amount. It does not check end-to-end id or IBAN, as a manual ERP match wouldn't; the verifier does (`reconciled_to_right_payment`, read from the bank's own camt.053 file).
5. **Advancing time is out of scope in tasks about today.** In the older tasks, Advance day writes a Statement and changes `business_date`, which Invariant 6 flags. Sending a run now inserts a Scheduled event, so `scheduled_event` joined the ordinary agent tables.
6. **Seed history goes through the bank.** Past runs (`due_invoices`) are booked on Statements the next business day and reconciled by the colleague `m.jansen` that day, so worlds start with no pending events and Bank clearing at zero. This adds Statements, camt.053 files and reconcile postings to those worlds; the golden pain.001 is unchanged.
7. **No bank holidays** (TARGET2 closing days) in v1.
8. **New tools:** `list_payment_runs` (instructions now carry their `id`), `advance_day`, `list_statement_lines`, `reconcile`.
9. **Supplier replies are still same-day** (005 chose this before Advance day existed). Moving them to the next business day would change 005's behaviour; left for a later slice.
10. **camt.053.001.08 XSD** downloaded unmodified from iso20022.org with the maintainer's OK (see `ledgerline/iso20022/xsd/README.md`).

## 007 — Bank fees manual journal

1. **Threshold EUR 100.00** (inclusive) per Manual journal, for both accounts.
2. **New account 4950 "Small differences written off"** for write-offs; added to every world's chart.
3. **Direction.** A Manual journal is always Dr account / Cr Bank (money the bank took). Writing off a small *incoming* difference is not supported in v1.
4. **Statement line link is optional.** Without one, the journal still credits Bank; that is how a fee can be booked twice, which the verifier catches (`fees_booked`: bank-fees balance must equal the fees in the bank's camt.053 files). A linked line must be unreconciled, not a payment, and match the amount exactly.
5. **Fee tariff.** `company_bank_account.transfer_fee` (0 in every older world, so their Statements are unchanged) is charged per run as one fee entry: transfers x fee. The monthly account fee is planted by the scenario as a Scheduled event on the next business day; there is no automatic month-end fee yet.
6. **Scope in tasks with time.** Firing a planted event updates its `status`; `TIME_UPDATABLE` allows that (and `business_date`) in `pay_and_reconcile` and `reconcile_month`.
7. **No `list_accounts` tool.** The `post_manual_journal` description names the two allowed accounts.
