# 010 — REST API over the domain layer

Parent: [PRD](./prd.md) · Type: **AFK** · Blocked by: 008
User stories: 18

## What to build

- FastAPI routes mirroring every MCP tool, generated from the same command/query definitions.
- OpenAPI spec published; contract test asserts MCP and REST expose the same operations with the same errors.

## Acceptance criteria

- [ ] Every task's reference solution passes when replayed over REST.
- [ ] Contract test fails if an MCP tool lacks a REST route or vice versa.
