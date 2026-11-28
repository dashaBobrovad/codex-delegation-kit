import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
POLICY = ROOT / "tools/claude-policy.py"


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name)
        self.env = dict(os.environ, HOME=str(self.home), PYTHONDONTWRITEBYTECODE="1")

    def tearDown(self):
        self.temp.cleanup()

    def call(self, command, event=None, env=None):
        return subprocess.run([sys.executable, str(POLICY), command], input=json.dumps(event or {}), text=True,
                              capture_output=True, env=env or self.env)

    def hook(self, name, **fields):
        return json.loads(self.call("hook", {"hook_event_name": name, **fields}).stdout)

    def test_shared_state_across_codex_homes_and_restart(self):
        one = dict(self.env, CODEX_HOME=str(self.home / "one"))
        two = dict(self.env, CODEX_HOME=str(self.home / "two"))
        self.call("blocked", env=one)
        self.assertIn("BLOCKED", self.call("status", env=two).stdout)
        self.assertTrue(self.hook("SessionStart")["hookSpecificOutput"]["additionalContext"].find("BLOCKED") >= 0)
        self.assertIn("BLOCKED", self.call("status", env=two).stdout)

    def test_only_whole_unquoted_commands_change_state(self):
        self.hook("UserPromptSubmit", prompt="Напоминание: не используй Claude в примере.")
        self.assertIn("ASK FIRST", self.call("status").stdout)
        self.hook("UserPromptSubmit", prompt='"Не используй Claude"')
        self.assertIn("ASK FIRST", self.call("status").stdout)
        out = self.hook("UserPromptSubmit", prompt="  НЕ ИСПОЛЬЗУЙ КЛАУД!!!  ")
        self.assertIn("BLOCKED", out["hookSpecificOutput"]["additionalContext"])
        self.assertTrue(json.loads((self.home / ".local/state/codex-delegation-kit/claude-policy.json").read_text())["pending_ack"])
        self.hook("UserPromptSubmit", prompt="да")
        self.assertIn("BLOCKED", self.call("status").stdout)
        out = self.hook("UserPromptSubmit", prompt="Не используй Claude")
        self.assertTrue(json.loads((self.home / ".local/state/codex-delegation-kit/claude-policy.json").read_text())["pending_ack"])
        self.hook("UserPromptSubmit", prompt="Можно использовать Claude.")
        self.assertIn("ALLOWED", self.call("status").stdout)
        out = self.hook("UserPromptSubmit", prompt="Спрашивай перед использованием Claude")
        self.assertIn("ASK FIRST", out["hookSpecificOutput"]["additionalContext"])
        self.assertTrue(json.loads((self.home / ".local/state/codex-delegation-kit/claude-policy.json").read_text())["pending_ack"])

    def test_corrupt_state_fails_closed(self):
        path = self.home / ".local/state/codex-delegation-kit/claude-policy.json"
        path.parent.mkdir(parents=True)
        path.write_text("{")
        self.assertIn("corrupt", self.call("status").stdout)
        denied = self.hook("PreToolUse", tool_name="Bash", tool_input={"command": "claude --help"})
        self.assertEqual(denied["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_symlink_state_fails_closed(self):
        folder = self.home / ".local/state/codex-delegation-kit"
        folder.mkdir(parents=True)
        (folder / "claude-policy.json").symlink_to(folder / "missing.json")
        self.assertIn("corrupt", self.call("status").stdout)

    def test_blocked_pretool_denies_calls_but_allows_ordinary_reads(self):
        self.call("blocked")
        for payload in (
            {"tool_name": "Bash", "tool_input": {"command": "claude auth status"}},
            {"tool_name": "Bash", "tool_input": {"command": "bash tools/claude-consult.sh"}},
            {"tool_name": "Bash", "tool_input": {"command": "open https://claude.ai"}},
            {"tool_name": "mcp__provider__request", "tool_input": {"model": "claude-opus"}},
            {"tool_name": "browser", "tool_input": {"url": "https://claude.ai"}},
            {"tool_name": "mcp__claude__ask", "tool_input": {"brief": "hello"}},
            {"tool_name": "mcp__cua__getApp", "tool_input": {"name": "Claude"}},
            {"tool_name": "computer.open_app", "tool_input": {"app_name": "Claude"}},
            {"tool_name": "mcp__cua_repl__js", "tool_input": {"code": "await cua.getApp('Claude')"}},
            {"tool_name": "mcp__cua_repl__js", "tool_input": {"code": 'await cua.getApp("Claude")'}},
            {"tool_name": "mcp__cua_repl__js", "tool_input": {"code": 'await cua.createBrowserTab("iab", "https://claude.ai")'}},
            {"tool_name": "Bash", "tool_input": {"command": "curl -X POST https://api.anthropic.com/v1/messages"}},
        ):
            with self.subTest(payload=payload):
                out = self.hook("PreToolUse", **payload)
                self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        for command in (
            "rg Claude docs", "rg claude-consult.sh docs", "cat notes.md",
            "cat tools/claude-consult.sh", "apply_patch <<'PATCH'\n+Use model endpoint https://anthropic.com\nPATCH",
            "sed -n '1,5p' notes.md", "python3 tools/claude-policy.py status",
        ):
            with self.subTest(command=command):
                out = self.hook("PreToolUse", tool_name="Bash", tool_input={"command": command})
                self.assertEqual(out, {})
        self.assertEqual(self.hook("PreToolUse", tool_name="apply_patch", tool_input={"patch": "Add model endpoint https://api.anthropic.com and Claude instructions"}), {})
        self.assertEqual(self.hook("PreToolUse", tool_name="mcp__github__fetch", tool_input={"url": "https://github.com/dashaBobrovad/codex-delegation-kit/blob/main/tools/claude-policy.py"}), {})
        for browser_tool in ("mcp__Claude_Browser__navigate", "mcp__claude-in-chrome__navigate"):
            self.assertEqual(self.hook("PreToolUse", tool_name=browser_tool, tool_input={"url": "https://example.com"}), {})
            self.assertEqual(self.hook("PreToolUse", tool_name=browser_tool, tool_input={"url": "https://claude.ai"})["hookSpecificOutput"]["permissionDecision"], "deny")
        for command in (
            "FOO=1 claude auth status", "exec claude --help",
            "/opt/homebrew/bin/claude --version", "bash -c 'claude --help'",
            "bash tools/claude-consult.sh < brief.txt", "sudo -u guest /usr/local/bin/claude --help",
            "open -a 'Claude'",
        ):
            with self.subTest(command=command):
                out = self.hook("PreToolUse", tool_name="Bash", tool_input={"command": command})
                self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_wrapper_refuses_before_reading_or_starting_mock_even_auth_commands(self):
        fake = self.home / "claude"
        capture = self.home / "started"
        fake.write_text("#!" + sys.executable + "\nfrom pathlib import Path\nPath(" + repr(str(capture)) + ").write_text('started')\n")
        fake.chmod(0o700)
        self.call("blocked")
        env = dict(self.env, PATH=str(self.home))
        run = subprocess.run(["/bin/bash", str(ROOT / "tools/claude-consult.sh")], input="secret brief", text=True, capture_output=True, env=env)
        self.assertEqual(run.returncode, 77)
        self.assertFalse(capture.exists())
        self.assertIn("not authorized", run.stderr)

    def test_default_ask_requires_permission_before_helper(self):
        fake = self.home / "claude"
        capture = self.home / "started"
        fake.write_text("#!" + sys.executable + "\nfrom pathlib import Path\nPath(" + repr(str(capture)) + ").write_text('started')\n")
        fake.chmod(0o700)
        env = dict(self.env, PATH=str(self.home))
        run = subprocess.run(["/bin/bash", str(ROOT / "tools/claude-consult.sh")], input="fixture", text=True, capture_output=True, env=env)
        self.assertEqual(run.returncode, 77)
        self.assertFalse(capture.exists())

    def test_enabled_wrapper_can_call_mock(self):
        fake = self.home / "claude"
        capture = self.home / "started"
        fake.write_text("#!" + sys.executable + "\nimport os, pathlib, sys\npathlib.Path(os.environ['CAPTURE']).write_text(sys.stdin.read())\nprint('ok')\n")
        fake.chmod(0o700)
        self.call("allowed")
        env = dict(self.env, PATH=str(self.home), CAPTURE=str(capture))
        run = subprocess.run(["/bin/bash", str(ROOT / "tools/claude-consult.sh")], input="fixture brief", text=True, capture_output=True, env=env)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(capture.read_text(), "fixture brief")


if __name__ == "__main__":
    unittest.main()
