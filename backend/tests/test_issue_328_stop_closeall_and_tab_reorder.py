import asyncio
import json
import os
import threading
import time

import pytest
import websockets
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
    routes_browser._KNOWN_TAB_ORDER.clear()
    routes_browser._RECENTLY_CLOSED_TARGETS.clear()

    tok = "d" * 64
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 3600,
        "user": "operator",
        "role": "admin",
        "prefix": "",
    }
    yield {"token": tok, "state_dir": state_dir, "profile_dir": profile_dir}
    main.VALID_API_TOKENS.pop(tok, None)


def test_tab_reorder_close_all_and_stop_browser_endpoints(admin_ctx, monkeypatch):
    """#328: Verify PUT /api/browser/tabs/order, POST /api/browser/tabs/close-all, and POST /api/browser/stop."""
    tabs_store = [
        {"id": "TAB_A", "type": "page", "title": "Alpha", "url": "https://a.example.com"},
        {"id": "TAB_B", "type": "page", "title": "Beta", "url": "https://b.example.com"},
        {"id": "TAB_C", "type": "page", "title": "Gamma", "url": "https://c.example.com"},
    ]
    daemon_alive = {"up": True}
    ready_evt = threading.Event()
    server_info = {}

    def _run_mock_cdp():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        async def http_handler(connection, request):
            from websockets.datastructures import Headers
            from websockets.http11 import Response

            if not daemon_alive["up"]:
                return Response(503, "Stopped", Headers(), b"")
            path = request.path
            port = server_info["port"]
            if path.startswith("/devtools/"):
                return None
            if path == "/json/version":
                body = json.dumps(
                    {
                        "Browser": "Chrome/158.0.0.0",
                        "User-Agent": "Mozilla/5.0 HeadlessChrome/158.0.0.0",
                        "webSocketDebuggerUrl": f"ws://127.0.0.1:{port}/devtools/browser/root",
                    }
                ).encode()
                return Response(200, "OK", Headers([("Content-Type", "application/json")]), body)
            if path == "/json/list":
                enriched = [
                    {**t, "webSocketDebuggerUrl": f"ws://127.0.0.1:{port}/devtools/page/{t['id']}"}
                    for t in tabs_store
                ]
                return Response(200, "OK", Headers([("Content-Type", "application/json")]), json.dumps(enriched).encode())
            if path.startswith("/json/close/"):
                tid = path.rsplit("/", 1)[-1]
                tabs_store[:] = [t for t in tabs_store if t["id"] != tid]
                return Response(200, "OK", Headers([("Content-Type", "text/plain")]), b"Target is closing")
            return Response(404, "Not Found", Headers(), b"{}")

        async def ws_handler(ws):
            async for raw in ws:
                msg = json.loads(raw)
                if msg.get("method") == "Browser.close":
                    daemon_alive["up"] = False
                    tabs_store.clear()
                if "id" in msg:
                    await ws.send(json.dumps({"id": msg["id"], "result": {}}))

        async def main_srv():
            stop_fut = loop.create_future()
            server_info["stop"] = lambda: loop.call_soon_threadsafe(
                lambda: not stop_fut.done() and stop_fut.set_result(True)
            )
            async with websockets.serve(ws_handler, "127.0.0.1", 0, process_request=http_handler) as srv:
                server_info["port"] = srv.sockets[0].getsockname()[1]
                ready_evt.set()
                await stop_fut

        loop.run_until_complete(main_srv())

    t = threading.Thread(target=_run_mock_cdp, daemon=True)
    t.start()
    assert ready_evt.wait(timeout=5.0)

    try:
        monkeypatch.setenv("AIM_BROWSER_CDP_PORT", str(server_info["port"]))
        client = TestClient(main.app)
        headers = {"X-API-Token": admin_ctx["token"]}

        # Initial order: TAB_A, TAB_B, TAB_C
        st0 = client.get("/api/browser/status", headers=headers).json()
        assert [x["id"] for x in st0["tabs"]] == ["TAB_A", "TAB_B", "TAB_C"]

        # 1. Reorder tabs via drag-and-drop -> TAB_C, TAB_A, TAB_B persists across /api/browser/status
        r_order = client.put(
            "/api/browser/tabs/order",
            headers=headers,
            json={"target_ids": ["TAB_C", "TAB_A", "TAB_B"]},
        )
        assert r_order.status_code == 200
        assert [x["id"] for x in r_order.json()["tabs"]] == ["TAB_C", "TAB_A", "TAB_B"]
        st1 = client.get("/api/browser/status", headers=headers).json()
        assert [x["id"] for x in st1["tabs"]] == ["TAB_C", "TAB_A", "TAB_B"]

        # 2. Close all tabs -> closes TAB_A, TAB_B, TAB_C in one call
        r_close_all = client.post("/api/browser/tabs/close-all", headers=headers, json={})
        assert r_close_all.status_code == 200
        assert r_close_all.json()["closed_count"] == 3
        assert r_close_all.json()["tabs"] == []

        # 3. Stop browser daemon -> shuts down :9222 cleanly
        r_stop = client.post("/api/browser/stop", headers=headers)
        assert r_stop.status_code == 200
        assert r_stop.json()["running"] is False
        assert r_stop.json()["stopped"] is True
    finally:
        if "stop" in server_info:
            server_info["stop"]()
        t.join(timeout=2.0)


def test_browser_pane_allows_last_tab_close_close_all_quit_and_tab_drag_drop():
    pane_path = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "src", "components", "BrowserPane.jsx")
    )
    with open(pane_path, "r", encoding="utf-8") as fh:
        src = fh.read()
    assert "tabs.length > 1 &&" not in src
    assert "/api/browser/stop" in src
    assert "/api/browser/tabs/close-all" in src
    assert "/api/browser/tabs/order" in src
    assert "draggable" in src
