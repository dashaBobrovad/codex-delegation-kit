import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ConsultTests(unittest.TestCase):
    def test_codex_setup_updates_active_instructions_only(self):
        for active in ("AGENTS.md", "AGENTS.override.md"):
            with self.subTest(active=active), tempfile.TemporaryDirectory() as directory:
                config = Path(directory)
                base = config / "AGENTS.md"
                base.write_text("Original base instructions.\n")
                path = config / active
                original = "Existing personal rule.\n"
                path.write_text(original)
                env = dict(os.environ, CODEX_HOME=directory, CLAUDE_CONFIG_DIR=str(config / "claude"))
                cmd = [sys.executable, str(ROOT / "scripts/setup.py"), "--codex"]
                subprocess.run(cmd, env=env, check=True, capture_output=True)
                installed = path.read_text()
                self.assertIn(str(ROOT / "tools/claude-consult.sh"), installed)
                self.assertTrue(installed.startswith(original))
                subprocess.run(cmd, env=env, check=True, capture_output=True)
                self.assertEqual(path.read_text(), installed)
                subprocess.run(cmd + ["--disable"], env=env, check=True, capture_output=True)
                self.assertEqual(path.read_text().strip(), original.strip())
                if active != base.name:
                    self.assertEqual(base.read_text(), "Original base instructions.\n")
                self.assertFalse((config / "claude").exists())

    def test_one_cli_call_without_gui_even_on_auth_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            fake = work / "claude"
            fake.write_text("#!" + sys.executable + "\n"
                            "import json, os, sys\n"
                            "print(json.dumps([sys.argv[1:], sys.stdin.read()]))\n"
                            "sys.exit(int(os.environ['STATUS']))\n")
            fake.chmod(0o700)
            for status, options, tools in [(0, [], ""), (1, [], ""), (0, ["--read-project"], "Read")]:
                env = dict(os.environ, PATH=directory, STATUS=str(status))
                cmd = ["/bin/bash", str(ROOT / "tools/claude-consult.sh")] + options
                run = subprocess.run(cmd, env=env, input="Only this brief.", text=True, capture_output=True)
                self.assertEqual(run.returncode, status, run.stderr)
                args, brief = json.loads(run.stdout)
                self.assertEqual(brief, "Only this brief.")
                self.assertIn("--print", args)
                self.assertIn("--safe-mode", args)
                self.assertIn("--strict-mcp-config", args)
                self.assertEqual(args[args.index("--tools") + 1], tools)
