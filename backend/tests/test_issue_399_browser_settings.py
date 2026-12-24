"""TDD suite for #399: configurable browser download_dir settings API & live CDP bridge propagation."""

import json
import os
import time
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

import main
import routes_browser


@pytest.fixture
def client():
    return TestClient(main.app)


@pytest.fixture
def admin_token():
    tok = "test-admin-token-399"
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 1800,
        "user": "admin",
        "role": "admin",
        "prefix": "",
    }
    yield tok
    main.VALID_API_TOKENS.pop(tok, None)


def test_browser_settings_get_put_reset_and_security(client, admin_token, tmp_path, monkeypatch):
    """#399: GET/PUT /api/browser/settings persists download_dir in 0600 JSON, supports ~/Downloads & reset, and blocks unsafe paths."""
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    custom_dir = fake_home / "Downloads" / "flow-clips"

    monkeypatch.setattr(routes_browser, "HOME_DIR", str(fake_home))
    monkeypatch.setenv("AIM_BROWSER_STATE_DIR", str(state_dir))
    monkeypatch.delenv("AIM_BROWSER_DOWNLOAD_DIR", raising=False)

    # Unauthenticated rejected
    assert client.get("/api/browser/settings").status_code in (401, 403)
    assert client.put("/api/browser/settings", json={"download_dir": str(custom_dir)}).status_code in (401, 403)

    # Initial GET returns default ~/Downloads/aim-browser
    r0 = client.get("/api/browser/settings", headers={"x-api-token": admin_token})
    assert r0.status_code == 200
    d0 = r0.json()
    assert d0["default_download_dir"] == str(fake_home / "Downloads" / "aim-browser")
    assert d0["home_downloads_dir"] == str(fake_home / "Downloads")
    assert d0["effective_download_dir"] == str(fake_home / "Downloads" / "aim-browser")

    # Unsafe system path rejected
    r_bad = client.put(
        "/api/browser/settings",
        headers={"x-api-token": admin_token},
        json={"download_dir": "/etc/evil-downloads"},
    )
    assert r_bad.status_code == 400

    # Protected ~/.ssh rejected
    r_ssh = client.put(
        "/api/browser/settings",
        headers={"x-api-token": admin_token},
        json={"download_dir": str(fake_home / ".ssh")},
    )
    assert r_ssh.status_code == 400

    # Symlink inside HOME_DIR pointing outside allowed_roots must be rejected (#403 / CONN-033)
    outside_dir = tmp_path / "outside_root"
    outside_dir.mkdir()
    allowed_tmp = tmp_path / "allowed_tmp"
    allowed_tmp.mkdir()
    monkeypatch.setattr(routes_browser.tempfile, "gettempdir", lambda: str(allowed_tmp))
    symlink_escape = fake_home / "Downloads" / "escape_link"
    symlink_escape.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(str(outside_dir), str(symlink_escape))
    r_symlink = client.put(
        "/api/browser/settings",
        headers={"x-api-token": admin_token},
        json={"download_dir": str(symlink_escape)},
    )
    assert r_symlink.status_code == 400

    # Valid update via ~/Downloads/flow-clips expands, creates dir, persists with 0600 perms
    r_put = client.put(
        "/api/browser/settings",
        headers={"x-api-token": admin_token},
        json={"download_dir": "~/Downloads/flow-clips"},
    )
    assert r_put.status_code == 200
    dp = r_put.json()
    assert dp["effective_download_dir"] == str(custom_dir)
    assert os.path.isdir(custom_dir)

    settings_file = state_dir / "browser_settings.json"
    assert settings_file.is_file()
    assert (os.stat(settings_file).st_mode & 0o777) == 0o600
    assert routes_browser._get_downloads_dir() == str(custom_dir)

    # /api/browser/downloads now uses the updated directory
    (custom_dir / "clip.mp4").write_bytes(b"mp4data")
    r_dl = client.get("/api/browser/downloads", headers={"x-api-token": admin_token})
    assert r_dl.status_code == 200
    assert r_dl.json()["dir"] == str(custom_dir)
    assert any(item["name"] == "clip.mp4" for item in r_dl.json()["downloads"])

    # Empty string resets back to default ~/Downloads/aim-browser
    r_reset = client.put(
        "/api/browser/settings",
        headers={"x-api-token": admin_token},
        json={"download_dir": ""},
    )
    assert r_reset.status_code == 200
    assert r_reset.json()["effective_download_dir"] == str(fake_home / "Downloads" / "aim-browser")


def test_put_browser_settings_propagates_to_active_cdp_bridges(client, admin_token, tmp_path, monkeypatch):
    """#399: Saving download_dir immediately calls _configure_downloads() on active _ACTIVE_BROWSER_BRIDGES."""
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    monkeypatch.setattr(routes_browser, "HOME_DIR", str(fake_home))
    monkeypatch.setenv("AIM_BROWSER_STATE_DIR", str(state_dir))
    monkeypatch.delenv("AIM_BROWSER_DOWNLOAD_DIR", raising=False)

    class DummyWS:
        async def send_text(self, payload: str):
            pass

    bridge = routes_browser._CdpPageBridge("ws://127.0.0.1:9222/devtools/page/T1", "T1", DummyWS())
    bridge._configure_downloads = AsyncMock()
    routes_browser._ACTIVE_BROWSER_BRIDGES.add(bridge)
    try:
        res = client.put(
            "/api/browser/settings",
            headers={"x-api-token": admin_token},
            json={"download_dir": str(fake_home / "Downloads")},
        )
        assert res.status_code == 200
        bridge._configure_downloads.assert_awaited_once()
    finally:
        routes_browser._ACTIVE_BROWSER_BRIDGES.discard(bridge)
