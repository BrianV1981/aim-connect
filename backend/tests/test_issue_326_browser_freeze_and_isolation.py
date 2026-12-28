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

    tok = "b" * 64
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 3600,
        "user": "operator",
        "role": "admin",
        "prefix": "",
    }
    yield {"token": tok, "state_dir": state_dir, "profile_dir": profile_dir}
    main.VALID_API_TOKENS.pop(tok, None)


def test_screencast_bridge_unminimizes_minimized_window_and_leased_tab_opens_in_background(
    admin_token, monkeypatch
):
    """Verify #326: minimized CDP window is restored to normal on attach, and leased tabs use Target.createTarget(background=True)."""
    cdp_commands = []
    window_state = {"state": "minimized"}
    tabs_store = [
        {
            "id": "OP_TAB_1",
            "type": "page",
            "title": "Google",
            "url": "https://www.google.com/",
        }
    ]
    ready_evt = threading.Event()
    server_info = {}

    def _run_mock_cdp():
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
                        "Browser": "Chrome/158.0.8127.36",
                        "User-Agent": "Mozilla/5.0 HeadlessChrome/158.0.0.0 Safari/537.36",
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
                raise AssertionError("Leased tab should use Target.createTarget(background=True) when browser WS is available")
            return Response(404, "Not Found", Headers(), b"{}")

        async def ws_handler(ws):
            async for raw in ws:
                msg = json.loads(raw)
                method = msg.get("method")
                params = msg.get("params") or {}
                cdp_commands.append(msg)

                if method == "Target.createTarget":
                    tid = f"BG_TAB_{len(tabs_store) + 1}"
                    tabs_store.append(
                        {
                            "id": tid,
                            "type": "page",
                            "title": "Flow",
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
                                    "windowId": 549415499,
                                    "bounds": {
                                        "left": 0,
                                        "top": 0,
                                        "width": 1280,
                                        "height": 800,
                                        "windowState": window_state["state"],
                                    },
                                },
                            }
                        )
                    )
                    continue

                if method == "Browser.setWindowBounds":
                    new_st = (params.get("bounds") or {}).get("windowState")
                    if new_st:
                        window_state["state"] = new_st
                    await ws.send(json.dumps({"id": msg["id"], "result": {}}))
                    continue

                if "id" in msg and method != "Page.screencastFrameAck":
                    await ws.send(json.dumps({"id": msg["id"], "result": {}}))

                if method == "Page.startScreencast" and window_state["state"] != "minimized":
                    await ws.send(
                        json.dumps(
                            {
                                "method": "Page.screencastFrame",
                                "params": {
                                    "sessionId": 1,
                                    "data": "LIVE_FRAME_AFTER_UNMINIMIZE",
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

    t = threading.Thread(target=_run_mock_cdp, daemon=True)
    t.start()
    assert ready_evt.wait(timeout=5.0)

    try:
        monkeypatch.setenv("AIM_BROWSER_CDP_PORT", str(server_info["port"]))
        client = TestClient(main.app)
        headers = {"X-API-Token": admin_token["token"]}

        # 1. Open leased agent tab -> must use Target.createTarget with background=True
        r_lease = client.post(
            "/api/browser/tabs",
            headers=headers,
            json={"url": "https://labs.google/fx/tools/flow", "lease": "flow-batch", "actor": "aim-joshua"},
        )
        assert r_lease.status_code == 200
        create_calls = [c for c in cdp_commands if c.get("method") == "Target.createTarget"]
        assert len(create_calls) == 1
        assert create_calls[0]["params"]["background"] is True

        # 2. Attach /ws/browser while windowState is 'minimized' -> must unminimize to 'normal' and receive screencast frame!
        with client.websocket_connect("/ws/browser") as ws:
            ws.send_text(
                json.dumps(
                    {
                        "type": "auth",
                        "token": admin_token["token"],
                        "target_id": "OP_TAB_1",
                        "width": 1280,
                        "height": 800,
                    }
                )
            )
            msgs = [json.loads(ws.receive_text()), json.loads(ws.receive_text())]
            by_type = {m["type"]: m for m in msgs}
            assert "ready" in by_type
            assert "frame" in by_type
            assert by_type["frame"]["data"] == "LIVE_FRAME_AFTER_UNMINIMIZE"
            assert window_state["state"] == "normal"
    finally:
        if "stop" in server_info:
            server_info["stop"]()
        t.join(timeout=2.0)


def test_start_browser_daemon_includes_renderer_unthrottling_flags(admin_token, monkeypatch, tmp_path):
    """start_browser_daemon() must pass renderer/occlusion unthrottling flags so background agent/operator tabs never freeze."""
    fake_bin = tmp_path / "fake-chrome"
    fake_bin.write_text("#!/bin/sh\nexit 0\n")
    fake_bin.chmod(0o755)
    monkeypatch.setenv("BROWSER_BIN", str(fake_bin))

    captured = {}

    class DummyProc:
        pid = 43210

    def fake_popen(args, **kwargs):
        captured["args"] = list(args)
        return DummyProc()

    call_count = {"n": 0}

    async def fake_status(target_id: str = "", _reconcile: bool = True):
        call_count["n"] += 1
        if call_count["n"] == 1:
            return {"running": False, "cdp_port": 9222, "browser": "", "tabs": [], "favorites": [], "hud": None, "waiting_leases": []}
        return {"running": True, "cdp_port": 9222, "browser": "Chrome/158.0", "tabs": [], "favorites": [], "hud": None, "waiting_leases": []}

    monkeypatch.setattr(routes_browser.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(routes_browser, "_collect_browser_status", fake_status)

    client = TestClient(main.app)
    res = client.post(
        "/api/browser/start",
        headers={"X-API-Token": admin_token["token"]},
        json={"mode": "auto", "url": "https://example.com"},
    )
    assert res.status_code == 200
    args = captured["args"]
    assert "--disable-background-timer-throttling" in args
    assert "--disable-backgrounding-occluded-windows" in args
    assert "--disable-renderer-backgrounding" in args
    assert any(a.startswith("--disable-features=") and "CalculateNativeWinOcclusion" in a for a in args)


def test_browser_pane_protects_focused_url_input_during_agent_polling():
    """BrowserPane.jsx must not clobber addressInput while the Operator has .cp-url-input focused (#326)."""
    pane_path = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "src", "components", "BrowserPane.jsx")
    )
    with open(pane_path, "r", encoding="utf-8") as fh:
        src = fh.read()
    assert "urlInputFocusedRef" in src
    assert "onFocus=" in src and "onBlur=" in src
