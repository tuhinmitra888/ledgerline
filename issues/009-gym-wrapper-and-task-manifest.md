# 009 — Gym wrapper and task manifest

Parent: [PRD](./prd.md) · Type: **AFK** · Blocked by: 002
User stories: 12, 13, 16

## What to build

- `ledgerline.gym`: `env = Ledgerline(task, seed)`, `env.reset() -> observation`, `env.step(tool_call) -> (observation, done)`, `env.score() -> Result`.
- `tasks.json`: every Task template with id, description, difficulty tier, tools allowed, scenarios.
- Docker image: one container serves MCP for one Episode; health check.

## Acceptance criteria

- [ ] Reference solutions replayed through `step` score identically to direct runs.
- [ ] `tasks.json` generated from code and checked in CI.
- [ ] `docker run ledgerline --task pay_due_invoices --seed 7` exposes MCP and exits with Result JSON on `score`.
