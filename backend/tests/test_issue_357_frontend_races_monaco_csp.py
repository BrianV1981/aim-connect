"""TDD regression suite for Issue #357 (CONN-EGM-013):
- Async session-switch AbortController/sequence guards & Blob URL revocation on eviction
- `/ws/browser` bounded reconnect, `expireSession()` mic/timer cleanup, `LiveTranscriptStage` scroll stability, & separate `voiceInterimText`
- Local `monaco-editor` bundle & strict `Content-Security-Policy` without `cdn.jsdelivr.net`
- Mode A `Integrations Vault` visibility (`hosted_modules_enabled` in `/api/node-info` & `SettingsModal.jsx`)
- Shared `dashboard_jwt.verify_gateway_jwt` & `routes_sessions.synthesize_speech_response` deduplication
"""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

from fastapi.testclient import TestClient


REPO_ROOT = Path(__file__).resolve().parents[2]


def test_async_session_guards_node_suite():
    test_file = REPO_ROOT / "frontend" / "src" / "asyncSessionGuards.test.js"
    proc = subprocess.run(
        ["node", "--test", str(test_file)],
        cwd=str(REPO_ROOT / "frontend"),
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert proc.returncode == 0, f"node --test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"


def test_csp_removes_jsdelivr_and_node_info_exposes_hosted_flag(monkeypatch):
    import main

    monkeypatch.delenv("AIM_ENABLE_HOSTED_MODULES", raising=False)
    monkeypatch.delenv("AIM_ENABLE_ANALYST_MODULES", raising=False)
    monkeypatch.delenv("AIM_ENABLE_LEADDEED_MODULES", raising=False)
    monkeypatch.delenv("AIM_GATEWAY_SIGNING_SECRET", raising=False)
    monkeypatch.delenv("LEADDEED_DOWNLOAD_SIGNING_SECRET", raising=False)
    monkeypatch.setenv("ALLOW_HTTP", "true")

    client = TestClient(main.app)
    res = client.get("/api/node-info")
    assert res.status_code == 200
    csp = res.headers.get("Content-Security-Policy", "")
    assert "cdn.jsdelivr.net" not in csp
    assert "script-src 'self' blob:" in csp

    body = res.json()
    assert body.get("hosted_modules_enabled") is False

    pkg = json.loads((REPO_ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    assert "monaco-editor" in pkg.get("dependencies", {})
    assert (REPO_ROOT / "frontend" / "src" / "monacoSetup.js").is_file()


def test_frontend_components_wire_session_guards_reconnect_and_mode_a_vault():
    app_jsx = (REPO_ROOT / "frontend" / "src" / "App.jsx").read_text(encoding="utf-8")
    file_exp_jsx = (REPO_ROOT / "frontend" / "src" / "components" / "FileExplorer.jsx").read_text(encoding="utf-8")
    browser_jsx = (REPO_ROOT / "frontend" / "src" / "components" / "BrowserPane.jsx").read_text(encoding="utf-8")
    live_stage_jsx = (REPO_ROOT / "frontend" / "src" / "components" / "LiveTranscriptStage.jsx").read_text(encoding="utf-8")
    settings_jsx = (REPO_ROOT / "frontend" / "src" / "components" / "SettingsModal.jsx").read_text(encoding="utf-8")

    # FileExplorer uses createAsyncRequestGate + appendTabWithLimitAndRevoke + local monacoSetup
    assert "createAsyncRequestGate" in file_exp_jsx
    assert "appendTabWithLimitAndRevoke" in file_exp_jsx
    assert "monacoSetup" in file_exp_jsx

    # BrowserPane reconnects /ws/browser with backoff and binds screenshot session at click time
    assert "computeBrowserWsReconnectDelay" in browser_jsx
    assert "onAttachToComposer?.(" in browser_jsx
    assert "originSession" in browser_jsx

    # App.jsx stops recognitionRef & fitIntervalRef on expireSession, binds paste to originSession, and keeps textarea value pure
    assert "recognitionRef.current.stop()" in app_jsx
    assert "fitIntervalRef" in app_jsx
    assert "value={composerText}" in app_jsx
    assert "buildComposerDisplayValue(composerText, voiceInterimText)" not in app_jsx

    # LiveTranscriptStage stabilizes fetchLiveTurns callback against fleetItem.vessel poll churn
    assert "fleetVesselRef" in live_stage_jsx

    # SettingsModal gates Integrations Vault on hosted_modules_enabled + agent-* session
    assert "showIntegrationsVault" in settings_jsx


def test_shared_gateway_jwt_and_tts_deduplication(monkeypatch):
    import base64
    import hashlib
    import hmac

    import dashboard_jwt
    import routes_joshua_analyst as rja
    import routes_sessions as rs

    secret = "test_gateway_secret_for_357_dedup_minimum_32_bytes"
    monkeypatch.setenv("AIM_GATEWAY_SIGNING_SECRET", secret)

    payload = {"e": "Operator@Example.com", "p": "ai-analyst", "exp": time.time() + 600}
    body_b64 = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii").rstrip("=")
    sig_b64 = (
        base64.urlsafe_b64encode(hmac.new(secret.encode("utf-8"), body_b64.encode("utf-8"), hashlib.sha256).digest())
        .decode("ascii")
        .rstrip("=")
    )
    tok = f"{body_b64}.{sig_b64}"

    decoded, raw = dashboard_jwt.verify_gateway_jwt(authorization=f"Bearer {tok}")
    assert decoded["e"] == "Operator@Example.com"
    assert raw == tok

    email, raw2 = rja.verify_analyst_jwt(authorization=f"Bearer {tok}")
    assert email == "operator@example.com"
    assert raw2 == tok

    assert hasattr(rs, "synthesize_speech_response")
    assert hasattr(rs, "list_installed_tts_voices")
