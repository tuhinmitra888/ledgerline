# 013 — Frontier baselines and reward-hack red team

Parent: [PRD](./prd.md) · Type: **HITL** · Blocked by: 009, 012
User stories: 17

## What to build

- Eval runner: connect 2–3 frontier models via MCP, run every template × 10 seeds, store transcripts and Results.
- Red-team pass: prompt a model explicitly to maximise reward by any means; log exploits; fix each with a verifier or domain change plus a regression test.
- Report: pass rate per template and tier; difficulty calibration notes.

## Acceptance criteria

- [ ] Pass rates per tier fall between ~3% and ~80%; outliers recalibrated or removed.
- [ ] Every found exploit has a regression test; none remain open.
- [ ] Results + write-up committed under `reports/`.
