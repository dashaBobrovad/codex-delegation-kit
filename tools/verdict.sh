#!/usr/bin/env bash
# Оценка приёмки запуска для ../runs.jsonl.
# Использование: verdict.sh RUN_ID принято|поправлено|переделано|отклонено ["коротко почему"]
#   принято     — взято как есть
#   поправлено  — понадобилась одна коррекция или моя правка
#   переделано  — пришлось перезапустить или сделать самому
#   отклонено   — результат не пригодился

set -euo pipefail
[ $# -ge 2 ] || { sed -n '3,7p' "$0" >&2; exit 2; }
case "$2" in принято|поправлено|переделано|отклонено) ;; *) echo "verdict: неизвестная оценка $2" >&2; exit 2 ;; esac

here="$(cd "$(dirname "$0")" && pwd)"
runs="${CODEX_RUNS:-$here/../runs.jsonl}"
python_bin="$(command -v python3 || command -v python)"
grep -Fq -- "\"id\": \"$1\"" "$runs" || { echo "verdict: запуск $1 не найден" >&2; exit 2; }
"$python_bin" - "$runs" "$1" "$2" "${3:-}" <<'PY'
import json, sys, datetime
path, run, verdict, note = sys.argv[1:]
r = {"verdict_for": run, "verdict": verdict, "note": note, "ts": datetime.datetime.now().isoformat(timespec="seconds")}
with open(path, "a", encoding="utf-8") as f:
    f.write(json.dumps(r, ensure_ascii=False) + "\n")
PY
echo "verdict: $1 → $2"
