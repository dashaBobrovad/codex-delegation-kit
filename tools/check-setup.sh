#!/usr/bin/env bash
# Проверяет только наличие локальных команд.
set -u
missing=0
check() {
  local label="$1"
  shift
  local candidate
  for candidate in "$@"; do
    if command -v "$candidate" >/dev/null 2>&1; then
      printf 'OK  %s (%s)\n' "$label" "$candidate"
      return
    fi
  done
  printf 'Нет команды для %s\n' "$label" >&2
  missing=1
}
check 'Claude Code' claude
if [ -n "${CODEX_BIN:-}" ]; then
  check 'Codex CLI' "$CODEX_BIN"
else
  check 'Codex CLI' codex
fi
python_bin="$(command -v python3 || command -v python || true)"
if [ -n "$python_bin" ] && "$python_bin" -c 'import sys; sys.exit(sys.version_info < (3, 6))'; then
  printf 'OK  Python 3.6+\n'
else
  printf 'Нужен Python 3.6+\n' >&2
  missing=1
fi
check 'GNU timeout (на macOS доступен в coreutils)' timeout gtimeout
exit "$missing"
