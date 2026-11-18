#!/usr/bin/env bash
# Запуск модели Codex как исполнителя основной сессии Claude.
# Правила выбора модели и постановки задачи — в README.md набора,
# повторяющиеся задачи — маршруты в ../routes/.
#
# Использование:
#   codex-run.sh [-p ROUTE] [-m MODEL] [-e EFFORT] -o OUT.md -f BRIEF.md [-s SANDBOX] [-w] [-C DIR] [-t SEC] [-k] [-V MODEL/EFFORT]
#   codex-run.sh -R THREAD_ID -o OUT.md -f FIX.md [-m MODEL] [-e EFFORT] [-t SEC]
#   codex-run.sh -m MODEL -e EFFORT -o OUT.md -r uncommitted|base:BRANCH|commit:SHA [-C DIR] [-t SEC]
#
#   -p  маршрут ../routes/<ROUTE>/card.md (+ SKILL.md в запрос) или ../routes/<ROUTE>.md: задаёт model, effort, sandbox, search, keep, review, check; флаги ниже его перекрывают
#   -m  модель: gpt-6-luna, gpt-6.1-terra, gpt-6.2-sol, gpt-6.2-astra
#   -e  effort: low|medium|high|xhigh|max (ultra запрещён: он сам раздаёт подзадачи)
#   -o  файл итогового ответа; рядом OUT.md.log с событиями и OUT.review.md, если было ревью
#   -f  файл поручения; спереди добавляется worker-preamble.md (кроме -R)
#   -s  песочница: read-only (по умолчанию), workspace-write или danger-full-access (без ограничений: браузер, запуск браузеров и серверов, запись вне -C; только по разрешению пользователя на запуск)
#   -w  живой веб-поиск
#   -C  рабочая папка, по умолчанию текущая
#   -t  таймаут в секундах, по умолчанию 1200
#   -k  сохранить сессию, чтобы потом продолжить её через -R (в маршруте — keep: да)
#   -R  продолжить сохранённую сессию: поручение — замечание или следующий шаг
#   -V  после успешного запуска отдать результат ревьюеру, например gpt-6.2-sol/medium; «нет» отключает ревью маршрута
#   -r  встроенное ревью изменений без вводной и контекста; ревью с контекстом — через -f
#
# Каждый запуск дописывается в ../runs.jsonl. Оценку приёмки ставит verdict.sh.

set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
# CODEX_RUNS — другой журнал, например для разового экзамена моделей.
runs="${CODEX_RUNS:-$here/../runs.jsonl}"
route="" skill="" check="" model="" effort="" out="" brief="" sandbox="" search="" dir="$PWD" limit=1200 review="" keep="" resume="" reviewer=""

while getopts "p:m:e:o:f:s:wC:t:r:kR:V:" opt; do
  case "$opt" in
    p) route="$OPTARG" ;;
    m) model="$OPTARG" ;;
    e) effort="$OPTARG" ;;
    o) out="$OPTARG" ;;
    f) brief="$OPTARG" ;;
    s) sandbox="$OPTARG" ;;
    w) search="yes" ;;
    C) dir="$OPTARG" ;;
    t) limit="$OPTARG" ;;
    r) review="$OPTARG" ;;
    k) keep="yes" ;;
    R) resume="$OPTARG" ;;
    V) reviewer="$OPTARG" ;;
    *) exit 2 ;;
  esac
done

die() { echo "codex-run: $*" >&2; exit 2; }

# Значение маршрута — строка «ключ: значение» в начале карточки; флаги командной строки важнее.
if [ -z "$model" ] && [ -f "$here/../.local/model" ]; then
  model="$(tr -d '\r' < "$here/../.local/model")"
fi

if [ -n "$route" ]; then
  # Маршрут-папка: card.md со значениями и SKILL.md — методичка, которая идёт в запрос.
  if [ -f "$here/../routes/$route/card.md" ]; then
    card="$here/../routes/$route/card.md"
    [ -f "$here/../routes/$route/SKILL.md" ] && skill="$here/../routes/$route/SKILL.md"
    # CODEX_SKILL — другая версия методички, например вариант на экзамене.
    [ -z "${CODEX_SKILL:-}" ] || skill="$CODEX_SKILL"
  else
    card="$here/../routes/$route.md"
  fi
  [ -f "$card" ] || die "нет маршрута $card"
  field() { sed -n "s/^$1: *//p" "$card" | head -1 | tr -d '\r'; }
  model="${model:-$(field model)}"
  effort="${effort:-$(field effort)}"
  sandbox="${sandbox:-$(field sandbox)}"
  [ -n "$search" ] || { [ "$(field search)" = "да" ] && search="yes"; } || true
  reviewer="${reviewer:-$(field review)}"
  check="$(field check)"
  [ -n "$keep" ] || { [ "$(field keep)" = "да" ] && keep="yes"; } || true
fi
sandbox="${sandbox:-read-only}"
[ "$reviewer" = "нет" ] && reviewer=""

[ -n "$model" ] && [ -n "$out" ] || die "укажите модель в .local/model, через -m или в маршруте и задайте -o"
[ -n "$effort" ] || [ -n "$resume" ] || die "нужен -e (или -p)"
case "${effort:-low}" in low|medium|high|xhigh|max) ;; *) die "effort $effort не поддерживается" ;; esac
case "$sandbox" in read-only|workspace-write|danger-full-access) ;; *) die "песочница $sandbox не разрешена" ;; esac
[ -n "$brief" ] || [ -n "$review" ] || die "нужен -f или -r"
[ -n "$brief" ] && [ -n "$review" ] && die "-f и -r вместе не работают: ревью с контекстом ставь через -f"
[ -z "$brief" ] || [ -f "$brief" ] || die "нет файла $brief"

# Codex Desktop кладёт CLI в папку с хешем; берём самый свежий, если CODEX_BIN не задан.
codex="${CODEX_BIN:-}"
if [ -z "$codex" ]; then
  codex="$(command -v codex 2>/dev/null || true)"
  [ -n "$codex" ] || codex="$(ls -t "${LOCALAPPDATA:-$HOME/AppData/Local}"/OpenAI/Codex/bin/*/codex.exe 2>/dev/null | head -1 || true)"
fi
[ -n "$codex" ] || die "codex не найден, задай CODEX_BIN"

python_bin="$(command -v python3 || command -v python || true)"
[ -n "$python_bin" ] || die "нужен Python 3"
"$python_bin" -c 'import sys; sys.exit(sys.version_info < (3, 6))' || die "нужен Python 3.6 или новее"
timeout_bin="$(command -v timeout || command -v gtimeout || true)"
[ -n "$timeout_bin" ] || die "нужен timeout или gtimeout (на macOS: brew install coreutils)"

# Абсолютные пути: в режиме ревью Codex запускается из другой папки.
abs() { mkdir -p "$(dirname "$1")"; echo "$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"; }
out="$(abs "$out")"
# Короткое имя Windows (PETRYA~1) ломает песочницу записи Codex: переводим рабочую папку в полное.
dir="$(cd "$dir" && pwd)"
command -v cygpath >/dev/null && dir="$(cygpath -l -m "$dir")"
[ -z "$brief" ] || brief="$(abs "$brief")"

# Один запуск Codex. Аргументы: роль (work|review), модель, effort, файл ответа, режим (new|resume|builtin), поручение на stdin.
run_once() {
  local role="$1" m="$2" e="$3" answer="$4" mode="$5"
  local id; id="$(date +%Y%m%d-%H%M%S)-$RANDOM"
  local args=(--json -m "$m" --skip-git-repo-check -o "$answer")
  [ -n "$e" ] && args+=(-c "model_reasoning_effort=\"$e\"")
  rm -f "$answer"
  local start=$SECONDS code
  set +e
  case "$mode" in
    new)
      [ "$keep" = "yes" ] || args+=(--ephemeral)
      local s=(); [ "$search" = "yes" ] && [ "$role" = "work" ] && s=(--search)
      "$timeout_bin" "$limit" "$codex" ${s[@]+"${s[@]}"} exec "${args[@]}" -s "$sandbox" -C "$dir" - > "$answer.log" 2>&1 ;;
    resume)
      "$timeout_bin" "$limit" "$codex" exec resume "${args[@]}" "$resume" - > "$answer.log" 2>&1 ;;
    builtin)
      (cd "$dir" && "$timeout_bin" "$limit" "$codex" exec review "${args[@]}" --ephemeral -c 'sandbox_mode="read-only"' "${scope[@]}" < /dev/null) > "$answer.log" 2>&1 ;;
  esac
  code=$?
  set -e
  local sec=$((SECONDS - start)) status=ok
  if [ "$code" -eq 124 ]; then status=timeout
  elif [ "$code" -ne 0 ]; then status=error
  elif [ ! -s "$answer" ]; then status=empty; code=3
  fi
  local thread inp outp cached bytes
  thread="$(grep -o '"thread_id":"[^"]*"' "$answer.log" | head -1 | cut -d'"' -f4 || true)"
  inp="$(grep -o '"input_tokens":[0-9]*' "$answer.log" | tail -1 | cut -d: -f2 || true)"
  outp="$(grep -o '"output_tokens":[0-9]*' "$answer.log" | tail -1 | cut -d: -f2 || true)"
  cached="$(grep -o '"cached_input_tokens":[0-9]*' "$answer.log" | tail -1 | cut -d: -f2 || true)"
  bytes=0; [ -f "$answer" ] && bytes="$(wc -c < "$answer" | tr -d ' ')"
  # Несохранённую сессию продолжить нельзя: её ID не показываем.
  [ "$keep" = "yes" ] || [ "$mode" = "resume" ] || thread=""
  "$python_bin" - "$runs" "$id" "$role" "${route:-}" "$m" "${e:-}" "$sandbox" "${search:-}" "$mode" "$status" "$sec" "${inp:-0}" "${cached:-0}" "${outp:-0}" "$bytes" "${thread:-}" "${brief:-}" "$answer" <<'PY'
import json, sys, datetime
k = "file id role route model effort sandbox search mode status sec in_tokens cached_tokens out_tokens answer_bytes thread brief answer".split()
r = dict(zip(k, sys.argv[1:]))
path = r.pop("file")
for n in ("sec", "in_tokens", "cached_tokens", "out_tokens", "answer_bytes"):
    r[n] = int(r[n] or 0)
r["ts"] = datetime.datetime.now().isoformat(timespec="seconds")
with open(path, "a", encoding="utf-8") as f:
    f.write(json.dumps(r, ensure_ascii=False) + "\n")
PY
  echo "codex-run: $role $status run=$id ${route:+route=$route }model=$m${e:+/$e} ${sec}s tokens=in ${inp:-?} (cached ${cached:-?})/out ${outp:-?} answer=${bytes}B${thread:+ thread=$thread} out=$answer"
  [ "$status" = ok ] || echo "codex-run: подробности в $answer.log" >&2
  return "$code"
}

if [ -n "$review" ]; then
  case "$review" in
    uncommitted) scope=(--uncommitted) ;;
    base:*) scope=(--base "${review#base:}") ;;
    commit:*) scope=(--commit "${review#commit:}") ;;
    *) die "ревью: uncommitted, base:BRANCH или commit:SHA" ;;
  esac
  run_once work "$model" "$effort" "$out" builtin
  exit
fi

if [ -n "$resume" ]; then
  run_once work "$model" "$effort" "$out" resume < "$brief"
else
  # Поручение идёт через stdin из файла: закрытый ввод не даёт CLI зависнуть, длина не упирается в командную строку.
  # Методичка маршрута — частью запроса: прочитанный инструментом файл модель считает данными.
  # Вводная кончается заголовком «# Поручение»: методичку ставим перед ним, без frontmatter SKILL.md.
  { if [ -n "$skill" ]; then
      sed '$d' "$here/worker-preamble.md"
      printf '# Методичка маршрута %s\n\n' "$route"
      # {{TOOLS}} в методичке — путь к этой папке: исполнитель запускает отсюда проверочные скрипты.
      awk 'NR==1 && /^---\r?$/ {f=1; next} f && /^---\r?$/ {f=0; next} !f' "$skill" \
        | sed "s|{{TOOLS}}|$(cygpath -m "$here" 2>/dev/null || echo "$here")|g"
      printf '\n---\n\n# Поручение\n'
    else
      cat "$here/worker-preamble.md"; echo
    fi
    cat "$brief"; } | run_once work "$model" "$effort" "$out" new
fi

# Механическая проверка ответа по полю check маршрута: строка итога в вывод, подробности рядом с ответом.
if [ "$check" = "quote-check" ] && [ -s "$out" ]; then
  "$python_bin" -X utf8 "$here/quote-check.py" "$out" || echo "codex-run: quote-check не выполнен"
fi
if [ "$check" = "cite-check" ] && [ -s "$out" ] && [ -f "$here/cite-check.py" ]; then
  # Код 1 — найдены проблемные ссылки (итог уже напечатан), 2 и выше — проверка не удалась.
  "$python_bin" -X utf8 "$here/cite-check.py" --summary "$out" -C "$dir" || [ $? -eq 1 ] || echo "codex-run: cite-check не выполнен"
fi

# Ревью по критериям поручения: ревьюер видит поручение и ответ исполнителя, правок не делает.
if [ -n "$reviewer" ]; then
  rout="${out%.md}.review.md"
  { cat "$here/reviewer-preamble.md"
    printf '\n## Поручение исполнителю\n\n'; cat "$brief"
    printf '\n\n## Ответ исполнителя\n\n'; cat "$out"; } \
    | sandbox=read-only keep="" search="" run_once review "${reviewer%%/*}" "${reviewer#*/}" "$rout" new || true
fi
