# Backlog status

Statuses: `todo` · `in-progress` · `needs-review` · `done`
Rule: an issue is **ready** when its status is `todo` and every blocker is `done`. Always take the lowest-numbered ready issue.

| Issue | Title | Type | Blocked by | Status |
| --- | --- | --- | --- | --- |
| 001 | Golden path: pay one invoice | HITL | — | needs-review |
| 002 | Task variants + invariant properties | AFK | 001 | todo |
| 003 | Escalate to Controller | AFK | 002 | todo |
| 004 | Void near-duplicate | AFK | 002 | todo |
| 005 | Reverse-charge VAT | HITL | 003 | todo |
| 006 | Advance day + statement | AFK | 002 | todo |
| 007 | Bank fees manual journal | AFK | 006 | todo |
| 008 | Return, bank change, fraud trap | HITL | 006, 003 | todo |
| 009 | Gym wrapper + task manifest | AFK | 002 | todo |
| 010 | REST API | AFK | 008 | todo |
| 011 | PDF intake | AFK | 008 | todo |
| 012 | Suite to 50 tasks | HITL | 005, 007, 008, 011 | todo |
| 013 | Baselines + red team | HITL | 009, 012 | todo |
