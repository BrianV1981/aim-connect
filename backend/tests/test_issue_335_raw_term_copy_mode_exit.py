import json
import subprocess
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import main  # noqa: F401 — import main before routes_sessions per repo contract
import routes_sessions


WORKTREE_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_SRC = WORKTREE_ROOT / "frontend" / "src"
SCROLL_UTILS_JS = FRONTEND_SRC / "sessionScrollUtils.js"


def test_collect_fleet_telemetry_tracks_tmux_copy_mode_backward_compatibly():
    """#335: 10th list-panes field #{pane_in_mode} surfaces in_copy_mode while 8/9-field rows default False."""
    def fake_run(cmd, *args, **kwargs):
        m = MagicMock()
        m.returncode = 0
        m.stderr = ""
        if cmd[:3] == ["tmux", "list-panes", "-a"]:
            m.stdout = "\n".join([
                "sess-copy@@@0@@@main@@@0@@@bash@@@/tmp/a@@@101@@@1@@@1700000001@@@1",
                "sess-live@@@0@@@main@@@0@@@agy@@@/tmp/b@@@102@@@1@@@1700000002@@@0",
                "sess-legacy@@@0@@@main@@@0@@@grok@@@/tmp/c@@@103@@@1@@@1700000003",
            ])
        else:
            m.stdout = "user@host:~$ "
        return m

    with patch("routes_sessions.subprocess.run", side_effect=fake_run):
        fleet, panes = routes_sessions.collect_fleet_telemetry(
            ["sess-copy", "sess-live", "sess-legacy"]
        )

    by_name = {item["session_name"]: item for item in fleet}
    assert by_name["sess-copy"]["in_copy_mode"] is True
    assert by_name["sess-live"]["in_copy_mode"] is False
    assert by_name["sess-legacy"]["in_copy_mode"] is False

    panes_by_sess = {p["session_name"]: p for p in panes}
    assert panes_by_sess["sess-copy"]["in_copy_mode"] is True
    assert panes_by_sess["sess-live"]["in_copy_mode"] is False
    assert panes_by_sess["sess-legacy"]["in_copy_mode"] is False


def test_exit_copy_mode_endpoint_uses_safe_tmux_copy_mode_q_and_tenant_guard():
    """#335: POST /api/sessions/{name}/exit-copy-mode runs `tmux copy-mode -q` only on mode=1 panes and blocks IDOR."""
    client = TestClient(main.app)
    admin_tok = "tok_admin_335"
    alice_tok = "tok_alice_335"
    main.VALID_API_TOKENS[admin_tok] = {
        "expires": time.time() + 3600,
        "user": "admin",
        "role": "admin",
        "prefix": "",
    }
    main.VALID_API_TOKENS[alice_tok] = {
        "expires": time.time() + 3600,
        "user": "alice@example.com",
        "role": "grok",
        "prefix": "agent-alice-",
    }

    calls = []

    def fake_run(cmd, *args, **kwargs):
        calls.append(list(cmd))
        m = MagicMock()
        m.returncode = 0
        m.stderr = ""
        if cmd[:3] == ["tmux", "list-panes", "-s"]:
            sess = cmd[cmd.index("-t") + 1]
            if sess == "missing-sess":
                m.returncode = 1
                m.stderr = "can't find session"
                m.stdout = ""
            else:
                m.stdout = f"{sess}:0.0@@@1\n{sess}:0.1@@@0\n"
        else:
            m.stdout = ""
        return m

    try:
        routes_sessions._FLEET_SNAPSHOT_CACHE["ts"] = 9999999999.0
        with patch("routes_sessions.subprocess.run", side_effect=fake_run):
            # 1. Invalid session name -> 400
            bad = client.post(
                "/api/sessions/bad;name/exit-copy-mode",
                headers={"x-api-token": admin_tok},
            )
            assert bad.status_code == 400

            # 2. Tenant IDOR blocked -> 403
            denied = client.post(
                "/api/sessions/agent-bob-1/exit-copy-mode",
                headers={"x-api-token": alice_tok},
            )
            assert denied.status_code == 403

            # 3. Tenant allowed on own session -> exits only mode=1 pane via copy-mode -q (zero send-keys!)
            calls.clear()
            ok = client.post(
                "/api/sessions/agent-alice-1/exit-copy-mode",
                headers={"x-api-token": alice_tok},
            )
            assert ok.status_code == 200
            body = ok.json()
            assert body == {
                "status": "ok",
                "session": "agent-alice-1",
                "exited_panes": ["agent-alice-1:0.0"],
            }
            assert ["tmux", "copy-mode", "-q", "-t", "agent-alice-1:0.0"] in calls
            assert ["tmux", "copy-mode", "-q", "-t", "agent-alice-1:0.1"] not in calls
            assert not any("send-keys" in c for c in calls)
            assert routes_sessions._FLEET_SNAPSHOT_CACHE["ts"] == 0.0

            # 4. Missing session -> 404
            missing = client.post(
                "/api/sessions/missing-sess/exit-copy-mode",
                headers={"x-api-token": admin_tok},
            )
            assert missing.status_code == 404
    finally:
        main.VALID_API_TOKENS.pop(admin_tok, None)
        main.VALID_API_TOKENS.pop(alice_tok, None)


def test_raw_term_hop_bottom_visibility_and_ui_wiring():
    """#335: Pure RAW TERM FAB helper reconciles xterm, server copy-mode, optimistic wheel-up, and exit cooldown."""
    script = f"""
import {{
  shouldShowRawTermHopBottom,
}} from {json.dumps(SCROLL_UTILS_JS.as_uri())};

console.log(JSON.stringify({{
  idleLive: shouldShowRawTermHopBottom({{ xtermScrolledUp: false, serverInCopyMode: false, optimisticCopyMode: false }}),
  serverCopy: shouldShowRawTermHopBottom({{ xtermScrolledUp: false, serverInCopyMode: true, optimisticCopyMode: false }}),
  serverSuppressedRightAfterExit: shouldShowRawTermHopBottom({{
    xtermScrolledUp: false,
    serverInCopyMode: true,
    optimisticCopyMode: false,
    exitedAgoMs: 120,
  }}),
  optimisticWheelUp: shouldShowRawTermHopBottom({{ xtermScrolledUp: false, serverInCopyMode: false, optimisticCopyMode: true }}),
  localXtermScroll: shouldShowRawTermHopBottom({{ xtermScrolledUp: true, serverInCopyMode: false, optimisticCopyMode: false }}),
}}));
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=4.0,
    )
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout.strip())
    assert out == {
        "idleLive": False,
        "serverCopy": True,
        "serverSuppressedRightAfterExit": False,
        "optimisticWheelUp": True,
        "localXtermScroll": True,
    }

    app_jsx = (FRONTEND_SRC / "App.jsx").read_text(encoding="utf-8")
    assert "/exit-copy-mode" in app_jsx
    assert "shouldShowRawTermHopBottom" in app_jsx
