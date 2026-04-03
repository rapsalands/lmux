#!/usr/bin/env python3
"""
lmux Claude Code hooks

These are called by Claude Code at key lifecycle moments.
Install by adding to your project's .claude/settings.json:

{
  "hooks": {
    "Stop": [
      {
        "type": "command",
        "command": "python3 ~/.config/lmux/hooks/claude_hooks.py stop"
      }
    ],
    "PostToolUse": [
      {
        "type": "command",
        "command": "python3 ~/.config/lmux/hooks/claude_hooks.py post_tool_use"
      }
    ],
    "Notification": [
      {
        "type": "command",
        "command": "python3 ~/.config/lmux/hooks/claude_hooks.py notification"
      }
    ]
  }
}

Claude Code passes hook data as JSON on stdin.
"""

import json
import os
import socket
import sys


SOCKET_PATH = "/tmp/lmux.sock"


def send(payload: dict):
    """Fire-and-forget to lmuxd. Silently skip if daemon isn't running."""
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(2)
        sock.connect(SOCKET_PATH)
        sock.sendall(json.dumps(payload).encode() + b"\n")
        sock.recv(256)  # consume response
        sock.close()
    except Exception:
        pass  # never crash a Claude Code hook


def get_workspace() -> str:
    """Detect workspace from env or git root name."""
    if ws := os.environ.get("LMUX_WORKSPACE"):
        return ws
    try:
        import subprocess
        r = subprocess.run(["git", "rev-parse", "--show-toplevel"],
                           capture_output=True, text=True, timeout=2)
        if r.returncode == 0:
            return os.path.basename(r.stdout.strip())
    except Exception:
        pass
    return "default"


def hook_stop():
    """
    Claude Code Stop hook — fires when Claude finishes a turn and is
    waiting for the user to respond. This is the main "needs attention" moment.
    """
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except Exception:
        data = {}

    # Claude Code Stop hook provides the stop reason
    stop_reason = data.get("stop_reason", "end_turn")
    workspace   = get_workspace()

    if stop_reason in ("end_turn", "max_tokens"):
        send({
            "cmd":       "notify",
            "workspace": workspace,
            "message":   "waiting for input",
            "level":     "attention",
        })
    elif stop_reason == "tool_use":
        # Still working — don't notify, but keep state fresh
        pass


def hook_post_tool_use():
    """
    Claude Code PostToolUse hook — fires after each tool call.
    Useful for surfacing errors (e.g. bash tool returned non-zero).
    """
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except Exception:
        data = {}

    tool_name = data.get("tool_name", "")
    output    = data.get("tool_response", {})
    workspace = get_workspace()

    # Detect bash errors
    if tool_name == "Bash":
        exit_code = None
        if isinstance(output, dict):
            exit_code = output.get("exit_code")
        elif isinstance(output, str) and "exit code" in output.lower():
            try:
                exit_code = int(output.split("exit code")[-1].strip().split()[0])
            except Exception:
                pass

        if exit_code not in (None, 0):
            send({
                "cmd":       "notify",
                "workspace": workspace,
                "message":   f"bash error (exit {exit_code})",
                "level":     "error",
            })


def hook_notification():
    """
    Claude Code Notification hook — fires for explicit notifications
    from Claude Code (e.g. permission requests, long operations).
    """
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except Exception:
        data = {}

    message   = data.get("message", "notification")
    workspace = get_workspace()

    send({
        "cmd":       "notify",
        "workspace": workspace,
        "message":   message,
        "level":     "attention",
    })


HOOKS = {
    "stop":           hook_stop,
    "post_tool_use":  hook_post_tool_use,
    "notification":   hook_notification,
}

if __name__ == "__main__":
    hook_name = sys.argv[1] if len(sys.argv) > 1 else ""
    fn = HOOKS.get(hook_name)
    if fn:
        fn()
    else:
        print(f"unknown hook: {hook_name!r}", file=sys.stderr)
        sys.exit(1)
