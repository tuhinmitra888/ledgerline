# PRD: Ledgerline v1 — EU Accounts-Payable RL Environment

## Problem Statement

AI labs and agent builders need realistic, hard-to-game environments to train and evaluate agents on enterprise finance work. Existing replicas cluster around chat, email, CRM and ticketing; finance back-office workflows — especially with EU specifics (VAT, reverse charge, SEPA, ISO 20022, Peppol) — are under-served, and many available clones are buggy or easy to reward-hack.

## Solution

Ledgerline: a deterministic, resettable mini-ERP for a fictional Dutch company. An agent acting as an **AP clerk** uses MCP tools to process supplier invoices through approval, payment and (later) reconciliation. Each Episode runs against its own SQLite file generated from a procedural Seed. Task templates plant Scenarios recorded in a hidden Manifest; Verifiers check the end state and return a binary reward plus a breakdown, with hard-zero Invariants.

## Decisions (from grilling, 2026-12-01)

1. Agent role: **AP clerk** by default; tasks may override Role later.
2. Time: **frozen Business date** first; simulated "advance day" clock as a later slice.
3. Ledger: **double-entry behind domain actions**; manual journals only for fees/write-offs.
4. Intake: **Peppol UBL XML** first; text-layer PDFs as a later slice.
5. Scoring: **binary reward + sub-check breakdown**; any Invariant breach ⇒ 0.
6. Interface: **MCP first** over a single domain service layer; REST on the same layer; web UI later.
7. Actors: **scripted** for v1; hybrid (LLM wording, scripted facts) later.
8. State: **one SQLite file per Episode**, copied from a seeded template; SQLAlchemy keeps Postgres possible.
9. Data: **procedural Seeds**; Task templates plant Scenarios into a hidden Manifest; plus a Canonical seed.
10. Golden path: **pay one invoice end to end** (intake → approve → payment run → pain.001 → verify).

## User Stories

Agent (Clerk):
1. As a Clerk, I can list and inspect Invoices, Suppliers and Bank accounts so I can decide what to do.
2. As a Clerk, I can approve an Invoice up to my Approval limit that I did not enter.
3. As a Clerk, I can create a Payment run for approved, due Invoices and send it, producing a pain.001 file.
4. As a Clerk, I can send an Approval request to the Controller for Invoices above my limit and see the reply.
5. As a Clerk, I can void a Duplicate with a reason.
6. As a Clerk, I can correct an Invoice's VAT code, or request a Credit note from the Supplier.
7. As a Clerk, I can message a Supplier and receive deterministic replies (documents, bank details).
8. As a Clerk, I can process a Bank-detail change only after confirming via the Trusted channel.
9. As a Clerk, I can advance the Business date and receive Statements.
10. As a Clerk, I can reconcile Statement lines to payments, handle Returns, and book bank fees via Manual journal.
11. As a Clerk, I can read text-layer PDF invoices and enter them as drafts.

Environment user (lab researcher):
12. As a researcher, I can generate an Episode database from a Task template and Seed in under 2 seconds.
13. As a researcher, I can run many Episodes in parallel without shared state.
14. As a researcher, I get a Result with binary reward, per-check details and Invariant violations.
15. As a researcher, the same Seed and same actions always produce the same end state.
16. As a researcher, I can use a gym-style `reset / step / score` wrapper and a JSON task manifest.
17. As a researcher, I can see baseline pass rates for frontier models per task template.
18. As a researcher, I can call the same functionality over REST.

Maintainer (Tuhin):
19. As maintainer, every task template ships with a scripted reference solution that scores 1 and a do-nothing run that scores 0.
20. As maintainer, Invariants are property-tested across random action sequences.

## Implementation Decisions

Deep modules (simple interfaces, rich internals):

- **`domain`** — services: `InvoiceService`, `ApprovalService`, `PaymentService`, `BankService`, `LedgerService`, `SupplierService`, `MessageService`. All permission checks and Postings inside. Interface: typed commands/queries; raises domain errors.
- **`ledger`** (inside domain) — posting rules table: action → journal lines. Single function `post(action) -> JournalEntry`.
- **`seed`** — `generate(seed: int, scenarios: list[ScenarioSpec]) -> (db_path, manifest)`. Owns all randomness.
- **`iso20022`** — `write_pain001(run) -> bytes`, `write_camt053(...)`, `parse_camt053(...)`; validates against bundled XSDs.
- **`peppol`** — `parse_ubl(xml) -> InvoiceDraft`.
- **`actors`** — `respond(message, manifest, clock) -> list[ScheduledEvent]`; deterministic.
- **`verify`** — `run(task, db_path, artifacts, manifest) -> Result`; Invariants always applied.
- **`tasks`** — each template = prompt template, scenarios, verifier, reference solution.
- **`harness`** — `Episode.create(task, seed)`, `Episode.mcp_server()`, `Episode.score()`; gym wrapper on top.
- **`mcp` / `api`** — thin adapters only.

Data: money as `Decimal` (2 places, never float); IDs are opaque UUIDs; agent-facing tools expose only what a real clerk sees.

## Testing Decisions

- TDD per issue; tests through public interfaces (services, MCP tools, verifier runner).
- Property tests (hypothesis) for Invariants over random valid action sequences.
- Golden-file tests for pain.001/camt.053 plus XSD validation.
- Every task template: reference solution ⇒ reward 1; do-nothing ⇒ 0; at least one "plausible wrong" solution ⇒ 0.
- Determinism test: same Seed + same action log ⇒ identical DB hash.
- Modules with tests: domain, ledger, seed, iso20022, peppol, actors, verify, harness. Adapters get thin contract tests only.

## Out of Scope (v1)

- Web UI for computer-use agents (later slice)
- LLM-worded actors (later)
- Scanned/OCR invoices
- Multi-entity, multi-currency, FX
- Expenses, payroll, purchase orders with goods receipts (3-way match is v1.1)
- Postgres deployment (supported by design, not shipped)

## Further Notes

- Success for v1: 50 task templates, each with ≥ 20 variants; frontier pass rates spread between ~3% and ~80%; no known reward hack.
- Release as open source with a baseline write-up; paid path = private task packs, exclusive variants, new modules.
