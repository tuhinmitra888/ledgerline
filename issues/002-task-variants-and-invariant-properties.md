# 002 — Task variants and invariant property tests

Parent: [PRD](./prd.md) · Type: **AFK** · Blocked by: 001
User stories: 13, 15, 20

## What to build

- Generator varies names, amounts, dates, IBANs, supplier count (5–30) and noise invoices (not due, already paid) per Seed; Canonical seed stays fixed.
- `pay_one_invoice` becomes `pay_due_invoices`: pay exactly the due, in-limit invoices; leave the rest.
- Invariant 6 (no out-of-scope mutation) implemented via before/after diff against the task's declared scope.
- Hypothesis property test: random valid action sequences keep Invariants 1–5.
- Parallel runner: N episodes concurrently, each its own SQLite file.

## Acceptance criteria

- [ ] Reference solution scores 1 on 100 random seeds; do-nothing scores 0.
- [ ] Paying a not-yet-due invoice scores 0 (scope breach).
- [ ] Property test runs 500 examples green.
- [ ] 100 episodes run in parallel with no cross-contamination.
