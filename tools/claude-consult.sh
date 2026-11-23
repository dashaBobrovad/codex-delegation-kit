#!/usr/bin/env bash
# One consultation. Read the brief from stdin and return Claude's stdout/status.
set -eu
tools=""
if [[ ${1:-} == --read-project ]]; then
  tools=Read
  shift
fi
if [[ $# != 0 || -t 0 ]]; then
  echo 'Usage: bash tools/claude-consult.sh [--read-project] < brief.txt' >&2
  exit 2
fi
exec claude --print --safe-mode --restricted --strict-mcp-config \
  --tools "$tools" --permission-prompts none --no-session-persistence
