"""TDD suite for #424: Browser tab pin/reload/close-pinned protection & expanded /api/browser/settings."""

from __future__ import annotations

import asyncio
import json
import time
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

import main
import routes_browser


@pytest.fixture
def client():
    return TestClient(main.app)


@pytest.fixture
def admin_token():
    tok = "test-admin-token-424"
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 1800,
        "user": "admin",
        "role": "admin",
        "prefix": "",
    }
    yield tok
    main.VALID_API_TOKENS.pop(tok, None)


def test_browser_tab_pin_locks_left_and_protects_from_close_all(client, admin_token, tmp_path, monkeypatch):
    """#424: Pinning moves tab left in _merge_tabs_with_leases and keep_pinned protects it during close-all."""
    monkeypatch.setattr(routes_browser, "_get_profile_dir", lambda: str(tmp_path))

    raw_tabs = [
        {"id": "TAB_A", "type": "page", "title": "First", "url": "https://a.example"},
        {"id": "TAB_B", "type": "page", "title": "Second", "url": "https://b.example"},
        {"id": "TAB_C", "type": "page", "title": "Third", "url": "https://c.example"},
    ]

    with patch.object(
        routes_browser,
        "_collect_browser_status",
        AsyncMock(return_value={"running": True, "tabs": routes_browser._merge_tabs_with_leases(raw_tabs)}),
    ):
        r_pin = client.post(
            "/api/browser/tabs/TAB_C/pin",
            headers={"x-api-token": admin_token},
            json={"pinned": True},
        )
    assert r_pin.status_code == 200
    assert r_pin.json()["pinned"] is True

    merged = routes_browser._merge_tabs_with_leases(raw_tabs)
    assert [t["id"] for t in merged] == ["TAB_C", "TAB_A", "TAB_B"]
    assert merged[0]["pinned"] is True
    assert merged[1]["pinned"] is False

    # close-all keeps pinned tabs by default
    closed_calls = []

    async def fake_http_text(path, method="GET", timeout=2.0):
        closed_calls.append(path)
        return "Target is closing"

    with (
        patch.object(
            routes_browser,
            "_collect_browser_status",
            AsyncMock(return_value={"running": True, "tabs": merged}),
        ),
        patch.object(routes_browser, "_cdp_http_text", side_effect=fake_http_text),
    ):
        r_close_all = client.post(
            "/api/browser/tabs/close-all",
            headers={"x-api-token": admin_token},
            json={"keep_leased": False},
        )
    assert r_close_all.status_code == 200
    assert "/json/close/TAB_C" not in closed_calls
    assert "/json/close/TAB_A" in closed_calls
    assert "/json/close/TAB_B" in closed_calls


def test_browser_tab_reload_dispatches_cdp_page_reload(client, admin_token):
    """#424: POST /api/browser/tabs/{id}/reload sends Page.reload over loopback CDP."""
    sent = []

    class _Ws:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def send(self, payload):
            sent.append(json.loads(payload))

        async def recv(self):
            return json.dumps({"id": sent[-1]["id"], "result": {}})

    with (
        patch.object(
            routes_browser,
            "_resolve_target_ws",
            AsyncMock(return_value=("TAB_R", "ws://127.0.0.1:9222/devtools/page/TAB_R", {})),
        ),
        patch.object(routes_browser.websockets, "connect", return_value=_Ws()),
    ):
        r = client.post("/api/browser/tabs/TAB_R/reload", headers={"x-api-token": admin_token})
    assert r.status_code == 200
    assert r.json() == {"target_id": "TAB_R", "reloaded": True}
    assert sent[0]["method"] == "Page.reload"


def test_expanded_browser_settings_persist_and_validate(client, admin_token, tmp_path, monkeypatch):
    """#424: /api/browser/settings persists new-tab URL, mute_new_tabs, idle_shutdown_minutes, quality, and auto_control."""
    monkeypatch.setattr(routes_browser, "_get_profile_dir", lambda: str(tmp_path))

    r_put = client.put(
        "/api/browser/settings",
        headers={"x-api-token": admin_token},
        json={
            "default_new_tab_url": "https://docs.python.org",
            "mute_new_tabs": True,
            "idle_shutdown_minutes": 30,
            "screencast_quality": "hd",
            "auto_control_operator_tabs": False,
        },
    )
    assert r_put.status_code == 200
    data = r_put.json()
    assert data["default_new_tab_url"] == "https://docs.python.org"
    assert data["mute_new_tabs"] is True
    assert data["idle_shutdown_minutes"] == 30
    assert data["screencast_quality"] == "hd"
    assert data["auto_control_operator_tabs"] is False
    assert routes_browser._resolve_screencast_quality_params() == {"quality": 88, "everyNthFrame": 1}

    # Invalid quality & invalid URL rejected (400)
    assert client.put(
        "/api/browser/settings",
        headers={"x-api-token": admin_token},
        json={"screencast_quality": "ultra-fake"},
    ).status_code == 400
    assert client.put(
        "/api/browser/settings",
        headers={"x-api-token": admin_token},
        json={"default_new_tab_url": "javascript:alert(1)"},
    ).status_code == 400
    assert client.put(
        "/api/browser/settings",
        headers={"x-api-token": admin_token},
        json={"idle_shutdown_minutes": 2},
    ).status_code == 400


def test_idle_reaper_stops_browser_only_when_unleased_and_no_bridges(tmp_path, monkeypatch):
    """#424: _maybe_reap_idle_browser stops idle daemon only when no WS bridges and no leased agent tabs exist."""
    monkeypatch.setattr(routes_browser, "_get_profile_dir", lambda: str(tmp_path))
    routes_browser._write_browser_settings({"idle_shutdown_minutes": 15})
    routes_browser._touch_browser_activity(1000.0)
    stop_mock = AsyncMock(return_value=True)
    monkeypatch.setattr(routes_browser, "_stop_cdp_daemon_process", stop_mock)

    # Leased tab blocks reaping
    reaped_leased = asyncio.run(
        routes_browser._maybe_reap_idle_browser([{"id": "T1", "lease": "agent-1"}], now=2000.0)
    )
    assert reaped_leased is False
    assert stop_mock.await_count == 0

    # Idle past 15 minutes with no bridges and no leases -> reaps
    routes_browser._touch_browser_activity(1000.0)
    reaped_idle = asyncio.run(
        routes_browser._maybe_reap_idle_browser([{"id": "T1", "lease": ""}], now=1950.0)
    )
    assert reaped_idle is True
    assert stop_mock.await_count == 1
