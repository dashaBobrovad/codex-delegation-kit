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
                config = Path(directory) / "codex home"
                config.mkdir()
                base = config / "AGENTS.md"
                base.write_text("Original base instructions.\n")
                path = config / active
                original = "Existing personal rule.\n"
                path.write_text(original)
                env = dict(os.environ, CODEX_HOME=str(config), CLAUDE_CONFIG_DIR=str(config / "claude"))
                env["HOME"] = str(config / "home")
                Path(env["HOME"]).mkdir()
                hook_settings = {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "notchbuddy start"}]}], "OtherEvent": [{"hooks": [{"type": "command", "command": "keep me"}]}]}}
                (config / "hooks.json").write_text(json.dumps(hook_settings))
                cmd = [sys.executable, str(ROOT / "scripts/setup.py"), "--codex"]
                subprocess.run(cmd, env=env, check=True, capture_output=True)
                installed = path.read_text()
                self.assertIn(str(ROOT / "tools/claude-consult.sh"), installed)
                self.assertIn("не запускай Claude CLI/helper, auth/status, GUI, браузер", installed)
                self.assertIn("подтверди новый режим", installed)
                self.assertIn("Можно использовать Claude", installed)
                hooks = json.loads((config / "hooks.json").read_text())["hooks"]
                self.assertEqual(hooks["OtherEvent"], hook_settings["hooks"]["OtherEvent"])
                self.assertEqual(hooks["SessionStart"][0], hook_settings["hooks"]["SessionStart"][0])
                self.assertTrue(any(str(ROOT / "tools/claude-policy.py") in entry["hooks"][0]["command"] for entry in hooks["SessionStart"][1:]))
                groups = hooks["SessionStart"]
                own_group = next(group for group in groups if any(str(ROOT / "tools/claude-policy.py") in h.get("command", "") for h in group["hooks"]))
                own_group["hooks"].append({"type": "command", "command": "keep sibling"})
                (config / "hooks.json").write_text(json.dumps({"hooks": hooks}))
                self.assertTrue(installed.startswith(original))
                subprocess.run(cmd, env=env, check=True, capture_output=True)
                self.assertEqual(path.read_text(), installed)
                hooks_after = json.loads((config / "hooks.json").read_text())["hooks"]
                self.assertEqual(sum(str(ROOT / "tools/claude-policy.py") in item.get("command", "") for group in hooks_after["SessionStart"] for item in group.get("hooks", [])), 1)
                self.assertTrue(any(item.get("command") == "keep sibling" for group in hooks_after["SessionStart"] for item in group.get("hooks", [])))
                subprocess.run(cmd + ["--disable"], env=env, check=True, capture_output=True)
                self.assertEqual(path.read_text().strip(), original.strip())
                disabled_hooks = json.loads((config / "hooks.json").read_text())["hooks"]
                self.assertEqual(disabled_hooks["OtherEvent"], hook_settings["hooks"]["OtherEvent"])
                self.assertEqual(disabled_hooks["SessionStart"][0], hook_settings["hooks"]["SessionStart"][0])
                self.assertTrue(any(item.get("command") == "keep sibling" for group in disabled_hooks["SessionStart"] for item in group.get("hooks", [])))
                if active != base.name:
                    self.assertEqual(base.read_text(), "Original base instructions.\n")
                self.assertFalse((config / "claude").exists())

    def test_codex_setup_can_initialize_shared_policy_blocked(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory) / "home"
            home.mkdir()
            env = dict(os.environ, CODEX_HOME=directory, HOME=str(home))
            subprocess.run([sys.executable, str(ROOT / "scripts/setup.py"), "--codex", "--claude-policy", "blocked"], env=env, check=True, capture_output=True)
            policy = json.loads((home / ".local/state/codex-delegation-kit/claude-policy.json").read_text())
            self.assertEqual(policy["policy"], "blocked")
            subprocess.run([sys.executable, str(ROOT / "scripts/setup.py"), "--codex"], env=env, check=True, capture_output=True)
            self.assertEqual(json.loads((home / ".local/state/codex-delegation-kit/claude-policy.json").read_text())["policy"], "blocked")

    def test_malformed_hook_configuration_is_preserved_and_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            original = '{"hooks":{"PreToolUse":"keep this malformed value"}}'
            (home / "hooks.json").write_text(original)
            agents = home / "AGENTS.md"
            agents.write_text("unchanged\n")
            result = subprocess.run([sys.executable, str(ROOT / "scripts/setup.py"), "--codex"], env=dict(os.environ, CODEX_HOME=directory, HOME=directory), capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual((home / "hooks.json").read_text(), original)
            self.assertEqual(agents.read_text(), "unchanged\n")

    def test_disable_cannot_change_policy_in_same_command(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / "AGENTS.md").write_text("existing\n")
            result = subprocess.run([sys.executable, str(ROOT / "scripts/setup.py"), "--codex", "--disable", "--claude-policy", "allowed"], env=dict(os.environ, CODEX_HOME=directory, HOME=directory), capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual((home / "AGENTS.md").read_text(), "existing\n")

    def test_one_cli_call_without_gui_even_on_auth_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            fake = work / "claude"
            fake.write_text("#!" + sys.executable + "\n"
                            "import json, os, sys\n"
                            "print(json.dumps([sys.argv[1:], sys.stdin.read()]))\n"
                            "sys.exit(int(os.environ['STATUS']))\n")
            fake.chmod(0o700)
            Path(work / "home").mkdir()
            subprocess.run([sys.executable, str(ROOT / "tools/claude-policy.py"), "allowed"], env=dict(os.environ, HOME=str(work / "home")), check=True, capture_output=True)
            cases = [
                (0, [], "", "claude-opus-5-5", "high"),
                (1, [], "", "claude-opus-5-5", "high"),
                (0, ["--read-project"], "Read", "claude-opus-5-5", "high"),
                (0, ["--model", "claude-sonnet-5-5"], "", "claude-sonnet-5-5", "high"),
                (0, ["--effort", "medium"], "", "claude-opus-5-5", "medium"),
                (0, ["--effort", "low", "--read-project", "--model", "sonnet"], "Read", "sonnet", "low"),
            ]
            env = dict(os.environ, HOME=str(work / "home"), PATH=directory, STATUS="0")
            for status, options, tools, model, effort in cases:
                cmd = ["/bin/bash", str(ROOT / "tools/claude-consult.sh")] + options
                run = subprocess.run(cmd, env=dict(env, STATUS=str(status)), input="Only this brief.", text=True, capture_output=True)
                self.assertEqual(run.returncode, status, run.stderr)
                args, brief = json.loads(run.stdout)
                self.assertEqual(brief, "Only this brief.")
                self.assertIn("--print", args)
                self.assertIn("--safe-mode", args)
                self.assertIn("--strict-mcp-config", args)
                self.assertEqual(args[args.index("--tools") + 1], tools)
                self.assertEqual(args[args.index("--model") + 1], model)
                self.assertEqual(args[args.index("--effort") + 1], effort)

            for options in [["--model"], ["--effort", "--read-project"], ["--tools", "Bash"]]:
                with self.subTest(options=options):
                    cmd = ["/bin/bash", str(ROOT / "tools/claude-consult.sh")] + options
                    run = subprocess.run(cmd, env=env, input="Only this brief.", text=True, capture_output=True)
                    self.assertEqual(run.returncode, 2, run.stderr)
                    self.assertEqual(run.stdout, "")
                    self.assertIn("Usage:", run.stderr)
