# CLAUDE.md — Ledgerline

Ledgerline is an RL environment: a mini-ERP for EU accounts payable, used to train and score AI agents. Read `CONTEXT.md` before any change; use its terms exactly in code, tests and messages.

## Stack

- Python 3.12, managed with `uv`
- FastAPI (REST), MCP Python SDK (`FastMCP`) for agent tools
- SQLAlchemy 2.x + SQLite (one file per Episode); keep code DB-agnostic
- Pydantic v2 for all boundary types
- pytest + hypothesis; lxml for XSD validation
- ruff + mypy --strict

## Architecture rules (non-negotiable)

1. **Business logic lives only in `ledgerline/domain/`.** MCP tools (`ledgerline/mcp/`) and REST routes (`ledgerline/api/`) are thin adapters that call domain services. No rules in adapters.
2. **Postings happen behind domain actions.** Approving, paying, returning and reconciling post Journal entries inside the same transaction. Only `post_manual_journal` writes entries directly, and only for bank fees and write-offs.
3. **Money is `Decimal` with 2 places, never float.** Round half-even at line level; document any rounding.
4. **Time comes from `BusinessClock`, never `datetime.now()`.** The clock is frozen per Seed.
5. **Randomness only via the Seed's RNG.** Same Seed + same actions ⇒ byte-identical end state.
6. **Agents never see the Manifest, verifier code, or admin endpoints.** Agent-facing tools must not leak planted facts (no "is_duplicate" fields, no hints in error messages).
7. **Permissions are enforced in the domain layer** from the Episode's Role, not in adapters.
8. **Scripted actors are deterministic.** Their facts and actions come from the Manifest and rules, never from an LLM.

## Layout

```
ledgerline/
  domain/        # entities, services, posting rules, permissions, invariants
  seed/          # generator, scenarios, canonical seed, manifest writer
  iso20022/      # pain.001 writer, camt.053 writer/reader, XSDs
  peppol/        # UBL invoice parser
  actors/        # scripted Controller and Supplier actors
  mcp/           # MCP tool adapters
  api/           # FastAPI adapters
  tasks/         # task templates: prompt + scenarios + verifier
  verify/        # invariant checks, Result type, runner
  harness/       # episode lifecycle: create db, run agent, score
tests/
issues/          # PRD and tracer-bullet issues (local markdown)
```

## Workflow

- Work one issue from `issues/` at a time, in dependency order. Each issue is a vertical slice through every layer it needs; don't build a layer ahead of a slice that uses it.
- **TDD, red → green → refactor, one behaviour at a time.** Write the failing test from the issue's acceptance criteria first.
- Tests go through public interfaces (domain services, MCP tools, verifier runner). Avoid testing private helpers or mocking the domain.
- Use hypothesis for ledger properties: any sequence of valid domain actions keeps the Invariants.
- **Prove it works** before calling an issue done: show the test run, and for task slices run the scripted solution (reward 1) and the do-nothing agent (reward 0).
- If an issue is marked **HITL**, stop and ask before finalising domain rules (VAT, SEPA, approval logic) or verifier logic.
- Keep issues' acceptance criteria as the definition of done; update `CONTEXT.md` when a new term appears.

## Working the backlog (autonomous)

When asked to "continue", "work the backlog", or run from `ralph.sh`:

1. Read `issues/STATUS.md`. Pick the lowest-numbered **ready** issue (status `todo`, all blockers `done`). If none is ready, report why and stop.
2. Set it to `in-progress`. Read the issue, then plan the tests from its acceptance criteria.
3. Implement with TDD. Run the full test suite; it must be green.
4. Prove it: for task slices, show reference solution ⇒ 1 and do-nothing ⇒ 0 in the output.
5. **AFK issue:** set status `done`, commit (`issue 00X: <title>`), then continue with the next ready issue.
6. **HITL issue:** finish the code, then write `issues/review/00X.md` containing: domain rules you chose (VAT, SEPA, approval, posting), verifier checks, anything you were unsure of, and the exact commands to verify. Set status `needs-review`, commit, and stop. Do not start issues that depend on it.
7. Unsure about a domain or product decision on an AFK issue? Make the most conservative choice, record it in `issues/QUESTIONS.md` with the issue number, and keep going. Never block on a question.
8. Never weaken a verifier, skip a failing test, or delete a test to get green. If stuck after three attempts, set status `todo`, write what you tried to `issues/QUESTIONS.md`, commit, and stop.
9. After finishing, print exactly one final line: `STATUS: CONTINUE`, `STATUS: NEEDS_REVIEW 00X`, `STATUS: STUCK 00X`, or `STATUS: ALL_DONE`.

When the human says "approved 00X" (optionally with changes): apply the changes, set status `done`, commit, and continue the backlog.

## Commands

```
uv run pytest                      # all tests
uv run pytest -k golden            # golden path
uv run ledgerline seed --seed 42 --out runs/42.db
uv run ledgerline episode --task pay_one_invoice --seed 42 --agent scripted
uv run ledgerline mcp --db runs/42.db   # serve MCP tools for a live agent
```

## Domain gotchas

- SEPA amounts: max 2 decimals, EUR only in v1; remittance info max 140 chars.
- IBAN: validate checksum (mod 97) and country length.
- Reverse charge: invoice VAT is 0, but the Company posts input and output VAT; net effect zero.
- A Return re-opens the Invoice; it is not "paid" until a successful payment lands.
- Duplicate detection must not rely on our own invoice IDs; use Supplier reference, amount, date.
