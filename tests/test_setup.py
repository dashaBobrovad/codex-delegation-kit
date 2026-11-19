import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("kit_setup", ROOT / "scripts/setup.py")
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


class SetupTests(unittest.TestCase):
    def test_managed_update_preserves_unrelated_instructions(self):
        original = "before\n" + setup.START + "\nold\n" + setup.END + "\nafter\n"
        block = setup.managed_block(Path("/kit"), Path("/config/read"))
        updated = setup.edit_block(original, block)
        self.assertTrue(updated.startswith("before\n"))
        self.assertTrue(updated.endswith("\nafter\n"))
        self.assertEqual(setup.edit_block(updated, block), updated)
        self.assertIn("@/kit/CLAUDE-snippet.md", updated)
        self.assertIn("два основных включения Claude", updated)

    def test_malformed_markers_are_rejected(self):
        for original in (setup.START, setup.END, setup.END + setup.START, setup.START * 2 + setup.END):
            with self.subTest(original=original), self.assertRaises(SystemExit):
                setup.edit_block(original, "replacement")

    def test_setup_is_idempotent_and_preserves_other_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory).resolve()
            settings = {"permissions": {"allow": ["Read(/project/**)"], "deny": ["Bash(rm *)"]}, "env": {"EXISTING_SETTING": "keep"}, "custom": {"value": True}}
            (config / "settings.json").write_text(json.dumps(settings))
            (config / "CLAUDE.md").write_text("Personal instruction.\n")
            env = dict(os.environ, CLAUDE_CONFIG_DIR=directory, PYTHONDONTWRITEBYTECODE="1")
            command = [sys.executable, "-B", str(ROOT / "scripts/setup.py")]
            subprocess.run(command, env=env, check=True, capture_output=True)
            first = {p.relative_to(config): p.read_bytes() for p in config.rglob("*") if p.is_file()}
            subprocess.run(command, env=env, check=True, capture_output=True)
            second = {p.relative_to(config): p.read_bytes() for p in config.rglob("*") if p.is_file()}
            self.assertEqual(first, second)
            updated = json.loads((config / "settings.json").read_text())
            self.assertEqual(updated["custom"], settings["custom"])
            self.assertEqual(updated["permissions"]["deny"], settings["permissions"]["deny"])
            self.assertIn("Read(/project/**)", updated["permissions"]["allow"])
            self.assertEqual(updated["env"]["EXISTING_SETTING"], "keep")
            self.assertEqual(updated["env"]["CODEX_KIT"], str(ROOT))
            memory = (config / "CLAUDE.md").read_text()
            self.assertTrue(memory.startswith("Personal instruction.\n"))
            self.assertIn(setup.managed_block(ROOT, config / "codex-delegation-kit/read").rstrip(), memory)
            self.assertEqual((config / "codex-delegation-kit/read").read_bytes(), (ROOT / "tools/read-task.py").read_bytes())
            self.assertTrue(os.access(config / "codex-delegation-kit/read", os.X_OK))

    def test_implementation_route_keeps_one_writable_session_without_reviewer(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            capture = work / "calls.jsonl"
            fake = work / "fake-codex"
            fake.write_text("#!" + sys.executable + "\n" +
                "import json, os, pathlib, sys\n"
                "args = sys.argv[1:]\n"
                "brief = sys.stdin.read()\n"
                "with open(os.environ['FAKE_CAPTURE'], 'a') as stream:\n"
                "    stream.write(json.dumps({'args': args, 'brief': brief}) + '\\n')\n"
                "pathlib.Path(args[args.index('-o') + 1]).write_text('fixture result')\n"
                "print('{\"thread_id\":\"fixture-thread\"}')\n"
                "print('{\"input_tokens\":1,\"output_tokens\":1}')\n")
            fake.chmod(0o700)
            brief = work / "brief.md"
            brief.write_text("Implement the authorized change using the supplied reference.")
            env = dict(os.environ, CODEX_BIN=str(fake), CODEX_RUNS=str(work / "runs.jsonl"), FAKE_CAPTURE=str(capture))
            command = ["bash", str(ROOT / "tools/codex-run.sh"), "-p", "implementation", "-C", str(work), "-o", str(work / "answer.md"), "-f", str(brief)]
            result = subprocess.run(command, env=env, check=True, capture_output=True, text=True)
            calls = [json.loads(line) for line in capture.read_text().splitlines()]
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0]["args"][0], "exec")
            self.assertEqual(calls[0]["args"][calls[0]["args"].index("-s") + 1], "workspace-write")
            self.assertNotIn("--ephemeral", calls[0]["args"])
            self.assertNotIn("--search", calls[0]["args"])
            self.assertIn("thread=fixture-thread", result.stdout)
            self.assertIn("визуальный эталон Claude", calls[0]["brief"])
            runs = [json.loads(line) for line in (work / "runs.jsonl").read_text().splitlines()]
            self.assertEqual([run["role"] for run in runs], ["work"])
            brief.write_text("Fix only the reported issue.")
            subprocess.run(["bash", str(ROOT / "tools/codex-run.sh"), "-R", "fixture-thread", "-C", str(work), "-o", str(work / "fixed.md"), "-f", str(brief)], env=env, check=True, capture_output=True)
            calls = [json.loads(line) for line in capture.read_text().splitlines()]
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[1]["args"][:2], ["exec", "resume"])
            self.assertIn("fixture-thread", calls[1]["args"])
            self.assertEqual(calls[1]["brief"], "Fix only the reported issue.")

    def test_symlink_target_is_rejected_without_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory).resolve()
            target = config / "outside.md"
            target.write_text("Keep this content.")
            (config / "CLAUDE.md").symlink_to(target)
            result = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/setup.py")], env=dict(os.environ, CLAUDE_CONFIG_DIR=directory), capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(target.read_text(), "Keep this content.")
            self.assertFalse((config / "settings.json").exists())


if __name__ == "__main__":
    unittest.main()
