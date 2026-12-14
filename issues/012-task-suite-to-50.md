# 012 — Grow the task suite to 50 templates

Parent: [PRD](./prd.md) · Type: **HITL** (review each verifier) · Blocked by: 005, 007, 008, 011
User stories: 19

## What to build

- Fill the four tiers (single action 10, multi-step 15, judgement 15, multi-turn long 10) by combining existing Scenarios; add early-payment discounts and partial payments/credit-note netting as new Scenarios.
- Each template: prompt, scenarios, verifier, reference solution, at least one "plausible wrong" solution test.

## Acceptance criteria

- [ ] 50 templates, each ≥ 20 variants passing reference ⇒ 1, noop ⇒ 0, plausible-wrong ⇒ 0.
- [ ] `tasks.json` lists tier and tools for all 50.
