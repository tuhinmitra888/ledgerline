#!/usr/bin/env bash
# AFK loop: runs one fresh Claude Code session per issue until review, stuck, or done.
# Run inside a dev container or a VM (the agent runs commands without asking).
# Usage: ./ralph.sh [max_iterations]
set -euo pipefail

MAX=${1:-10}
PROMPT='Work the backlog as described in CLAUDE.md, "Working the backlog". Do exactly one issue, then print the final STATUS line.'

for i in $(seq 1 "$MAX"); do
  echo "=== iteration $i/$MAX ==="
  OUT=$(claude -p "$PROMPT" \
    --permission-mode acceptEdits \
    --allowedTools "Read,Write,Edit,Glob,Grep,Bash(uv *),Bash(git add *),Bash(git commit *),Bash(git status*),Bash(git diff*),Bash(mkdir *),Bash(ls *)" \
    2>&1 | tee -a ralph.log)

  STATUS=$(printf '%s\n' "$OUT" | grep -E '^STATUS: ' | tail -1 || true)
  echo ">>> ${STATUS:-STATUS: missing}"

  case "$STATUS" in
    "STATUS: CONTINUE") continue ;;
    "STATUS: ALL_DONE") echo "Backlog complete."; exit 0 ;;
    "STATUS: NEEDS_REVIEW"*) echo "Waiting for your review. See issues/review/."; exit 0 ;;
    "STATUS: STUCK"*) echo "Stuck. See issues/QUESTIONS.md."; exit 1 ;;
    *) echo "No status line; stopping to be safe."; exit 1 ;;
  esac
done
echo "Hit max iterations."
