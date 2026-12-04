"""TDD suite for #363: Rename running tmux sessions via PATCH /api/sessions/{name} + Fleet ⋮ menu."""

import json
import subprocess
import time
from pathlib import Path

from fastapi.testclient import TestClient

import main
import pane_sessions
import recent_sessions
import routes_sessions

WORKTREE_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_SRC = WORKTREE_ROOT / "frontend" / "src"
FLEET_SIDEBAR_JSX = FRONTEND_SRC / "components" / "FleetSidebar.jsx"
APP_JSX = FRONTEND_SRC / "App.jsx"
APP_CSS = FRONTEND_SRC / "App.css"
ICONS_JSX = FRONTEND_SRC / "components" / "Icons.jsx"
SESSION_LAYOUT_JS = FRONTEND_SRC / "sessionLayoutUtils.js"


def _setup_tokens(monkeypatch):
    admin_tok = "r" * 64
    user_tok = "u" * 64
    monkeypatch.setitem(
        main.VALID_API_TOKENS,
        admin_tok,
        {"expires": time.time() + 3600, "user": "admin", "role": "admin", "prefix": ""},
    )
    monkeypatch.setitem(
        main.VALID_API_TOKENS,
        user_tok,
        {"expires": time.time() + 3600, "user": "guest", "role": "user", "prefix": "agent-guest-"},
    )
    return admin_tok, user_tok


def test_patch_session_rename_auth_and_rbac(monkeypatch):
    """#363: PATCH /api/sessions/{name} requires valid admin token (401 unauth, 403 non-admin)."""
    _, user_tok = _setup_tokens(monkeypatch)
    client = TestClient(main.app)

    r_unauth = client.patch("/api/sessions/demo-app", json={"new_name": "demo-app-v2"})
    assert r_unauth.status_code == 401

    r_user = client.patch(
        "/api/sessions/demo-app",
        headers={"x-api-token": user_tok},
        json={"new_name": "demo-app-v2"},
    )
    assert r_user.status_code == 403


def test_patch_session_rename_validation_and_protected_sessions(monkeypatch):
    """#363: Reject invalid names and protected aim-connect-workspace with 400 without calling tmux."""
    admin_tok, _ = _setup_tokens(monkeypatch)
    client = TestClient(main.app)

    calls = []

    def fail_tmux(*args, **kwargs):
        calls.append(args)
        raise AssertionError(f"tmux should not be invoked for invalid/protected rename: {args}")

    monkeypatch.setattr(routes_sessions.subprocess, "run", fail_tmux)

    for old_name, new_name in [
        ("bad..name", "valid-name"),
        ("valid-name", "bad name!"),
        ("valid-name", ""),
        ("valid-name", "a" * 65),
        ("aim-connect-workspace", "renamed-ws"),
        ("demo-app", "aim-connect-workspace"),
    ]:
        resp = client.patch(
            f"/api/sessions/{old_name}",
            headers={"x-api-token": admin_tok},
            json={"new_name": new_name},
        )
        assert resp.status_code == 400, f"Expected 400 for {old_name!r} -> {new_name!r}, got {resp.status_code}"

    assert calls == []


def test_patch_session_rename_missing_404_and_collision_409(monkeypatch):
    """#363: Return 404 when source session is missing and 409 when target name already exists."""
    admin_tok, _ = _setup_tokens(monkeypatch)
    client = TestClient(main.app)

    def fake_run(cmd, *args, **kwargs):
        if cmd[:2] == ["tmux", "list-sessions"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="alpha\nbeta\n", stderr="")
        raise AssertionError(f"Unexpected tmux command: {cmd}")

    monkeypatch.setattr(routes_sessions.subprocess, "run", fake_run)

    r_missing = client.patch(
        "/api/sessions/ghost-node",
        headers={"x-api-token": admin_tok},
        json={"new_name": "gamma"},
    )
    assert r_missing.status_code == 404

    r_conflict = client.patch(
        "/api/sessions/alpha",
        headers={"x-api-token": admin_tok},
        json={"new_name": "beta"},
    )
    assert r_conflict.status_code == 409


def test_patch_session_rename_migrates_tmux_recent_panes_and_leases(monkeypatch, tmp_path):
    """#363: Successful rename invokes exact tmux rename-session and migrates recent_sessions, pane_sessions, and leases.json."""
    admin_tok, _ = _setup_tokens(monkeypatch)

    # 1. Seed recent_sessions.json
    recent_file = tmp_path / "recent_sessions.json"
    monkeypatch.setenv("AIM_RECENT_SESSIONS_FILE", str(recent_file))
    recent_sessions.record_visit("admin", "other-node", now=100)
    recent_sessions.record_visit("admin", "old-node", now=200)
    recent_sessions.record_visit("user:bob", "old-node", now=150)

    # 2. Seed pane_sessions.json
    manifest_file = tmp_path / "pane_sessions.json"
    monkeypatch.setenv("AIM_PANE_SESSIONS_FILE", str(manifest_file))
    pane_sessions.write_manifest(
        {
            "version": 1,
            "captured_at": 1234.0,
            "panes": {
                "old-node:0.0": {"harness": "agy", "cwd": "/workspace/demo-repo", "session_id": "conv-1", "source": "open-file"},
                "old-node:1.0": {"harness": "claude", "cwd": "/workspace/demo-repo", "session_id": "conv-2", "source": "argv"},
                "old-node-extra:0.0": {"harness": "grok", "cwd": "/workspace/other", "session_id": "conv-3", "source": "argv"},
            },
        }
    )

    # 3. Seed browser leases.json
    browser_dir = tmp_path / "aim-browser"
    browser_dir.mkdir(parents=True, exist_ok=True)
    leases_file = browser_dir / "leases.json"
    leases_file.write_text(
        json.dumps(
            {
                "old-node": {
                    "targetId": "T-111",
                    "session": "old-node",
                    "actor": "old-node",
                    "updatedAt": 500,
                },
                "sub-lease": {
                    "targetId": "T-222",
                    "session": "old-node",
                    "actor": "worker-1",
                    "updatedAt": 501,
                },
                "untouched": {
                    "targetId": "T-333",
                    "session": "other-node",
                    "actor": "other-node",
                    "updatedAt": 502,
                },
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("AIM_BROWSER_STATE_DIR", str(browser_dir))

    tmux_cmds = []

    def fake_run(cmd, *args, **kwargs):
        tmux_cmds.append(list(cmd))
        if cmd[:2] == ["tmux", "list-sessions"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="old-node\nother-node\n", stderr="")
        if cmd[:2] == ["tmux", "rename-session"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        raise AssertionError(f"Unexpected subprocess command: {cmd}")

    monkeypatch.setattr(routes_sessions.subprocess, "run", fake_run)

    client = TestClient(main.app)
    resp = client.patch(
        "/api/sessions/old-node",
        headers={"x-api-token": admin_tok},
        json={"new_name": "new-node"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "success"
    assert body["old_name"] == "old-node"
    assert body["new_name"] == "new-node"
    assert body["renamed"] is True
    assert body["migrated"]["recent_sessions"] == 2
    assert body["migrated"]["pane_sessions"] == 2
    assert body["migrated"]["browser_leases"] == 2

    # Exact tmux rename-session invocation
    assert ["tmux", "rename-session", "-t", "=old-node", "new-node"] in tmux_cmds

    # Verify recent_sessions migrated
    assert recent_sessions.get_recent("admin")["sessions"] == ["new-node", "other-node"]
    assert recent_sessions.get_recent("user:bob")["sessions"] == ["new-node"]

    # Verify pane_sessions migrated without clobbering prefix-similar sibling session
    updated_manifest = pane_sessions.read_manifest()
    assert "new-node:0.0" in updated_manifest["panes"]
    assert "new-node:1.0" in updated_manifest["panes"]
    assert "old-node:0.0" not in updated_manifest["panes"]
    assert "old-node-extra:0.0" in updated_manifest["panes"]
    assert updated_manifest["panes"]["new-node:0.0"]["session_id"] == "conv-1"

    # Verify browser leases.json migrated
    updated_leases = json.loads(leases_file.read_text(encoding="utf-8"))
    assert "old-node" not in updated_leases
    assert updated_leases["new-node"]["session"] == "new-node"
    assert updated_leases["new-node"]["actor"] == "new-node"
    assert updated_leases["new-node"]["targetId"] == "T-111"
    assert updated_leases["sub-lease"]["session"] == "new-node"
    assert updated_leases["sub-lease"]["actor"] == "worker-1"
    assert updated_leases["untouched"]["session"] == "other-node"


def test_patch_session_rename_same_name_is_idempotent(monkeypatch):
    """#363: Renaming an existing session to its own name succeeds cleanly as a no-op."""
    admin_tok, _ = _setup_tokens(monkeypatch)
    tmux_cmds = []

    def fake_run(cmd, *args, **kwargs):
        tmux_cmds.append(list(cmd))
        if cmd[:2] == ["tmux", "list-sessions"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="alpha\n", stderr="")
        raise AssertionError(f"rename-session should not run on same-name no-op: {cmd}")

    monkeypatch.setattr(routes_sessions.subprocess, "run", fake_run)

    client = TestClient(main.app)
    resp = client.patch(
        "/api/sessions/alpha",
        headers={"x-api-token": admin_tok},
        json={"new_name": "alpha"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "success"
    assert data["renamed"] is False
    assert not any(cmd[:2] == ["tmux", "rename-session"] for cmd in tmux_cmds)


def test_frontend_fleet_kebab_menu_inline_rename_and_app_wiring():
    """#363: FleetSidebar replaces raw trash button with ⋮ menu (Rename + Delete, bottom flip) and App.jsx wires PATCH seamlessly."""
    sidebar = FLEET_SIDEBAR_JSX.read_text(encoding="utf-8")
    app_jsx = APP_JSX.read_text(encoding="utf-8")
    app_css = APP_CSS.read_text(encoding="utf-8")
    icons_jsx = ICONS_JSX.read_text(encoding="utf-8")
    layout_js = SESSION_LAYOUT_JS.read_text(encoding="utf-8")

    # Icons: moreVertical kebab icon
    assert "case 'moreVertical':" in icons_jsx

    # FleetSidebar: ⋮ trigger button, Rename & Delete popover items, upward flip on bottom card, inline rename input
    assert "onRenameSession" in sidebar
    assert "fleet-menu-btn" in sidebar
    assert 'name="moreVertical"' in sidebar
    assert "fleet-card-menu" in sidebar
    assert "flip-up" in sidebar
    assert "Rename" in sidebar
    assert "Delete" in sidebar
    assert "fleet-rename-input" in sidebar
    assert "Escape" in sidebar
    assert "Enter" in sidebar

    # App.css: menu-open overflow guard + popover + flip-up styling
    assert ".fleet-session-card.menu-open" in app_css
    assert ".fleet-card-menu" in app_css
    assert ".fleet-card-menu.flip-up" in app_css
    assert ".fleet-rename-input" in app_css

    # App.jsx & sessionLayoutUtils.js: PATCH endpoint, activeSession seamless migration, layout key migration
    assert "renameSessionLayout" in layout_js
    assert "renameSessionLayout" in app_jsx
    assert "method: 'PATCH'" in app_jsx
    assert "onRenameSession={renameSession}" in app_jsx
