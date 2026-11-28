#!/usr/bin/env bash
# One consultation. Read the brief from stdin and return Claude's stdout/status.
set -eu
# Enforce the shared policy before reading stdin or resolving/starting Claude.
policy_python=/usr/bin/python3
policy_script="${BASH_SOURCE[0]%/*}/claude-policy.py"
if [[ ! -x "$policy_python" || ! -f "$policy_script" ]]; then
  echo 'Claude policy check unavailable; refusing to invoke Claude.' >&2
  exit 77
fi
policy_output=$("$policy_python" -I "$policy_script" status 2>/dev/null) || {
  echo 'Claude policy check failed; refusing to invoke Claude.' >&2
  exit 77
}
if [[ "$policy_output" != *'ALLOWED'* ]]; then
  echo 'Claude is not authorized by the current per-user policy.' >&2
  exit 77
fi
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
