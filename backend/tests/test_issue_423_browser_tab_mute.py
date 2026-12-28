"""TDD suite for #423: Per-tab speaker mute/unmute via POST /api/browser/tabs/{target_id}/mute."""

from __future__ import annotations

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
    tok = "test-admin-token-423"
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 1800,
        "user": "admin",
        "role": "admin",
        "prefix": "",
    }
    yield tok
    main.VALID_API_TOKENS.pop(tok, None)


class _FakeCdpWs:
    def __init__(self):
        self.sent: list[dict] = []
        self._queue: list[str] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def send(self, payload: str):
        msg = json.loads(payload)
        self.sent.append(msg)
        req_id = msg["id"]
        method = msg["method"]
        if method == "Page.addScriptToEvaluateOnNewDocument":
            self._queue.append(json.dumps({"id": req_id, "result": {"identifier": "script-mute-1"}}))
        elif method == "Runtime.evaluate":
            self._queue.append(
                json.dumps({"id": req_id, "result": {"result": {"value": {"muted": True, "mediaCount": 2}}}})
            )
        else:
            self._queue.append(json.dumps({"id": req_id, "result": {}}))

    async def recv(self) -> str:
        return self._queue.pop(0)


def test_tab_mute_unmute_persists_state_and_exposes_muted_in_tab_list(client, admin_token, tmp_path, monkeypatch):
    """#423: POST /api/browser/tabs/{id}/mute mutes & unmutes via CDP and surfaces muted=True/False in tabs."""
    monkeypatch.setattr(routes_browser, "_get_profile_dir", lambda: str(tmp_path))
    routes_browser._TAB_MUTE_SCRIPT_IDS.clear()

    # Unauthenticated rejected
    assert client.post("/api/browser/tabs/TAB123/mute", json={"muted": True}).status_code in (401, 403)
    # Invalid target_id rejected
    assert client.post(
        "/api/browser/tabs/bad..id/mute",
        headers={"x-api-token": admin_token},
        json={"muted": True},
    ).status_code == 400

    fake_ws_mute = _FakeCdpWs()
    with (
        patch.object(
            routes_browser,
            "_resolve_target_ws",
            AsyncMock(return_value=("TAB123", "ws://127.0.0.1:9222/devtools/page/TAB123", {})),
        ),
        patch.object(routes_browser.websockets, "connect", return_value=fake_ws_mute),
    ):
        r1 = client.post(
            "/api/browser/tabs/TAB123/mute",
            headers={"x-api-token": admin_token},
            json={"muted": True},
        )
    assert r1.status_code == 200
    body1 = r1.json()
    assert body1 == {"target_id": "TAB123", "muted": True, "applied": True, "media_count": 2}
    methods1 = [m["method"] for m in fake_ws_mute.sent]
    assert "Page.addScriptToEvaluateOnNewDocument" in methods1
    assert "Runtime.evaluate" in methods1

    # _merge_tabs_with_leases surfaces muted=True for TAB123 and muted=False for TAB999
    merged = routes_browser._merge_tabs_with_leases([
        {"id": "TAB123", "type": "page", "title": "YouTube", "url": "https://youtube.com"},
        {"id": "TAB999", "type": "page", "title": "Docs", "url": "https://example.com"},
    ])
    by_id = {t["id"]: t for t in merged}
    assert by_id["TAB123"]["muted"] is True
    assert by_id["TAB999"]["muted"] is False

    # Toggling with muted=None unmutes and removes the previous new-document script
    fake_ws_unmute = _FakeCdpWs()
    with (
        patch.object(
            routes_browser,
            "_resolve_target_ws",
            AsyncMock(return_value=("TAB123", "ws://127.0.0.1:9222/devtools/page/TAB123", {})),
        ),
        patch.object(routes_browser.websockets, "connect", return_value=fake_ws_unmute),
    ):
        r2 = client.post(
            "/api/browser/tabs/TAB123/mute",
            headers={"x-api-token": admin_token},
            json={},
        )
    assert r2.status_code == 200
    assert r2.json()["muted"] is False
    methods2 = [m["method"] for m in fake_ws_unmute.sent]
    assert "Page.removeScriptToEvaluateOnNewDocument" in methods2
    assert "Page.addScriptToEvaluateOnNewDocument" not in methods2

    merged_after = routes_browser._merge_tabs_with_leases([
        {"id": "TAB123", "type": "page", "title": "YouTube", "url": "https://youtube.com"},
    ])
    assert merged_after[0]["muted"] is False
