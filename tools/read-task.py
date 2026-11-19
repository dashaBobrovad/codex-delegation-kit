#!/usr/bin/env python3
"""One read-only assignment from a Claude session. The only argument is the brief."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

if len(sys.argv) != 2 or not sys.argv[1].strip():
    sys.exit("Нужно одно текстовое поручение.")
kit = Path(Path(__file__).with_name("source").read_text(encoding="utf-8").strip())
with tempfile.TemporaryDirectory(prefix="codex-read-") as temp_dir:
    directory = Path(temp_dir)
    brief, answer = directory / "brief.md", directory / "answer.md"
    brief.write_text(
        "Прочитай только рабочие файлы в текущем проекте, нужные для поручения. "
        "Не читай секреты, ключи или данные входа. Не используй внешние сервисы "
        "и не изменяй файлы. Ответь по результатам проверки.\n\n" + sys.argv[1],
        encoding="utf-8",
    )
    result = subprocess.run([
        "bash", str(kit / "tools/codex-run.sh"), "-s", "read-only", "-e", "medium",
        "-C", os.getcwd(), "-t", "180", "-f", str(brief), "-o", str(answer)
    ], stdout=sys.stderr)
    if result.returncode:
        sys.exit(result.returncode)
    sys.stdout.write(answer.read_text(encoding="utf-8"))
