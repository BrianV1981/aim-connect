"""TDD regression suite for Issue #358 (CONN-EGM-014):
- Multi-slot `(username, otp) -> expiry_ts` TOTP replay cache (`90s` window)
- `AIM_AUTH_DIR` (`/app/auth_data`) persistence for `macros.json` & `.aim_*` state files
- OSC-8 hyperlink protocol allowlist + `target="_blank" rel="noopener noreferrer"`
- Reactive `apiToken` prop passed to `BrowserPane`
- Mobile `index.html` zoom accessibility, Welcome screen History/Cmd+K buttons & modal `role="dialog" aria-modal="true"`
- Stray `print()` & dead-import cleanup in `main.py`, `ws_handler.py`, `routes_forensics.py`
"""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

import bcrypt
import pyotp
from fastapi.testclient import TestClient


REPO_ROOT = Path(__file__).resolve().parents[2]


def test_multi_slot_totp_replay_cache_prevents_cross_user_eviction(monkeypatch):
    import main
    import routes_auth

    secret_alice = pyotp.random_base32()
    secret_bob = pyotp.random_base32()
    pw_hash = bcrypt.hashpw(b"SharedTestPass!1", bcrypt.gensalt()).decode("utf-8")
    pp_alice = bcrypt.hashpw(b"AlicePhrase", bcrypt.gensalt()).decode("utf-8")
    pp_bob = bcrypt.hashpw(b"BobPhrase", bcrypt.gensalt()).decode("utf-8")

    fake_users = {
        "alice": {
            "passphrase_hash": pp_alice,
            "password_hash": pw_hash,
            "totp_secret": secret_alice,
            "role": "admin",
            "sessions_prefix": "",
        },
        "bob": {
            "passphrase_hash": pp_bob,
            "password_hash": pw_hash,
            "totp_secret": secret_bob,
            "role": "user",
            "sessions_prefix": "bob-",
        },
    }
    monkeypatch.setattr(routes_auth, "users_db", fake_users)
    monkeypatch.setattr(routes_auth, "save_tokens", lambda: None)
    monkeypatch.setenv("ALLOW_HTTP", "true")

    otp_alice = pyotp.TOTP(secret_alice).now()
    otp_bob = pyotp.TOTP(secret_bob).now()

    client = TestClient(main.app)

    # 1. Alice logs in with otp_alice -> 200
    r1 = client.post(
        "/api/auth",
        json={"token": otp_alice, "password": "SharedTestPass!1", "passphrase": "AlicePhrase"},
    )
    assert r1.status_code == 200
    main.VALID_API_TOKENS.pop(r1.json()["api_token"], None)

    # 2. Bob logs in immediately after with otp_bob -> 200 (previously overwrote single _last_used_totp!)
    r2 = client.post(
        "/api/auth",
        json={"token": otp_bob, "password": "SharedTestPass!1", "passphrase": "BobPhrase"},
    )
    assert r2.status_code == 200
    main.VALID_API_TOKENS.pop(r2.json()["api_token"], None)

    # 3. Replaying Alice's otp_alice within the 90s replay window MUST STILL fail with 401!
    r3 = client.post(
        "/api/auth",
        json={"token": otp_alice, "password": "SharedTestPass!1", "passphrase": "AlicePhrase"},
    )
    assert r3.status_code == 401


def test_docker_auth_state_dir_persists_macros_and_aim_state_files(tmp_path, monkeypatch):
    import main
    import pane_sessions
    import recent_sessions
    import routes_files
    import tmux_workspace_manager as twm

    auth_dir = tmp_path / "auth_data"
    auth_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("AIM_AUTH_DIR", str(auth_dir))
    monkeypatch.setattr(main, "AUTH_STATE_DIR", str(auth_dir))
    monkeypatch.delenv("AIM_RECENT_SESSIONS_FILE", raising=False)
    monkeypatch.delenv("AIM_PANE_SESSIONS_FILE", raising=False)
    monkeypatch.delenv("AIM_TMUX_SETTINGS_FILE", raising=False)
    monkeypatch.delenv("AIM_DASHBOARD_CONFIG_FILE", raising=False)
    monkeypatch.setenv("ALLOW_HTTP", "true")

    # Verify store paths resolve inside AIM_AUTH_DIR when set
    assert recent_sessions.store_path().parent == auth_dir
    assert pane_sessions.manifest_path().parent == auth_dir
    assert twm._get_settings_file_path().parent == auth_dir

    tok = "tok-358-macros"
    main.VALID_API_TOKENS[tok] = {"role": "admin", "expires": time.time() + 3600}
    try:
        client = TestClient(main.app)
        headers = {"X-API-Token": tok}
        save_res = client.post(
            "/api/macros",
            headers=headers,
            json={"macros": [{"id": "m358", "label": "DockerMacro", "cmd": "ls\r"}]},
        )
        assert save_res.status_code == 200
        assert (auth_dir / "macros.json").is_file()

        get_res = client.get("/api/macros", headers=headers)
        assert get_res.status_code == 200
        assert get_res.json()[0]["label"] == "DockerMacro"
        assert Path(routes_files.get_macros_file_path()).parent == auth_dir
    finally:
        main.VALID_API_TOKENS.pop(tok, None)


def test_osc8_sanitization_mobile_a11y_modals_and_backend_hygiene():
    # 1. OSC-8 link sanitization node test suite
    test_file = REPO_ROOT / "frontend" / "src" / "scrollbackSelection.test.js"
    proc = subprocess.run(
        ["node", "--test", str(test_file)],
        cwd=str(REPO_ROOT / "frontend"),
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert proc.returncode == 0, f"node --test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"

    scrollback_jsx = (REPO_ROOT / "frontend" / "src" / "components" / "ScrollbackOverlay.jsx").read_text(encoding="utf-8")
    assert "sanitizeScrollbackHtml" in scrollback_jsx

    # 2. index.html WCAG 1.4.4 viewport allows pinch-to-zoom
    index_html = (REPO_ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    assert "user-scalable=no" not in index_html
    assert "maximum-scale=1.0" not in index_html

    # 3. App.jsx passes reactive apiToken state to BrowserPane & renders Welcome History + Cmd+K triggers
    app_jsx = (REPO_ROOT / "frontend" / "src" / "App.jsx").read_text(encoding="utf-8")
    browser_jsx = (REPO_ROOT / "frontend" / "src" / "components" / "BrowserPane.jsx").read_text(encoding="utf-8")
    assert "apiToken={apiToken}" in app_jsx
    assert "aim-api-token" not in browser_jsx
    assert "HISTORY VAULT" in app_jsx
    assert "COMMAND PALETTE" in app_jsx

    # 4. Modals expose role="dialog" and aria-modal="true"
    for modal_name in (
        "DeleteSessionModal.jsx",
        "ForensicsModal.jsx",
        "MacroLibraryModal.jsx",
        "ResurrectSaveModal.jsx",
        "SelectiveRestoreModal.jsx",
        "SettingsModal.jsx",
        "SpawnSessionModal.jsx",
        "TokenGrabberModal.jsx",
    ):
        modal_src = (REPO_ROOT / "frontend" / "src" / "components" / modal_name).read_text(encoding="utf-8")
        assert 'role="dialog"' in modal_src, f"{modal_name} missing role='dialog'"
        assert 'aria-modal="true"' in modal_src, f"{modal_name} missing aria-modal='true'"

    # 5. Backend dead-code & stray print() cleanup
    ws_src = (REPO_ROOT / "backend" / "ws_handler.py").read_text(encoding="utf-8")
    main_src = (REPO_ROOT / "backend" / "main.py").read_text(encoding="utf-8")
    forensics_src = (REPO_ROOT / "backend" / "routes_forensics.py").read_text(encoding="utf-8")

    assert "print(" not in ws_src
    assert "from fastapi import Query" not in main_src
    assert "_last_used_totp" not in main_src
    assert "FROM_HEADER_RE" not in forensics_src
