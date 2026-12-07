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
usage() {
  echo 'Usage: bash tools/claude-consult.sh [--read-project] [--model MODEL] [--effort LEVEL] < brief.txt' >&2
  exit 2
}

tools=""
model=claude-opus-5-5
effort=high
while [[ $# -gt 0 ]]; do
  case "$1" in
    --read-project)
      tools=Read
      shift
      ;;
    --model)
      [[ -n ${2:-} && $2 != -* ]] || usage
      model=$2
      shift 2
      ;;
    --effort)
      [[ -n ${2:-} && $2 != -* ]] || usage
      effort=$2
      shift 2
      ;;
    *) usage ;;
  esac
done
[[ ! -t 0 ]] || usage

exec claude --print --safe-mode --restricted --strict-mcp-config \
  --tools "$tools" --permission-prompts none --no-session-persistence \
  --model "$model" --effort "$effort"
