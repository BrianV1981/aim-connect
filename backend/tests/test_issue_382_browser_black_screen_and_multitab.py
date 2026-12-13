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
def admin_token(monkeypatch, tmp_path):
    state_dir = tmp_path / "aim-browser-state"
    state_dir.mkdir()
    profile_dir = tmp_path / "aim-browser-profile"
    profile_dir.mkdir()
    monkeypatch.setenv("AIM_BROWSER_STATE_DIR", str(state_dir))
    monkeypatch.setenv("CDP_PROFILE_DIR", str(profile_dir))

    tok = "c" * 64
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 3600,
        "user": "operator",
        "role": "admin",
        "prefix": "",
    }
    yield {"token": tok, "state_dir": state_dir, "profile_dir": profile_dir}
    main.VALID_API_TOKENS.pop(tok, None)


def _start_mock_cdp_server(*, user_agent: str, emit_screencast_frame: bool = True):
    cdp_commands = []
    tabs_store = [
        {
            "id": "AGENT_TAB_1",
            "type": "page",
            "title": "Agent Work",
            "url": "https://example.com/",
        }
    ]
    http_new_calls = []
    ready_evt = threading.Event()
    server_info = {}

    def _run():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        async def http_handler(connection, request):
            from websockets.datastructures import Headers
            from websockets.http11 import Response

            path = request.path
            port = server_info["port"]
            if path.startswith("/devtools/page/") or path.startswith("/devtools/browser/"):
                return None
            if path == "/json/version":
                body = json.dumps(
                    {
                        "Browser": "Chrome/158.0.8127.88",
                        "User-Agent": user_agent,
                        "webSocketDebuggerUrl": f"ws://127.0.0.1:{port}/devtools/browser/root",
                    }
                ).encode()
                return Response(200, "OK", Headers([("Content-Type", "application/json")]), body)
            if path == "/json/list":
                enriched = [
                    {**t, "webSocketDebuggerUrl": f"ws://127.0.0.1:{port}/devtools/page/{t['id']}"}
                    for t in tabs_store
                ]
                return Response(
                    200, "OK", Headers([("Content-Type", "application/json")]), json.dumps(enriched).encode()
                )
            if path.startswith("/json/new"):
                http_new_calls.append(path)
                tid = f"HTTP_NEW_{len(tabs_store) + 1}"
                created = {
                    "id": tid,
                    "type": "page",
                    "title": "",
                    "url": "about:blank",
                    "webSocketDebuggerUrl": f"ws://127.0.0.1:{port}/devtools/page/{tid}",
                }
                tabs_store.append(created)
                return Response(
                    200, "OK", Headers([("Content-Type", "application/json")]), json.dumps(created).encode()
                )
            return Response(404, "Not Found", Headers(), b"{}")

        async def ws_handler(ws):
            async for raw in ws:
                msg = json.loads(raw)
                method = msg.get("method")
                params = msg.get("params") or {}
                cdp_commands.append(msg)

                if method == "Target.createTarget":
                    tid = f"CREATE_TAB_{len(tabs_store) + 1}"
                    tabs_store.append(
                        {
                            "id": tid,
                            "type": "page",
                            "title": "",
                            "url": params.get("url", "about:blank"),
                        }
                    )
                    await ws.send(json.dumps({"id": msg["id"], "result": {"targetId": tid}}))
                    continue

                if method == "Browser.getWindowForTarget":
                    await ws.send(
                        json.dumps(
                            {
                                "id": msg["id"],
                                "result": {
                                    "windowId": 1001,
                                    "bounds": {"left": 0, "top": 0, "width": 1280, "height": 800, "windowState": "normal"},
                                },
                            }
                        )
                    )
                    continue

                if method == "Page.captureScreenshot":
                    await ws.send(
                        json.dumps(
                            {
                                "id": msg["id"],
                                "result": {"data": "/9j/FALLBACK_SCREENSHOT_JPEG_B64"},
                            }
                        )
                    )
                    continue

                if "id" in msg and method != "Page.screencastFrameAck":
                    await ws.send(json.dumps({"id": msg["id"], "result": {}}))

                if method == "Page.startScreencast" and emit_screencast_frame:
                    await ws.send(
                        json.dumps(
                            {
                                "method": "Page.screencastFrame",
                                "params": {
                                    "sessionId": 1,
                                    "data": "/9j/LIVE_SCREENCAST_JPEG_B64",
                                    "metadata": {"deviceWidth": 1280, "deviceHeight": 800},
                                },
                            }
                        )
                    )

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

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    assert ready_evt.wait(timeout=5.0)
    return server_info, thread, cdp_commands, http_new_calls


def test_headless_daemon_opens_both_operator_and_leased_tabs_with_new_window_isolation(admin_token, monkeypatch):
    """On --headless=new, every new tab must use Target.createTarget(newWindow=True) so concurrent tabs stay visible (#382)."""
    srv, thread, cdp_commands, http_new_calls = _start_mock_cdp_server(
        user_agent="Mozilla/5.0 (X11; Linux x86_64) HeadlessChrome/158.0.0.0 Safari/537.36"
    )
    try:
        monkeypatch.setenv("AIM_BROWSER_CDP_PORT", str(srv["port"]))
        client = TestClient(main.app)
        headers = {"X-API-Token": admin_token["token"]}

        # 1. Operator clicks + TAB (unleased, background=False)
        r_op = client.post(
            "/api/browser/tabs",
            headers=headers,
            json={"url": "about:blank", "lease": "", "background": False},
        )
        assert r_op.status_code == 200
        # 2. Subagent opens leased tab (background=True)
        r_ag = client.post(
            "/api/browser/tabs",
            headers=headers,
            json={"url": "https://example.org", "lease": "subagent-1", "actor": "aim-connect"},
        )
        assert r_ag.status_code == 200

        assert http_new_calls == []
        creates = [c["params"] for c in cdp_commands if c.get("method") == "Target.createTarget"]
        assert len(creates) == 2
        assert creates[0]["newWindow"] is True
        assert creates[0]["background"] is False
        assert creates[1]["newWindow"] is True
        assert creates[1]["background"] is True
    finally:
        srv["stop"]()
        thread.join(timeout=2.0)


def test_headed_desktop_daemon_keeps_single_window_tabs(admin_token, monkeypatch):
    """When headed WSLg POPOUT LIVE is active (non-headless UA), do not spawn separate OS windows via newWindow=True (#382)."""
    srv, thread, cdp_commands, http_new_calls = _start_mock_cdp_server(
        user_agent="Mozilla/5.0 (X11; Linux x86_64) Chrome/158.0.0.0 Safari/537.36"
    )
    try:
        monkeypatch.setenv("AIM_BROWSER_CDP_PORT", str(srv["port"]))
        client = TestClient(main.app)
        headers = {"X-API-Token": admin_token["token"]}

        r_op = client.post(
            "/api/browser/tabs",
            headers=headers,
            json={"url": "about:blank", "lease": "", "background": False},
        )
        assert r_op.status_code == 200
        assert len(http_new_calls) == 1

        r_ag = client.post(
            "/api/browser/tabs",
            headers=headers,
            json={"url": "https://example.org", "lease": "subagent-1"},
        )
        assert r_ag.status_code == 200
        creates = [c["params"] for c in cdp_commands if c.get("method") == "Target.createTarget"]
        assert len(creates) == 1
        assert creates[0]["background"] is True
        assert not creates[0].get("newWindow")
    finally:
        srv["stop"]()
        thread.join(timeout=2.0)


def test_ws_browser_emits_initial_screenshot_fallback_when_screencast_is_idle(admin_token, monkeypatch):
    """If Page.startScreencast emits 0 frames on a static/cached tab, _CdpPageBridge pushes an immediate fallback JPEG frame (#382)."""
    srv, thread, _, _ = _start_mock_cdp_server(
        user_agent="Mozilla/5.0 HeadlessChrome/158.0.0.0 Safari/537.36",
        emit_screencast_frame=False,
    )
    try:
        monkeypatch.setenv("AIM_BROWSER_CDP_PORT", str(srv["port"]))
        client = TestClient(main.app)
        with client.websocket_connect("/ws/browser") as ws:
            ws.send_text(
                json.dumps(
                    {
                        "type": "auth",
                        "token": admin_token["token"],
                        "target_id": "AGENT_TAB_1",
                        "width": 1100,
                        "height": 760,
                    }
                )
            )
            received = []
            for _ in range(2):
                received.append(json.loads(ws.receive_text()))
            by_type = {m["type"]: m for m in received}
            assert "ready" in by_type
            assert "frame" in by_type
            assert by_type["frame"]["data"] == "/9j/FALLBACK_SCREENSHOT_JPEG_B64"
            assert by_type["frame"]["metadata"]["deviceWidth"] == 1100
            assert by_type["frame"]["metadata"]["deviceHeight"] == 760
    finally:
        srv["stop"]()
        thread.join(timeout=2.0)


def test_browser_pane_and_app_prevent_jpeg_slash_trap_and_sync_operator_tabs():
    """Verify BrowserPane.jsx & App.jsx guards for /9j/ JPEG decoding, _disposed close, and Operator tab control (#382)."""
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    pane_path = os.path.join(repo_root, "frontend", "src", "components", "BrowserPane.jsx")
    app_path = os.path.join(repo_root, "frontend", "src", "App.jsx")
    with open(pane_path, "r", encoding="utf-8") as fh:
        pane_src = fh.read()
    with open(app_path, "r", encoding="utf-8") as fh:
        app_src = fh.read()

    assert "resolveScreencastFrameSrc" in pane_src
    assert "msg.data.startsWith('/')" not in pane_src
    assert "prev._disposed = true" in pane_src
    assert "setPreferredBrowserTargetId" in app_src
