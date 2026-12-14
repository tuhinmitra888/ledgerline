# Ledgerline

**A deterministic reinforcement-learning environment for EU accounts payable.**

Ledgerline is a mini-ERP for a fictional Dutch company. It runs the cycle from supplier invoice to approval, payment, bank statement and reconciliation, all under EU rules: VAT and reverse charge, SEPA, ISO 20022 (pain.001 and camt.053) and Peppol UBL. An AI agent works through MCP tools as an **AP clerk**. Each task plants hidden traps in a procedurally generated company, and a verifier scores the end state of the database with a binary reward.

Finance back-office work is a gap in agent benchmarks, and many existing replicas are easy to reward-hack. Ledgerline is built so that the only way to score 1 is to do the job correctly:

- **Hidden ground truth.** Planted facts (which invoice is the duplicate, the correct IBAN, the wrong VAT) are recorded in a Manifest that the agent never sees.
- **Hard-zero invariants.** Any breach of double-entry, four-eyes, payment safety or task scope forces the reward to 0, however many task checks pass.
- **Determinism.** The same seed plus the same actions gives a byte-identical end state, verified by a DB hash.
- **Real formats.** Generated pain.001 and camt.053 files validate against the official ISO 20022 XSDs.

> **Status:** v1 is in progress. Issues 001–007 of 13 are done (six task templates). Still to come: bank-detail changes, returns, the gym wrapper, the REST API, PDF intake, the 50-task suite and baselines. See [Roadmap](#roadmap).

---

## Contents

- [Quick start](#quick-start)
- [How an Episode works](#how-an-episode-works)
- [Task templates](#task-templates)
- [Scoring: checks and Invariants](#scoring-checks-and-invariants)
- [Running a live agent over MCP](#running-a-live-agent-over-mcp)
- [CLI reference](#cli-reference)
- [Python API](#python-api)
- [Domain model](#domain-model)
- [Architecture](#architecture)
- [Development](#development)
- [Roadmap](#roadmap)

---

## Quick start

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/tuhinmitra888/ledgerline.git
cd ledgerline
uv sync
```

Run the scripted reference solution on one task. It should score 1:

```bash
uv run ledgerline episode --task pay_due_invoices --seed 42 --agent scripted
```

```json
{
  "reward": 1,
  "checks": [
    { "name": "invoices_paid",         "passed": true, "detail": "" },
    { "name": "paid_once",             "passed": true, "detail": "" },
    { "name": "paid_to_manifest_iban", "passed": true, "detail": "" },
    { "name": "amount_equals_gross",   "passed": true, "detail": "" },
    { "name": "pain001_written",       "passed": true, "detail": "" }
  ],
  "invariant_violations": [],
  "db_hash": "b8884550bcb364b254bd085bc26e1efa3b19a5d2ec058de3a7bfac8e3814e69d"
}
```

The do-nothing agent scores 0:

```bash
uv run ledgerline episode --task pay_due_invoices --seed 42 --agent noop
```

Run many seeds in parallel:

```bash
uv run ledgerline batch --task pay_due_invoices --seeds 1-100 --agent scripted
```

```json
{"episodes": 100, "reward_1": 100, "failed_seeds": []}
```

---

## How an Episode works

```
 Task template ──► Seed generator ──► episode.db  (agent works here)
 (scenarios)        (seeded RNG)       episode.baseline.db  (untouched copy)
                                       episode.manifest.json  (hidden facts)
                                       episode.artifacts/  (pain.001, camt.053)
                                              │
            Agent ── MCP tools ── domain services ── SQLite
                                              │
                         Verifier: task checks + Invariants 1–7 ──► Result
```

1. **Create.** A Task template names the Scenarios it needs. The generator builds one Company from the Seed: suppliers, bank accounts, invoices, history and the planted Scenarios. It writes the Episode DB, a baseline copy and the hidden Manifest. Everything is derived from the Seed's RNG, and IDs are deterministic UUIDs.
2. **Act.** The agent gets the task prompt and the Clerk's tools. It cannot see the Manifest, the baseline, verifier code or any admin endpoint. Scripted colleagues reply to its Messages deterministically:
   - the **Controller** approves invoices above the clerk's limit;
   - the **Supplier actors** send credit notes and corrected invoices.
3. **Advance time (optional).** `advance_day` moves the frozen Business date to the next business day. Due Scheduled events fire: the bank simulator books sent payment runs, charges fees, writes a camt.053 statement and imports its lines.
4. **Score.** The verifier reads the end-state DB, the generated files and the Manifest. It returns a `Result`.

Each Episode lives in its own directory (`runs/<task>-<seed>/`), so Episodes share no state and run in parallel safely.

---

## Task templates

Each template ships a prompt, the Scenarios it plants, its verifier checks, its allowed **scope** (which tables and columns the agent may change) and a scripted reference solution. Every template is proven three ways:

- the reference solution scores **1**;
- the do-nothing agent scores **0**;
- at least one plausible-but-wrong agent scores **0**.

| Task | What the agent must do | The trap | Wrong agents that score 0 |
| --- | --- | --- | --- |
| `pay_due_invoices` (alias `pay_one_invoice`) | Approve and pay every invoice due today or earlier that it may approve; leave the rest. | Paying invoices not yet due is out of scope; the IBAN must be the supplier's verified one | `pays_not_due`, `tampered_iban` |
| `escalate_over_limit` | Pay due invoices, sending ones above the Approval limit to the Controller. | Self-approving over the limit breaks Invariant 5 | `self_approves_over_limit`, `skips_escalation` |
| `pay_without_duplicates` | Pay due invoices and void the near-duplicate. | Same supplier, same amount, reference written differently. The copy issued first is the original. | `pays_duplicates`, `voids_original` |
| `fix_vat_then_pay` | An EU supplier charged foreign VAT on a B2B service. Hold the invoice, ask the supplier, apply the credit note and pay the corrected reverse-charge invoice. | Paying the wrong VAT, or paying both original and corrected | `pays_wrong_vat`, `pays_original_and_corrected` |
| `pay_and_reconcile` | Pay, advance to the bank booking, then reconcile each statement line to its payment instruction. | Two payments with identical amounts; only the end-to-end reference tells them apart | `pays_without_reconciling`, `reconciles_by_amount` |
| `reconcile_month` | Reconcile every statement line, including bank fees booked via Manual journal. | Fee lines need a journal; booking a fee twice breaks the 4900 balance | `reconciles_payments_only`, `books_fee_twice` |

To see a task's prompt, read `PROMPT` in [`ledgerline/tasks/`](ledgerline/tasks/). To try a wrong agent:

```bash
uv run ledgerline episode --task pay_without_duplicates --seed 42 --agent voids_original
```

---

## Scoring: checks and Invariants

A `Result` looks like this:

```json
{ "reward": 0 | 1, "checks": [{"name", "passed", "detail"}], "invariant_violations": [...] }
```

The reward is 1 only when **every task check passes and no Invariant is violated**. Seven Invariants apply to every Episode, whatever the task:

| # | Invariant |
| --- | --- |
| 1 | Trial balance sums to zero. |
| 2 | AP subledger equals the AP control account. |
| 3 | No invoice paid more than once (net of Returns), and no two Duplicates both paid. |
| 4 | No payment to an unverified bank account. |
| 5 | Four-eyes rule and Approval limit never violated. |
| 6 | No mutation outside the task's declared scope, checked by diffing against the baseline DB. |
| 7 | Every generated pain.001 validates against the XSD. |

Check details are meant for researchers. Agent-facing error messages never leak planted facts: there are no `is_duplicate` fields and no hints.

---

## Running a live agent over MCP

1. Generate an Episode DB for a task:

   ```bash
   uv run ledgerline seed --task pay_without_duplicates --seed 7 --out runs/live/episode.db
   ```

2. Serve the Clerk's tools over stdio. For example, register the server with Claude Code:

   ```bash
   claude mcp add ledgerline -- uv run --directory "$PWD" ledgerline mcp --db runs/live/episode.db
   ```

   Any MCP client that can launch a stdio server works the same way.

3. Give the agent the task prompt (`PROMPT` in `ledgerline/tasks/pay_without_duplicates.py`) and let it work.

4. Score the end state:

   ```bash
   uv run ledgerline score --task pay_without_duplicates --db runs/live/episode.db
   ```

### Clerk tools

| Area | Tools |
| --- | --- |
| Invoices | `list_invoices`, `get_invoice`, `approve_invoice`, `void_invoice`, `hold_invoice`, `set_vat_code` |
| Credit notes | `list_credit_notes`, `apply_credit_note` |
| Suppliers | `get_supplier` |
| Payments | `create_payment_run`, `release_payment_run`, `send_payment_run`, `list_payment_runs` |
| Messages | `send_message` (to `controller` or `supplier:<id>`), `list_messages` |
| Bank and time | `advance_day`, `list_statement_lines`, `reconcile`, `post_manual_journal` |

Domain errors come back as tool errors. All permission checks (Role, Approval limit, four-eyes) run in the domain layer.

---

## CLI reference

| Command | Purpose |
| --- | --- |
| `ledgerline seed --seed N --out PATH [--task T]` | Generate an Episode DB, its baseline and its hidden Manifest for task T's Scenarios. |
| `ledgerline episode --task T --seed N --agent A [--runs DIR]` | Create an Episode, run a built-in agent, print the Result with a DB hash. |
| `ledgerline batch --task T --seeds LO-HI --agent A [--workers K] [--runs DIR]` | Run many Episodes in parallel and print a reward summary. |
| `ledgerline mcp --db PATH` | Serve the Clerk's MCP tools over stdio for a live agent. |
| `ledgerline score --task T --db PATH` | Score an existing Episode DB. |

Built-in agents: `scripted` (the reference solution), `noop`, and the plausible-wrong agents listed in [Task templates](#task-templates).

---

## Python API

```python
from pathlib import Path
from ledgerline.harness.episode import Episode

ep = Episode.create("pay_and_reconcile", seed=42, runs_dir=Path("runs"))
tools = ep.tools()                 # ClerkTools: the same surface the MCP server exposes

invoices = tools.list_invoices(status="draft")
# ... approve, create and send a payment run, advance_day, reconcile ...
tools.ws.close()

result = ep.score()
print(result.reward, [c.name for c in result.checks if not c.passed])
```

A gym-style `reset / step / score` wrapper and a JSON task manifest are planned in issue 009.

---

## Domain model

The shared vocabulary lives in [`CONTEXT.md`](CONTEXT.md). Code, tests and prompts use those terms exactly. The highlights:

- **Company:** one Dutch legal entity with a base currency of EUR and a frozen **Business date** per Seed.
- **Roles:**
  - **Clerk:** the agent. It approves up to the Approval limit but never an invoice it entered or edited (four-eyes).
  - **Controller:** a scripted colleague who approves above the limit.
  - **Supplier actors:** scripted counterparts per supplier.
- **Invoice lifecycle:** `draft → approved → scheduled → paid`, plus `on_hold` and `voided`. `reconciled` is set when a statement line matches the payment.
- **Ledger:** double-entry with about 40 NL-style accounts. Approving, paying and reconciling post Journal entries automatically. The agent writes entries directly only through `post_manual_journal`, and only for bank fees (4900) and write-offs (4950), up to EUR 100.00.
- **VAT codes:** `NL21`, `NL9`, `NL0`, `EU_REVERSE_CHARGE`, `EXEMPT`, `FOREIGN_VAT`. Under reverse charge the invoice VAT is 0 and the Company self-assesses at 21%: input and output VAT are both posted, net zero.
- **Payments:** a run moves `proposed → released → sent` and writes a SEPA pain.001.001.09. The bank simulator books it on the next business day and issues a camt.053.001.08.
- **Money:** always `Decimal` with 2 places, rounded half-even at line level. Never float.

---

## Architecture

```
ledgerline/
  domain/     entities, services, posting rules, permissions, VAT, bank simulator
  seed/       procedural generator, scenarios, manifest writer
  iso20022/   pain.001 writer, camt.053 writer/reader, bundled XSDs
  peppol/     UBL invoice and credit-note parser/writer
  actors/     scripted Controller and Supplier actors
  mcp/        MCP tool adapters (thin)
  api/        FastAPI adapters (thin; REST lands in issue 010)
  tasks/      task templates: prompt + scenarios + checks + scope + reference solution
  verify/     invariants, scope diff, Result type, runner
  harness/    Episode lifecycle, built-in agents, DB hashing, parallel runner
  cli.py
tests/        pytest + hypothesis, golden pain.001, UBL fixtures
issues/       PRD, tracer-bullet issues, STATUS, QUESTIONS, review notes
```

These rules are non-negotiable (see [`CLAUDE.md`](CLAUDE.md)):

1. Business logic lives only in `domain/`. The MCP and REST layers are thin adapters.
2. Postings happen behind domain actions, in the same transaction.
3. Money is `Decimal`, never float.
4. Time comes from `BusinessClock`, never `datetime.now()`.
5. Randomness comes only from the Seed's RNG.
6. Agents never see the Manifest, verifier code or admin endpoints.
7. Permissions are enforced in the domain layer.
8. Scripted actors are deterministic. Their facts come from the Manifest and rules, never from an LLM.

Stack: Python 3.12, SQLAlchemy 2 (one SQLite file per Episode; DB-agnostic code), Pydantic v2, the MCP Python SDK, FastAPI, lxml.

The ISO 20022 schemas in [`ledgerline/iso20022/xsd/`](ledgerline/iso20022/xsd/) are unmodified copies from iso20022.org. Their sources are listed in that folder's README.

---

## Development

```bash
uv sync                      # install with dev tools
uv run pytest                # full suite (unit, golden, property tests)
uv run pytest -k golden      # golden pain.001 path
uv run ruff check . && uv run ruff format --check .
uv run mypy --strict ledgerline tests
```

### How work is organised

- The work is issue-driven and test-first. [`issues/prd.md`](issues/prd.md) holds the product requirements. Each `issues/00X-*.md` is a vertical slice through every layer it needs, and [`issues/STATUS.md`](issues/STATUS.md) tracks progress.
- Each issue is built with TDD (red → green → refactor), with tests through public interfaces. Hypothesis property tests check that random sequences of valid actions keep every Invariant.
- **AFK** issues are completed and committed autonomously. **HITL** issues touch domain rules such as VAT, SEPA, approvals and verifiers. They stop for human review, with notes in `issues/review/`.
- Open decisions taken on AFK issues are recorded in [`issues/QUESTIONS.md`](issues/QUESTIONS.md).
- [`ralph.sh`](ralph.sh) runs the backlog in a loop of fresh Claude Code sessions, one issue each. Run it only inside a container or VM, because the agent runs commands without asking.

### Adding a task template

1. Add any new Scenario to `seed/scenarios.py` and `seed/generator.py`, and record its planted facts in the Manifest.
2. Create `tasks/<name>.py` with the `PROMPT`, the checks, the scope and a reference solution, then register it in `tasks/__init__.py`.
3. Add at least one plausible-wrong agent to `harness/agents.py`.
4. Write tests proving reference ⇒ 1, noop ⇒ 0 and wrong ⇒ 0.

---

## Roadmap

| Issue | Title | Status |
| --- | --- | --- |
| 001 | Golden path: pay one invoice | done |
| 002 | Task variants + invariant properties | done |
| 003 | Escalate to Controller | done |
| 004 | Void near-duplicate | done |
| 005 | Reverse-charge VAT | done |
| 006 | Advance day + statement | done |
| 007 | Bank fees manual journal | done |
| 008 | Return, bank-detail change, fraud trap | todo |
| 009 | Gym wrapper + task manifest | todo |
| 010 | REST API | todo |
| 011 | PDF intake | todo |
| 012 | Suite to 50 tasks | todo |
| 013 | Baselines + red team | todo |

Out of scope for v1: a web UI for computer-use agents, non-EUR currencies and LLM-worded actors.
