#!/usr/bin/env python3
"""Shared per-user Claude invocation policy for Codex hooks and the helper."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import shlex
import sys
import tempfile
from urllib.parse import urlparse


def state_path():
    return Path.home() / ".local/state/codex-delegation-kit/claude-policy.json"


def read_state():
    path = state_path()
    if path.is_symlink() or path.parent.is_symlink():
        return {"policy": "blocked", "pending_ack": True, "corrupt": True}
    if not path.exists():
        return {"policy": "ask", "pending_ack": False}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("policy") not in ("ask", "allowed", "blocked"):
            raise ValueError("invalid policy")
        return {"policy": data["policy"], "pending_ack": bool(data.get("pending_ack", False))}
    except Exception:
        return {"policy": "blocked", "pending_ack": True, "corrupt": True}


def write_state(policy):
    path = state_path()
    if path.is_symlink() or path.parent.is_symlink():
        raise SystemExit("Claude policy state path contains a symlink; refusing to change it.")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock_path = path.with_suffix(".lock")
    if lock_path.is_symlink():
        raise SystemExit("Claude policy lock is a symlink; refusing to change it.")
    with open(str(lock_path), "a+") as lock:
        os.chmod(str(lock_path), 0o600)
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        data = {"policy": policy, "pending_ack": True}
        fd, tmp = tempfile.mkstemp(prefix=".claude-policy-", dir=str(path.parent))
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                json.dump(data, out)
                out.write("\n")
                out.flush()
                os.fsync(out.fileno())
            os.replace(tmp, str(path))
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        return data


def acknowledge():
    path = state_path()
    if not path.exists():
        return read_state()
    if path.is_symlink() or path.parent.is_symlink() or path.with_suffix(".lock").is_symlink():
        return {"policy": "blocked", "pending_ack": True, "corrupt": True}
    with open(str(path.with_suffix(".lock")), "a+") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        state = read_state()
        if state.get("corrupt"):
            return state
        state["pending_ack"] = False
        fd, tmp = tempfile.mkstemp(prefix=".claude-policy-", dir=str(path.parent))
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                json.dump(state, out)
                out.write("\n")
                out.flush()
                os.fsync(out.fileno())
            os.replace(tmp, str(path))
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        return state


DISABLE = {"не используй claude", "не используй клод", "не используй клауд", "claude заблокирован", "клод заблокирован", "клауд заблокирован", "без claude", "без клод", "без клауд", "не используй код"}
ENABLE = {"можно использовать claude", "можно использовать клод", "можно использовать клауд"}
ASK = {"спрашивай перед использованием claude", "спрашивай перед использованием клод", "спрашивай перед использованием клауд"}


def standalone_command(prompt):
    # Commands must fill the complete prompt. Quoted or fenced examples are excluded.
    text = prompt.strip().lower()
    if not text or "```" in text or "'''" in text or '"' in text or "'" in text or "«" in text or "»" in text:
        return None
    text = re.sub(r"[\s.!?,;:]+$", "", text)
    return "blocked" if text in DISABLE else "allowed" if text in ENABLE else "ask" if text in ASK else None


def context(state):
    if state.get("corrupt"):
        return "Claude policy state is corrupt; fail closed. Do not invoke Claude by any route. Ask the user to repair the local policy state."
    status = {"blocked": "BLOCKED", "allowed": "ALLOWED", "ask": "ASK FIRST"}[state["policy"]]
    msg = "Current per-user Claude policy: " + status + "."
    if state.get("pending_ack"):
        msg += " You MUST acknowledge the policy change in your next user-facing response."
    if state["policy"] == "blocked":
        msg += " Do not make Claude requests, run Claude CLI/helper/auth/status commands, open Claude apps/browsers, call Claude-named tools, or use alternate routes. Do not initiate, suggest, or mention Claude unsolicited; if the user directly asks about it, explain that the current policy blocks interaction without re-enabling it."
    elif state["policy"] == "ask":
        msg += " Claude has not been authorized yet. Only if you determine Claude is needed for the current task, ask the user to issue the explicit command `Можно использовать Claude` before any interaction. A generic yes or unrelated permission does not enable it. Do not suggest permission for unrelated tasks. The helper and hooks deny Claude calls until that command is received."
    return msg


def shell_invokes_claude(command, depth=0):
    if depth > 3:
        return False
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|")
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        return False
    segments, current = [], []
    for token in tokens:
        if token and set(token) <= set(";&|"):
            if current:
                segments.append(current)
                current = []
        else:
            current.append(token)
    if current:
        segments.append(current)
    for args in segments:
        i = 0
        while i < len(args):
            if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", args[i]):
                i += 1
                continue
            wrapper = os.path.basename(args[i])
            if wrapper in ("env", "sudo"):
                i += 1
                while i < len(args) and args[i].startswith("-"):
                    option = args[i]
                    i += 1
                    if option in ("-u", "--unset", "-g", "--group", "-C", "--chdir", "-S", "--split-string", "-U", "--other-user"):
                        i += 1
                continue
            if wrapper in ("command", "exec", "time"):
                i += 1
                continue
            break
        if i >= len(args):
            continue
        executable = os.path.basename(args[i]).lower()
        rest = args[i + 1:]
        if executable in ("claude", "claude-consult.sh"):
            return True
        if executable in ("bash", "sh", "zsh"):
            for j, arg in enumerate(rest[:-1]):
                if arg == "-c" or (arg.startswith("-") and "c" in arg[1:]):
                    if shell_invokes_claude(rest[j + 1], depth + 1):
                        return True
            if any(os.path.basename(arg) == "claude-consult.sh" for arg in rest):
                return True
        if executable in ("source", ".") and any(os.path.basename(arg) == "claude-consult.sh" for arg in rest):
            return True
        if executable == "open" and any(is_claude_url(arg) or os.path.basename(arg).lower() in ("claude", "claude.app", "anthropic") for arg in rest):
            return True
        if executable == "osascript" and any(re.search(r"tell\s+application\s+[\"']?Claude[\"']?", arg, re.I) for arg in rest):
            return True
        if executable in ("curl", "wget", "http", "https") and any(is_claude_url(arg) for arg in rest):
            return True
    return False


def is_claude_url(value):
    try:
        host = (urlparse(value).hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    return host == "claude.ai" or host.endswith(".claude.ai") or host == "anthropic.com" or host.endswith(".anthropic.com")


def is_forbidden_tool(event):
    name = str(event.get("tool_name", ""))
    inp = event.get("tool_input", {})
    payload = json.dumps(inp, ensure_ascii=False) if not isinstance(inp, str) else inp
    browser_namespace = re.search(r"claude[-_]browser|claude[-_]in[-_]chrome", name, re.I)
    if re.search(r"claude|anthropic", name, re.I) and not browser_namespace:
        return True
    # Shell commands that launch a known CLI/helper or open a GUI/browser.
    if name.lower() in ("bash", "shell", "terminal", "exec", "command"):
        command = inp.get("command", payload) if isinstance(inp, dict) else payload
        return shell_invokes_claude(command) or bool(re.search(r"https?://[^\s\"']*(claude\.ai|anthropic\.com)", command, re.I) and re.search(r"^\s*open\b", command, re.I))
    # App-opening APIs expose an explicit app field or an open/get-app action.
    if re.search(r"cua|computer|open.?app|get.?app|launch.?app", name, re.I):
        code = inp.get("code", "") if isinstance(inp, dict) else ""
        if re.search(r"get.?app\s*\(\s*(?:\{\s*name\s*:\s*)?[\"'](?:claude|anthropic)", str(code), re.I):
            return True
        if re.search(r"createBrowserTab|navigate|goto|goTo", str(code), re.I) and any(is_claude_url(url) for url in re.findall(r"https?://[^\s\"']+", str(code), re.I)):
            return True
        if isinstance(inp, dict):
            keys = ("app", "app_name", "appName", "application", "bundle_id", "bundleId", "name")
            for key in keys:
                if re.search(r"claude|anthropic", str(inp.get(key, "")), re.I):
                    return True
    # Inspect structured destination/model fields only on tools that can send requests.
    if isinstance(inp, dict) and re.search(r"mcp|request|completion|inference|provider|model|llm|browser|navigate|fetch|http|cua", name, re.I):
        for key in ("model", "provider"):
            value = str(inp.get(key, ""))
            if re.search(r"claude|anthropic", value, re.I):
                return True
        for key in ("endpoint", "url", "uri"):
            if is_claude_url(str(inp.get(key, ""))):
                return True
    return False


def hook():
    try:
        event = json.load(sys.stdin)
    except Exception:
        event = {}
    event_name = event.get("hook_event_name", "")
    state = read_state()
    out = {}
    if event_name == "UserPromptSubmit":
        command = standalone_command(str(event.get("prompt", "")))
        if command:
            state = write_state(command)
        elif state.get("pending_ack") and not state.get("corrupt"):
            state = acknowledge()
    if event_name == "PreToolUse" and state["policy"] != "allowed" and is_forbidden_tool(event):
        reason = "Claude is blocked by the current per-user policy." if state["policy"] == "blocked" else "Claude requires explicit permission under the current per-user policy."
        out = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}}
    elif event_name in ("SessionStart", "SubagentStart", "UserPromptSubmit"):
        out = {"hookSpecificOutput": {"hookEventName": event_name, "additionalContext": context(state)}}
    json.dump(out, sys.stdout)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("command", choices=("hook", "status", "ask", "blocked", "allowed", "ack"))
    args = p.parse_args()
    if args.command == "hook":
        hook()
        return
    if args.command in ("ask", "blocked", "allowed"):
        state = write_state(args.command)
    elif args.command == "ack":
        state = acknowledge()
    else:
        state = read_state()
    print(context(state))


if __name__ == "__main__":
    main()
