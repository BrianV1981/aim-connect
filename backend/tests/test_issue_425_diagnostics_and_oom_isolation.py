"""Tests for #425: structured crash logging, faulthandler, diagnostics endpoints, and OOMPolicy=continue isolation."""

from __future__ import annotations

import logging
import stat
import time
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

import diagnostics
import main
import routes_browser
import tmux_workspace_manager as twm

WORKTREE_ROOT = Path(__file__).resolve().parents[2]
SYSTEMD_DIR = WORKTREE_ROOT / "scripts" / "systemd"
BOOT_RESTORE_SH = WORKTREE_ROOT / "scripts" / "boot-restore.sh"


def test_tmux_isolated_scope_sets_oom_policy_continue_without_breaking_362_contract():
    """#425: tmux transient scope MUST set OOMPolicy=continue while preserving #362 prefix/suffix invariants."""
    base_cmd = ["tmux", "new-session", "-d", "-s", "demo-app", "-c", "/workspace/demo-repo"]
    wrapped = twm.wrap_tmux_command_for_isolated_cgroup(
        base_cmd,
        use_systemd_scope=True,
        systemd_run_bin="/usr/bin/systemd-run",
    )
    assert wrapped[:5] == ["/usr/bin/systemd-run", "--user", "--scope", "--quiet", "--collect"]
    assert "-p" in wrapped
    assert "OOMPolicy=continue" in wrapped
    assert wrapped[-len(base_cmd) - 1] == "--"
    assert wrapped[-len(base_cmd):] == base_cmd


def test_boot_restore_and_systemd_units_enforce_oom_policy_continue():
    """#425: boot-restore.sh and systemd units must include OOMPolicy=continue so one OOM kill cannot cascade."""
    boot_sh = BOOT_RESTORE_SH.read_text(encoding="utf-8")
    assert "systemd-run --user --scope --quiet --collect -p OOMPolicy=continue -- tmux" in boot_sh

    connect_unit = (SYSTEMD_DIR / "aim-connect.service").read_text(encoding="utf-8")
    boot_unit = (SYSTEMD_DIR / "aim-connect-boot.service").read_text(encoding="utf-8")
    assert "OOMPolicy=continue" in connect_unit
    assert "OOMPolicy=continue" in boot_unit


def test_browser_isolated_scope_wraps_chrome_with_oom_policy_continue():
    """#425: Co-Pilot Chrome launches wrap in their own systemd scope with OOMPolicy=continue."""
    chrome_argv = ["/usr/bin/google-chrome", "--headless=new", "about:blank"]
    wrapped = routes_browser.wrap_browser_command_for_isolated_cgroup(
        chrome_argv,
        use_systemd_scope=True,
        systemd_run_bin="/usr/bin/systemd-run",
    )
    assert wrapped == [
        "/usr/bin/systemd-run",
        "--user",
        "--scope",
        "--quiet",
        "--collect",
        "-p",
        "OOMPolicy=continue",
        "--",
        *chrome_argv,
    ]
    assert routes_browser.wrap_browser_command_for_isolated_cgroup(
        chrome_argv,
        use_systemd_scope=False,
        systemd_run_bin="/usr/bin/systemd-run",
    ) == chrome_argv
    assert routes_browser.wrap_browser_command_for_isolated_cgroup(
        chrome_argv,
        use_systemd_scope=True,
        systemd_run_bin=None,
    ) == chrome_argv


def test_spawn_cdp_process_uses_isolated_browser_scope_wrapper(monkeypatch, tmp_path):
    """#425: _spawn_cdp_process routes Chrome argv through wrap_browser_command_for_isolated_cgroup."""
    import asyncio

    seen_argv: list[list[str]] = []

    class DummyProc:
        pid = 424242

    def fake_popen(argv, **kwargs):
        seen_argv.append(list(argv))
        return DummyProc()

    async def fake_status():
        return {"running": True, "tabs": []}

    monkeypatch.setattr(routes_browser, "_find_browser_binary", lambda: "/usr/bin/google-chrome")
    monkeypatch.setattr(routes_browser, "_get_profile_dir", lambda: str(tmp_path))
    monkeypatch.setattr(routes_browser, "_build_gui_spawn_env", lambda: ({}, False))
    monkeypatch.setattr(
        routes_browser,
        "wrap_browser_command_for_isolated_cgroup",
        lambda argv: ["/usr/bin/systemd-run", "--user", "--scope", "--quiet", "--collect", "-p", "OOMPolicy=continue", "--", *argv],
    )
    monkeypatch.setattr(routes_browser.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(routes_browser, "_collect_browser_status", fake_status)

    res = asyncio.run(routes_browser._spawn_cdp_process("about:blank", use_headless=True))
    assert res["running"] is True
    assert seen_argv
    assert seen_argv[0][:7] == [
        "/usr/bin/systemd-run",
        "--user",
        "--scope",
        "--quiet",
        "--collect",
        "-p",
        "OOMPolicy=continue",
    ]
    assert "/usr/bin/google-chrome" in seen_argv[0]


def test_configure_logging_creates_0600_rotating_logs_and_ring_buffer(tmp_path):
    """#425: configure_logging creates 0700 dir, 0600 rotating logs, routes levels cleanly, and is idempotent."""
    diagnostics.clear_diagnostics_state_for_tests()
    log_dir = tmp_path / "diag_logs"
    info = diagnostics.configure_logging(log_dir=log_dir, enable_faulthandler=False)
    info2 = diagnostics.configure_logging(log_dir=log_dir, enable_faulthandler=False)
    assert info["log_dir"] == info2["log_dir"]

    diag_handlers = [h for h in logging.getLogger("aim-connect").handlers if getattr(h, "_aim_diag_handler", False)]
    assert len(diag_handlers) == 3  # app_log, err_log, ring_buffer

    assert stat.S_IMODE(log_dir.stat().st_mode) == 0o700
    app_log = log_dir / "aim-connect.log"
    err_log = log_dir / "errors.log"
    assert stat.S_IMODE(app_log.stat().st_mode) == 0o600
    assert stat.S_IMODE(err_log.stat().st_mode) == 0o600

    aim_logger = logging.getLogger("aim-connect")
    aim_logger.info("info-only diagnostic sentinel")
    aim_logger.error("error diagnostic sentinel Bearer supersecret12345")
    for h in diag_handlers:
        h.flush()

    assert "info-only diagnostic sentinel" in app_log.read_text(encoding="utf-8")
    assert "info-only diagnostic sentinel" not in err_log.read_text(encoding="utf-8")
    assert "error diagnostic sentinel" in err_log.read_text(encoding="utf-8")

    events = diagnostics.get_recent_events(limit=10)
    assert any("error diagnostic sentinel" in e["message"] for e in events)
    assert not any("supersecret12345" in e["message"] for e in events)


def test_redact_sensitive_text_scrubs_tokens_and_passwords():
    raw = "Auth failed Bearer eyJhbGciOiJIUzI1NiJ9.abcdef token=tok_987654321 password=mysecretpass x-api-token: abcdef123456"
    redacted = diagnostics.redact_sensitive_text(raw)
    assert "eyJhbGciOiJIUzI1NiJ9" not in redacted
    assert "tok_987654321" not in redacted
    assert "mysecretpass" not in redacted
    assert "abcdef123456" not in redacted
    assert "[REDACTED]" in redacted


def test_client_error_endpoint_auth_sanitization_and_rate_limit(monkeypatch, tmp_path):
    """#425: POST /api/diagnostics/client-error requires auth, strips URL query/secrets, and enforces rate limit."""
    diagnostics.clear_diagnostics_state_for_tests()
    diagnostics.configure_logging(log_dir=tmp_path / "logs", enable_faulthandler=False)

    admin_tok = "d" * 64
    user_tok = "u" * 64
    monkeypatch.setitem(
        main.VALID_API_TOKENS,
        admin_tok,
        {"expires": time.time() + 3600, "user": "admin", "username": "admin", "role": "admin", "prefix": ""},
    )
    monkeypatch.setitem(
        main.VALID_API_TOKENS,
        user_tok,
        {"expires": time.time() + 3600, "user": "viewer", "username": "viewer", "role": "user", "prefix": "v-"},
    )
    monkeypatch.setattr(main, "ALLOWED_IPS", "")

    client = TestClient(main.app)

    # Unauthenticated rejected
    unauth = client.post("/api/diagnostics/client-error", json={"message": "boom"})
    assert unauth.status_code in (401, 403)

    # Authenticated non-admin can report a UI crash, with secrets/query scrubbed
    ok = client.post(
        "/api/diagnostics/client-error",
        headers={"x-api-token": user_tok},
        json={
            "source": "ErrorBoundary",
            "message": "Render failed Bearer secret_token_xyz123",
            "stack": "Error: boom\n  at App.jsx:10 token=secret_inline_999",
            "component_stack": "in App\n  in ErrorBoundary",
            "url": "https://example.test/cockpit?token=should_strip#hash_secret",
            "build_id": "index-test.js",
            "session": "demo-session",
        },
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["ok"] is True
    assert body["event_id"]
    assert ok.headers.get("x-request-id")

    # Non-admin cannot read /api/diagnostics/recent or trigger /thread-dump
    assert client.get("/api/diagnostics/recent", headers={"x-api-token": user_tok}).status_code == 403
    assert client.post("/api/diagnostics/thread-dump", headers={"x-api-token": user_tok}).status_code == 403

    # Admin can inspect sanitized recent events and process health
    recent = client.get("/api/diagnostics/recent?limit=10", headers={"x-api-token": admin_tok})
    assert recent.status_code == 200
    rec_json = recent.json()
    assert rec_json["process"]["pid"] > 0
    assert rec_json["process"]["threads"] >= 1
    fe_events = [e for e in rec_json["events"] if e["source"] == "frontend:ErrorBoundary"]
    assert fe_events
    ev = fe_events[0]
    assert ev["url"] == "https://example.test/cockpit"
    assert "should_strip" not in ev["url"]
    assert "secret_token_xyz123" not in ev["message"]
    assert "secret_inline_999" not in ev.get("stack", "")

    # Admin thread-dump returns live Python thread frames
    dump = client.post("/api/diagnostics/thread-dump", headers={"x-api-token": admin_tok})
    assert dump.status_code == 200
    dump_json = dump.json()
    assert dump_json["thread_count"] >= 1
    assert isinstance(dump_json["threads"], list) and dump_json["threads"][0]["stack"]

    # Rate limit triggers 429
    monkeypatch.setattr(diagnostics, "CLIENT_ERROR_RATE_LIMIT", 2)
    diagnostics.clear_diagnostics_state_for_tests()
    assert client.post("/api/diagnostics/client-error", headers={"x-api-token": user_tok}, json={"message": "m1"}).status_code == 200
    assert client.post("/api/diagnostics/client-error", headers={"x-api-token": user_tok}, json={"message": "m2"}).status_code == 200
    assert client.post("/api/diagnostics/client-error", headers={"x-api-token": user_tok}, json={"message": "m3"}).status_code == 429


def test_passive_token_endpoints_includes_client_error_beacon():
    assert ("POST", "/api/diagnostics/client-error") in main.PASSIVE_TOKEN_ENDPOINTS


def test_fastapi_diagnostics_middleware_logs_unhandled_500_with_request_id(tmp_path):
    """#425: Unhandled route exceptions return clean 500 JSON with X-Request-Id and record traceback."""
    diagnostics.clear_diagnostics_state_for_tests()
    log_dir = tmp_path / "mw_logs"
    diagnostics.configure_logging(log_dir=log_dir, enable_faulthandler=False)

    isolated_app = FastAPI()
    diagnostics.install_fastapi_diagnostics(isolated_app)

    @isolated_app.get("/explode")
    def explode():
        raise RuntimeError("synthetic boom value")

    client = TestClient(isolated_app, raise_server_exceptions=False)
    resp = client.get("/explode", headers={"X-Request-Id": "req-abc-123"})
    assert resp.status_code == 500
    assert resp.headers.get("x-request-id") == "req-abc-123"
    assert resp.json() == {"detail": "Internal Server Error", "request_id": "req-abc-123"}

    events = diagnostics.get_recent_events(limit=5)
    assert any("synthetic boom value" in (e.get("stack", "") + e.get("message", "")) for e in events)
    assert any(e.get("request_id") == "req-abc-123" for e in events)


def test_resolve_log_dir_falls_back_to_aim_auth_dir_and_tempdir_on_readonly_root(monkeypatch, tmp_path):
    """#425: Mode B hosts with read-only repo root fall back to AIM_AUTH_DIR/logs or tempdir cleanly."""
    ro_root = tmp_path / "readonly_repo"
    ro_root.mkdir()
    ro_root.chmod(0o555)
    auth_dir = tmp_path / "auth_state"
    auth_dir.mkdir()
    try:
        monkeypatch.delenv("AIM_LOG_DIR", raising=False)
        monkeypatch.setenv("AIM_AUTH_DIR", str(auth_dir))
        resolved = diagnostics.resolve_log_dir(default_root=str(ro_root))
        assert resolved == auth_dir / "logs"
        assert resolved.is_dir()

        # Without AIM_AUTH_DIR, read-only root falls back cleanly to tempdir instead of raising PermissionError
        monkeypatch.delenv("AIM_AUTH_DIR", raising=False)
        fallback = diagnostics.resolve_log_dir(default_root=str(ro_root))
        assert fallback.is_dir()
        assert fallback != ro_root / "logs"
    finally:
        ro_root.chmod(0o755)

