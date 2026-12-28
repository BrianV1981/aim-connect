"""TDD suite for #419: Co-Pilot local_view_url ticket & /api/browser/start URL opening when already running."""

from __future__ import annotations

import time
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

import main
import routes_browser
import routes_files


@pytest.fixture
def client():
    return TestClient(main.app)


@pytest.fixture
def admin_token():
    tok = "test-admin-token-419"
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 1800,
        "user": "admin",
        "role": "admin",
        "prefix": "",
    }
    yield tok
    main.VALID_API_TOKENS.pop(tok, None)


def test_file_view_ticket_returns_loopback_url_accepted_by_copilot_in_hosted_mode(
    client, admin_token, tmp_path, monkeypatch
):
    """#419: /api/file/view-ticket mints local_view_url accepted by Co-Pilot even when hosted_modules_enabled=true."""
    fake_home = tmp_path / "home"
    proj_dir = fake_home / "demo-proj"
    proj_dir.mkdir(parents=True)
    target = proj_dir / "HANDOFF.md"
    target.write_text("# Handoff\n", encoding="utf-8")

    monkeypatch.setattr(routes_files, "HOME_DIR", str(fake_home))
    monkeypatch.setattr(routes_files, "AIM_CONNECT_ROOT", str(proj_dir))
    monkeypatch.setenv("AIM_ENABLE_HOSTED_MODULES", "true")

    r = client.post(
        "/api/file/view-ticket",
        headers={"x-api-token": admin_token},
        json={"path": str(target)},
    )
    assert r.status_code == 200
    data = r.json()
    assert data["local_view_url"].startswith("http://127.0.0.1:")
    assert "/api/file/view?" in data["local_view_url"]

    # Co-Pilot URL validator accepts the loopback ticket URL even while file:// stays blocked in hosted mode
    assert routes_browser._normalize_nav_url(data["local_view_url"]) == data["local_view_url"]
    with pytest.raises(ValueError):
        routes_browser._normalize_nav_url(f"file://{target}")

    # Serving the ticket URL works
    r_view = client.get(data["view_url"])
    assert r_view.status_code == 200
    assert "# Handoff" in r_view.text


def test_browser_start_opens_explicit_url_even_when_daemon_already_running(client, admin_token):
    """#419: POST /api/browser/start opens a new foreground tab when Chrome is already running and url is given."""
    existing_status = {
        "running": True,
        "tabs": [{"id": "OLDTAB1", "title": "Old", "url": "https://example.com"}],
    }
    refreshed_status = {
        "running": True,
        "tabs": [
            {"id": "NEWTAB2", "title": "Handoff", "url": "http://127.0.0.1:8000/api/file/view?path=/x&vt=t"},
            {"id": "OLDTAB1", "title": "Old", "url": "https://example.com"},
        ],
    }

    collect_mock = AsyncMock(side_effect=[existing_status, refreshed_status])
    open_tab_mock = AsyncMock(return_value={"id": "NEWTAB2"})

    with (
        patch.object(routes_browser, "_collect_browser_status", collect_mock),
        patch.object(routes_browser, "_cdp_open_tab", open_tab_mock),
    ):
        r = client.post(
            "/api/browser/start",
            headers={"x-api-token": admin_token},
            json={"mode": "auto", "url": "http://127.0.0.1:8000/api/file/view?path=/x&vt=t"},
        )

    assert r.status_code == 200
    body = r.json()
    assert body["started"] is False
    assert body["opened_target_id"] == "NEWTAB2"
    open_tab_mock.assert_awaited_once_with(
        "http://127.0.0.1:8000/api/file/view?path=/x&vt=t",
        background=False,
    )

    # Without an explicit url, /api/browser/start stays a pure status check (no extra tab opened)
    collect_mock2 = AsyncMock(return_value=existing_status)
    open_tab_mock2 = AsyncMock()
    with (
        patch.object(routes_browser, "_collect_browser_status", collect_mock2),
        patch.object(routes_browser, "_cdp_open_tab", open_tab_mock2),
    ):
        r2 = client.post(
            "/api/browser/start",
            headers={"x-api-token": admin_token},
            json={"mode": "auto", "url": ""},
        )
    assert r2.status_code == 200
    assert "opened_target_id" not in r2.json()
    open_tab_mock2.assert_not_awaited()
