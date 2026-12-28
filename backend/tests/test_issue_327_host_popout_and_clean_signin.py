import json
import os
import time

import pytest
from fastapi.testclient import TestClient

import main
import routes_browser


@pytest.fixture
def admin_ctx(monkeypatch, tmp_path):
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    profile_dir = tmp_path / "profile"
    profile_dir.mkdir()
    monkeypatch.setenv("AIM_BROWSER_STATE_DIR", str(state_dir))
    monkeypatch.setenv("CDP_PROFILE_DIR", str(profile_dir))
    monkeypatch.setenv("AIM_BROWSER_CDP_PORT", "65439")

    tok = "c" * 64
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 3600,
        "user": "operator",
        "role": "admin",
        "prefix": "",
    }
    yield {"token": tok, "state_dir": state_dir, "profile_dir": profile_dir}
    main.VALID_API_TOKENS.pop(tok, None)


def test_find_browser_binary_prefers_google_chrome_stable_over_chromium(monkeypatch):
    """#327: Retail google-chrome-stable must be chosen ahead of Snap chromium when both are installed."""
    monkeypatch.delenv("BROWSER_BIN", raising=False)

    def fake_which(cmd: str):
        mapping = {
            "chromium": "/snap/bin/chromium",
            "google-chrome-stable": "/usr/bin/google-chrome-stable",
        }
        return mapping.get(cmd)

    monkeypatch.setattr(routes_browser.shutil, "which", fake_which)
    assert routes_browser._find_browser_binary() == "/usr/bin/google-chrome-stable"


def test_wslg_display_env_autodetection_for_systemd_units(tmp_path):
    """#327: Supervised systemd units without DISPLAY/WAYLAND_DISPLAY must auto-detect WSLg sockets."""
    x11_dir = tmp_path / "x11"
    x11_dir.mkdir()
    (x11_dir / "X0").write_text("")
    run_dir = tmp_path / "run_user"
    run_dir.mkdir()
    (run_dir / "wayland-0").write_text("")

    env, has_display = routes_browser._build_gui_spawn_env(
        base_env={"PATH": "/usr/bin", "XDG_RUNTIME_DIR": str(run_dir)},
        x11_dir=str(x11_dir),
    )
    assert has_display is True
    assert env["DISPLAY"] == ":0"
    assert env["WAYLAND_DISPLAY"] == "wayland-0"


def test_host_window_popout_and_zero_cdp_clean_signin_lifecycle(admin_ctx, monkeypatch, tmp_path):
    """#327: Verify /api/browser/host-window show/hide and zero-CDP /api/browser/clean-signin -> resume."""
    fake_chrome = tmp_path / "google-chrome-stable"
    fake_chrome.write_text("#!/bin/sh\nexit 0\n")
    fake_chrome.chmod(0o755)
    monkeypatch.setenv("BROWSER_BIN", str(fake_chrome))

    x11_dir = tmp_path / "x11"
    x11_dir.mkdir()
    (x11_dir / "X0").write_text("")
    monkeypatch.setenv("AIM_X11_SOCKET_DIR", str(x11_dir))

    spawned_calls = []
    alive_pids = set()
    next_pid = {"val": 50000}
    mock_daemon = {
        "running": True,
        "headless": True,
        "tabs": [
            {"id": "T1", "title": "Google", "url": "https://accounts.google.com", "lease": "", "actor": "", "session": ""},
            {"id": "T2", "title": "Flow", "url": "https://labs.google/fx/tools/flow", "lease": "flow", "actor": "aim", "session": "aim"},
        ],
    }

    class DummyProc:
        def __init__(self, pid):
            self.pid = pid

    def fake_popen(args, **kwargs):
        next_pid["val"] += 1
        pid = next_pid["val"]
        alive_pids.add(pid)
        spawned_calls.append({"pid": pid, "args": list(args), "env": dict(kwargs.get("env") or {})})
        if any(a.startswith("--remote-debugging-port=") for a in args):
            mock_daemon["running"] = True
            mock_daemon["headless"] = "--headless=new" in args
        return DummyProc(pid)

    async def fake_stop_cdp():
        mock_daemon["running"] = False

    async def fake_reopen_tabs(saved_tabs):
        mock_daemon["tabs"] = list(saved_tabs)

    async def fake_collect_status(target_id: str = "", _reconcile: bool = True):
        clean = routes_browser._get_clean_signin_status(is_pid_alive_fn=lambda p: p in alive_pids)
        return {
            "running": mock_daemon["running"],
            "headless": mock_daemon["headless"],
            "has_display": True,
            "clean_signin": clean,
            "cdp_port": 65439,
            "browser": "Chrome/158.0.0.0",
            "tabs": mock_daemon["tabs"] if mock_daemon["running"] else [],
            "favorites": [],
            "hud": None,
            "waiting_leases": [],
        }

    def fake_kill(pid: int, sig: int):
        if sig == 0:
            if pid not in alive_pids:
                raise ProcessLookupError()
            return
        alive_pids.discard(pid)

    monkeypatch.setattr(routes_browser.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(routes_browser, "_stop_cdp_daemon_process", fake_stop_cdp)
    monkeypatch.setattr(routes_browser, "_restore_saved_tabs_and_leases", fake_reopen_tabs)
    monkeypatch.setattr(routes_browser, "_collect_browser_status", fake_collect_status)
    monkeypatch.setattr(routes_browser.os, "kill", fake_kill)

    client = TestClient(main.app)
    headers = {"X-API-Token": admin_ctx["token"]}

    # 1. Pop out live host window (switches headless -> visible headed WSLg with --password-store=basic)
    r_show = client.post("/api/browser/host-window", headers=headers, json={"action": "show"})
    assert r_show.status_code == 200
    assert r_show.json()["headless"] is False
    popout_launch = spawned_calls[-1]
    assert "--headless=new" not in popout_launch["args"]
    assert "--start-minimized" not in popout_launch["args"]
    assert "--password-store=basic" in popout_launch["args"]
    assert popout_launch["env"].get("DISPLAY") == ":0"

    # 2. Launch Clean Sign-In (pauses :9222 CDP and opens stock Chrome WITHOUT --remote-debugging-port!)
    r_clean = client.post(
        "/api/browser/clean-signin",
        headers=headers,
        json={"url": "https://accounts.google.com/signin"},
    )
    assert r_clean.status_code == 200
    assert r_clean.json()["clean_signin"]["active"] is True
    clean_launch = spawned_calls[-1]
    assert "--password-store=basic" in clean_launch["args"]
    assert not any("--remote-debugging-port" in a for a in clean_launch["args"])
    assert not any("--headless" in a for a in clean_launch["args"])

    # 3. Resume Co-Pilot after completing Google 2FA -> terminates clean Chrome cleanly and restarts :9222 with tabs
    r_resume = client.post("/api/browser/clean-signin/resume", headers=headers, json={})
    assert r_resume.status_code == 200
    assert r_resume.json()["running"] is True
    assert r_resume.json()["clean_signin"]["active"] is False
    resume_launch = spawned_calls[-1]
    assert any(a.startswith("--remote-debugging-port=") for a in resume_launch["args"])


def test_browser_pane_exposes_host_popout_and_clean_signin_controls():
    pane_path = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "src", "components", "BrowserPane.jsx")
    )
    with open(pane_path, "r", encoding="utf-8") as fh:
        src = fh.read()
    assert "/api/browser/host-window" in src
    assert "/api/browser/clean-signin" in src
    assert "/api/browser/clean-signin/resume" in src
