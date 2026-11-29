import asyncio
import json
import os
import re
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
    shots_dir = tmp_path / "shots"
    shots_dir.mkdir()
    monkeypatch.setenv("AIM_BROWSER_STATE_DIR", str(state_dir))
    monkeypatch.setenv("AIM_SHOTS_DIR", str(shots_dir))

    tok = "h" * 64
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 3600,
        "user": "operator",
        "role": "admin",
        "prefix": "",
    }
    yield {"token": tok, "state_dir": state_dir, "shots_dir": shots_dir}
    main.VALID_API_TOKENS.pop(tok, None)


def test_benign_orb_and_aborted_beacons_ignored_while_real_failures_captured(admin_ctx, monkeypatch):
    """#333: Chrome ORB / aborted beacons (e.g. csp.withgoogle.com) must not pollute the issue badge."""
    assert routes_browser._is_benign_network_failure(
        "net::ERR_BLOCKED_BY_ORB",
        "https://csp.withgoogle.com/csp/gws/other-hp",
    ) is True
    assert routes_browser._is_benign_network_failure(
        "net::ERR_ABORTED",
        "https://www.google.com/gen_204",
    ) is True
    assert routes_browser._is_benign_network_failure(
        "net::ERR_BLOCKED_BY_CLIENT",
        "https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js",
    ) is True
    assert routes_browser._is_benign_network_failure(
        "net::ERR_CONNECTION_REFUSED",
        "http://localhost:5173/api/orders",
    ) is False
    assert routes_browser._is_benign_network_failure(
        "net::ERR_NAME_NOT_RESOLVED",
        "https://broken-api.example.test/v1/health",
    ) is False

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
            if path.startswith("/devtools/"):
                return None
            if path == "/json/version":
                body = json.dumps(
                    {
                        "Browser": "Chrome/158.0.0.0",
                        "webSocketDebuggerUrl": f"ws://127.0.0.1:{port}/devtools/browser/root",
                    }
                ).encode()
                return Response(200, "OK", Headers([("Content-Type", "application/json")]), body)
            if path == "/json/list":
                tabs = [
                    {
                        "id": "TAB_GOOGLE",
                        "type": "page",
                        "title": "Google",
                        "url": "https://www.google.com/",
                        "webSocketDebuggerUrl": f"ws://127.0.0.1:{port}/devtools/page/TAB_GOOGLE",
                    }
                ]
                return Response(200, "OK", Headers([("Content-Type", "application/json")]), json.dumps(tabs).encode())
            return Response(404, "Not Found", Headers(), b"{}")

        async def ws_handler(ws):
            async for raw in ws:
                msg = json.loads(raw)
                method = msg.get("method")
                if "id" in msg and method != "Page.screencastFrameAck":
                    await ws.send(json.dumps({"id": msg["id"], "result": {}}))

                if method == "Page.startScreencast":
                    # 1. Benign Google CSP ORB beacon -> MUST BE IGNORED
                    await ws.send(
                        json.dumps(
                            {
                                "method": "Network.requestWillBeSent",
                                "params": {
                                    "requestId": "req-orb",
                                    "request": {
                                        "method": "POST",
                                        "url": "https://csp.withgoogle.com/csp/gws/other-hp",
                                    },
                                },
                            }
                        )
                    )
                    await ws.send(
                        json.dumps(
                            {
                                "method": "Network.loadingFailed",
                                "params": {
                                    "requestId": "req-orb",
                                    "errorText": "net::ERR_BLOCKED_BY_ORB",
                                    "canceled": False,
                                },
                            }
                        )
                    )
                    # 2. Genuine broken request -> MUST BE RECORDED
                    await ws.send(
                        json.dumps(
                            {
                                "method": "Network.requestWillBeSent",
                                "params": {
                                    "requestId": "req-real",
                                    "request": {
                                        "method": "GET",
                                        "url": "http://localhost:5173/api/orders",
                                    },
                                },
                            }
                        )
                    )
                    await ws.send(
                        json.dumps(
                            {
                                "method": "Network.loadingFailed",
                                "params": {
                                    "requestId": "req-real",
                                    "errorText": "net::ERR_CONNECTION_REFUSED",
                                    "canceled": False,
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
        with client.websocket_connect("/ws/browser") as ws:
            ws.send_text(json.dumps({"type": "auth", "token": admin_ctx["token"], "target_id": "TAB_GOOGLE"}))
            got_telemetry = None
            for _ in range(6):
                m = json.loads(ws.receive_text())
                if m.get("type") == "tab_telemetry" and m.get("failed_requests"):
                    got_telemetry = m
                    break

            assert got_telemetry is not None
            urls = [r["url"] for r in got_telemetry["failed_requests"]]
            assert "https://csp.withgoogle.com/csp/gws/other-hp" not in urls
            assert urls == ["http://localhost:5173/api/orders"]
    finally:
        if "stop" in server_info:
            server_info["stop"]()
        t.join(timeout=2.0)


def test_rest_telemetry_clear_endpoint_wipes_disk_even_when_ws_closed(admin_ctx):
    """#333: POST /api/browser/telemetry/clear wipes persisted telemetry even when /ws/browser is detached."""
    tel_dir = admin_ctx["state_dir"] / "telemetry"
    tel_dir.mkdir(parents=True, exist_ok=True)
    stale_a = tel_dir / "TAB_CLOSED_A.json"
    stale_b = tel_dir / "TAB_CLOSED_B.json"
    stale_a.write_text(json.dumps({"consoleErrors": [{"text": "boom"}], "failedRequests": []}), encoding="utf-8")
    stale_b.write_text(json.dumps({"consoleErrors": [], "failedRequests": [{"url": "https://x.test"}]}), encoding="utf-8")

    client = TestClient(main.app)
    headers = {"X-API-Token": admin_ctx["token"]}

    # Specific target clear
    r1 = client.post("/api/browser/telemetry/clear", headers=headers, json={"target_id": "TAB_CLOSED_A"})
    assert r1.status_code == 200
    assert r1.json()["cleared"] is True
    assert not stale_a.exists()
    assert stale_b.exists()

    # Empty target_id (all tabs closed / detached state) clears remaining stale telemetry files
    r2 = client.post("/api/browser/telemetry/clear", headers=headers, json={"target_id": ""})
    assert r2.status_code == 200
    assert r2.json()["cleared"] is True
    assert not stale_b.exists()


def test_browser_pane_optimistically_clears_telemetry_on_clear_and_detach():
    """#333: BrowserPane must reset consoleErrors/failedRequests locally on CLEAR and detachActiveViewportStream."""
    pane_path = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "src", "components", "BrowserPane.jsx")
    )
    with open(pane_path, "r", encoding="utf-8") as fh:
        src = fh.read()

    assert "handleClearTabTelemetry" in src
    assert "/api/browser/telemetry/clear" in src

    # Ensure detachActiveViewportStream clears consoleErrors & failedRequests so closed tabs never strand the badge
    detach_match = re.search(r"const detachActiveViewportStream\s*=\s*\(\)\s*=>\s*\{([\s\S]*?)\n  \};", src)
    assert detach_match is not None
    detach_body = detach_match.group(1)
    assert "setConsoleErrors([])" in detach_body
    assert "setFailedRequests([])" in detach_body
    assert "setShowErrorsPopover(false)" in detach_body
