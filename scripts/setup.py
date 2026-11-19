#!/usr/bin/env python3
"""Connect this clone to ordinary Claude Code sessions for the current user."""
import argparse
import json
import os
from pathlib import Path
import shlex
import stat
import subprocess
import tempfile

KIT = Path(__file__).resolve().parents[1]
START = "<!-- codex-delegation-kit:start -->"
END = "<!-- codex-delegation-kit:end -->"


def old_text(path):
    return path.read_text(encoding="utf-8") if path.exists() else ""


def save(path, content, executable=False):
    if path.is_symlink():
        raise SystemExit(f"Символическая ссылка требует ручной настройки: {path}")
    if old_text(path) == content and (not executable or os.access(path, os.X_OK)):
        return
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o600
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        f.write(content)
        os.fchmod(f.fileno(), mode | 0o100 if executable else mode)
    os.replace(f.name, path)


def edit_block(original, new):
    if START not in original and END not in original:
        return original + ("\n\n" if original else "") + new if new else original
    if original.count(START) != 1 or original.count(END) != 1 or original.index(START) > original.index(END):
        raise SystemExit("Проверьте границы блока codex-delegation-kit в личном CLAUDE.md.")
    before, tail = original.split(START, 1)
    _, after = tail.split(END, 1)
    return before + new.rstrip("\n") + after


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--disable", action="store_true", help="Отключить личное правило")
    args = parser.parse_args()
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or (Path.home() / ".claude")).expanduser().resolve()
    private = config / "codex-delegation-kit"
    helper = private / "read"
    source = private / "source"
    memory_path, settings_path = config / "CLAUDE.md", config / "settings.json"
    if any(p.is_symlink() for p in (private, helper, source, memory_path, settings_path)):
        raise SystemExit("Обнаружена символическая ссылка в целевых настройках. Проверьте путь перед установкой.")
    if any(c in str(helper) for c in "*?[]()\n"):
        raise SystemExit("Путь к настройкам содержит специальные символы правил разрешений Claude.")
    memory = old_text(memory_path)
    settings = json.loads(old_text(settings_path) or "{}")
    allow = settings.get("permissions", {}).get("allow", [])
    rule = f"Bash({helper} *)"
    block = ""
    if args.disable:
        if rule in allow:
            allow.remove(rule)
        if settings.get("env", {}).get("CODEX_KIT") == old_text(source).strip():
            settings["env"].pop("CODEX_KIT", None)
    else:
        subprocess.run(["bash", str(KIT / "tools/check-setup.sh")], check=True)
        if rule not in allow:
            settings.setdefault("permissions", {}).setdefault("allow", []).append(rule)
        settings.setdefault("env", {})["CODEX_KIT"] = str(KIT)
        block = f"""{START}
# Личный режим делегирования из Claude Code

@{KIT}/CLAUDE-snippet.md

Во всех моих проектах по умолчанию делегируй исполнительскую часть работы в OpenAI Codex. Я разрешаю передавать ему поручение и нужные для задачи фрагменты рабочих файлов. Соблюдай ограничения проекта. Не передавай секреты, ключи или данные входа. Если я говорю «без Codex» или отключаю связку для проекта, выполняй задачу в Claude в указанных границах.

Для поиска, сравнения и анализа файлов сначала запусти из текущего проекта именно эту личную команду Bash с одним аргументом, даже для небольшого набора файлов:
```bash
{shlex.quote(str(helper))} 'самодостаточное поручение с целью и нужными путями'
```
Команда принимает текст, запускает Codex на чтение и возвращает ответ. Проверь ключевые факты и ответь мне. Для правок используй основной скрипт набора и разрешения текущего проекта. Публикация и внешние действия требуют согласия пользователя. На короткие вопросы из известного контекста отвечай прямо.
{END}
"""
    updated_memory = edit_block(memory, block)
    if not args.disable:
        save(helper, (KIT / "tools/read-task.py").read_text(encoding="utf-8"), executable=True)
        save(source, str(KIT) + "\n")
    if settings or settings_path.exists():
        save(settings_path, json.dumps(settings, indent=2, ensure_ascii=False) + "\n")
    save(memory_path, updated_memory)
    print(("Отключено." if args.disable else "Подключено для всех проектов.") + " Откройте новый сеанс Claude Code.")


if __name__ == "__main__":
    main()
