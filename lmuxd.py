#!/usr/bin/env python3
"""
lmuxd — lmux notification daemon

Runs as a background process. Listens on a Unix socket at /tmp/lmux.sock
for messages from the `lmux` CLI and Claude Code hooks.

State is kept in memory and also written to /tmp/lmux-state.json
so any tool (sidebar, scripts) can read it without connecting to the socket.

Protocol (newline-delimited JSON):
  Client → daemon:  {"cmd": "notify",  "workspace": "myapp", "message": "waiting for input", "level": "attention"}
  Client → daemon:  {"cmd": "clear",   "workspace": "myapp"}
  Client → daemon:  {"cmd": "status"}
  Daemon → client:  {"ok": true, "state": {...}}  or  {"ok": false, "error": "..."}
"""

import json
import os
import socket
import threading
import time
import sys
import signal
import pathlib
from datetime import datetime, timezone

SOCKET_PATH = "/tmp/lmux.sock"
STATE_PATH  = "/tmp/lmux-state.json"
LOG_PATH    = "/tmp/lmuxd.log"

# Notification levels (mirrors cmux's ring colors conceptually)
LEVELS = {"info", "attention", "error"}

# ── State ──────────────────────────────────────────────────────────────────────

state_lock = threading.Lock()

# workspaces: { name -> { message, level, timestamp, unread } }
workspaces: dict = {}


def _flush_state():
    """Write current state to JSON file so sidebar/scripts can read it."""
    snapshot = {
        "updated_at": datetime.now(timezone.utc).isoformat() + "Z",
        "workspaces": workspaces,
        "unread_count": sum(1 for w in workspaces.values() if w.get("unread")),
    }
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(snapshot, f, indent=2)
    os.replace(tmp, STATE_PATH)


# ── Command handlers ───────────────────────────────────────────────────────────

def handle_notify(payload: dict) -> dict:
    workspace = payload.get("workspace", "default").strip()
    message   = payload.get("message", "").strip()
    level     = payload.get("level", "attention")

    if not workspace:
        return {"ok": False, "error": "workspace required"}
    if level not in LEVELS:
        return {"ok": False, "error": f"level must be one of {LEVELS}"}

    with state_lock:
        workspaces[workspace] = {
            "message":   message,
            "level":     level,
            "timestamp": datetime.now(timezone.utc).isoformat() + "Z",
            "unread":    True,
        }
        _flush_state()

    log(f"NOTIFY [{workspace}] ({level}): {message}")
    return {"ok": True}


def handle_clear(payload: dict) -> dict:
    workspace = payload.get("workspace", "").strip()

    with state_lock:
        if workspace:
            if workspace in workspaces:
                workspaces[workspace]["unread"] = False
                _flush_state()
        else:
            # clear all
            for w in workspaces.values():
                w["unread"] = False
            _flush_state()

    log(f"CLEAR [{workspace or 'all'}]")
    return {"ok": True}


def handle_status(_payload: dict) -> dict:
    with state_lock:
        snapshot = dict(workspaces)
    return {
        "ok": True,
        "workspaces": snapshot,
        "unread_count": sum(1 for w in snapshot.values() if w.get("unread")),
    }


def handle_dismiss(payload: dict) -> dict:
    """Remove a workspace entry entirely."""
    workspace = payload.get("workspace", "").strip()
    with state_lock:
        workspaces.pop(workspace, None)
        _flush_state()
    log(f"DISMISS [{workspace}]")
    return {"ok": True}


HANDLERS = {
    "notify":  handle_notify,
    "clear":   handle_clear,
    "status":  handle_status,
    "dismiss": handle_dismiss,
}


# ── Socket server ──────────────────────────────────────────────────────────────

def handle_client(conn: socket.socket):
    try:
        data = b""
        while True:
            chunk = conn.recv(4096)
            if not chunk:
                break
            data += chunk
            if b"\n" in data:
                break

        line = data.split(b"\n")[0].strip()
        if not line:
            return

        try:
            payload = json.loads(line)
        except json.JSONDecodeError as e:
            resp = {"ok": False, "error": f"invalid JSON: {e}"}
            conn.sendall(json.dumps(resp).encode() + b"\n")
            return

        cmd = payload.get("cmd", "")
        handler = HANDLERS.get(cmd)
        if not handler:
            resp = {"ok": False, "error": f"unknown command: {cmd!r}"}
        else:
            try:
                resp = handler(payload)
            except Exception as e:
                resp = {"ok": False, "error": str(e)}

        conn.sendall(json.dumps(resp).encode() + b"\n")

    except Exception as e:
        log(f"client error: {e}")
    finally:
        conn.close()


def serve():
    if os.path.exists(SOCKET_PATH):
        os.unlink(SOCKET_PATH)

    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(SOCKET_PATH)
    os.chmod(SOCKET_PATH, 0o600)
    server.listen(16)
    log(f"listening on {SOCKET_PATH}")

    def shutdown(sig, frame):
        log("shutting down")
        server.close()
        if os.path.exists(SOCKET_PATH):
            os.unlink(SOCKET_PATH)
        sys.exit(0)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    while True:
        try:
            conn, _ = server.accept()
            t = threading.Thread(target=handle_client, args=(conn,), daemon=True)
            t.start()
        except OSError:
            break


# ── Logging ────────────────────────────────────────────────────────────────────

_log_lock = threading.Lock()

def log(msg: str):
    ts = datetime.now(timezone.utc).strftime("%H:%M:%S")
    line = f"[{ts}] {msg}"
    with _log_lock:
        print(line, flush=True)
        try:
            with open(LOG_PATH, "a") as f:
                f.write(line + "\n")
        except Exception:
            pass


# ── Entry point ────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    log("lmuxd starting")
    # write empty initial state
    with state_lock:
        _flush_state()
    serve()
