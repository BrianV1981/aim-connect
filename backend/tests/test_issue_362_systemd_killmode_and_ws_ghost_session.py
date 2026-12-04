import json
import os
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main
import tmux_workspace_manager as twm
import ws_handler

WORKTREE_ROOT = Path(__file__).resolve().parents[2]
SYSTEMD_DIR = WORKTREE_ROOT / "scripts" / "systemd"
FRONTEND_APP_JSX = WORKTREE_ROOT / "frontend" / "src" / "App.jsx"


def test_systemd_units_enforce_killmode_process_to_protect_tmux_fleet():
    """#362: aim-connect.service & aim-connect-boot.service MUST set KillMode=process so restarts never nuke tmux."""
    connect_unit = (SYSTEMD_DIR / "aim-connect.service").read_text(encoding="utf-8")
    boot_unit = (SYSTEMD_DIR / "aim-connect-boot.service").read_text(encoding="utf-8")

    assert "KillMode=process" in connect_unit, "aim-connect.service must not default to KillMode=control-group"
    assert "KillMode=process" in boot_unit, "aim-connect-boot.service must not kill restored tmux sessions on stop"


def test_isolated_tmux_spawn_wraps_bootstrap_in_systemd_user_scope(monkeypatch):
    """#362: First tmux server bootstrap wraps in systemd-run --user --scope when systemd user units are active."""
    base_cmd = ["tmux", "new-session", "-d", "-s", "demo-app", "-c", "/workspace/demo-repo"]

    # When systemd-run scope isolation is explicitly requested, wrap in detached user scope
    wrapped = twm.wrap_tmux_command_for_isolated_cgroup(
        base_cmd,
        use_systemd_scope=True,
        systemd_run_bin="/usr/bin/systemd-run",
    )
    assert wrapped[:5] == ["/usr/bin/systemd-run", "--user", "--scope", "--quiet", "--collect"]
    assert wrapped[-len(base_cmd) - 1] == "--"
    assert wrapped[-len(base_cmd):] == base_cmd

    # When disabled or systemd-run unavailable, preserve plain tmux argv unchanged
    plain = twm.wrap_tmux_command_for_isolated_cgroup(
        base_cmd,
        use_systemd_scope=False,
        systemd_run_bin="/usr/bin/systemd-run",
    )
    assert plain == base_cmd

    no_bin = twm.wrap_tmux_command_for_isolated_cgroup(
        base_cmd,
        use_systemd_scope=True,
        systemd_run_bin=None,
    )
    assert no_bin == base_cmd


def test_admin_ws_reconnect_to_missing_session_never_spawns_ghost_session_in_backend(monkeypatch):
    """#362: Reconnecting to a vanished session (e.g. 'aim-ld') must emit session_missing + 4004, NEVER fork tmux new-session."""
    admin_tok = "m" * 64
    monkeypatch.setitem(
        main.VALID_API_TOKENS,
        admin_tok,
        {"expires": time.time() + 3600, "user": "admin", "role": "admin", "prefix": ""},
    )
    monkeypatch.setattr(ws_handler, "ENABLE_E2EE", False)
    monkeypatch.setattr(ws_handler, "ALLOWED_IPS", "")
    ws_handler.auth_attempts.clear()

    tmux_calls: list[tuple] = []

    async def fake_run_tmux(*args):
        tmux_calls.append(args)
        if args and args[0] == "has-session":
            return (1, "", "can't find session: aim-ld")
        if args and args[0] == "ls":
            return (1, "", "no server running")
        return (1, "", "no server")

    fork_called = False

    def fail_if_forked():
        nonlocal fork_called
        fork_called = True
        raise AssertionError("pty.fork() must NOT run when requested admin session is missing (#362)")

    monkeypatch.setattr(ws_handler, "_run_tmux_cmd", fake_run_tmux)
    monkeypatch.setattr(ws_handler.pty, "fork", fail_if_forked)

    client = TestClient(main.app)
    with client.websocket_connect("/ws") as ws:
        ws.send_text(
            json.dumps(
                {
                    "type": "auth",
                    "token": admin_tok,
                    "harness": "admin",
                    "session": "aim-ld",
                }
            )
        )
        msg1 = json.loads(ws.receive_text())
        assert msg1["type"] == "auth_success"

        msg2 = json.loads(ws.receive_text())
        assert msg2["type"] == "session_missing"
        assert msg2["session"] == "aim-ld"
        assert "not running" in msg2["message"].lower()

    assert fork_called is False
    assert not any(call and call[0] == "new-session" for call in tmux_calls)


def test_frontend_app_handles_session_missing_without_reconnect_logout_loop():
    """#362: App.jsx must handle session_missing & close code 4004 cleanly and reconnect when switching/creating a live session."""
    src = FRONTEND_APP_JSX.read_text(encoding="utf-8")
    assert "msg.type === 'session_missing'" in src
    assert "event.code === 4004" in src
