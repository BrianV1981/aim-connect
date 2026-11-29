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
    shots_dir = tmp_path / "shots"
    shots_dir.mkdir()
    monkeypatch.setenv("AIM_BROWSER_STATE_DIR", str(state_dir))
    monkeypatch.setenv("AIM_SHOTS_DIR", str(shots_dir))

    tok = "g" * 64
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 3600,
        "user": "operator",
        "role": "admin",
        "prefix": "",
    }
    yield {"token": tok, "state_dir": state_dir, "shots_dir": shots_dir}
    main.VALID_API_TOKENS.pop(tok, None)


def test_pick_element_inspector_and_live_error_telemetry_bridge(admin_ctx, monkeypatch):
    """#331: Verify live console/4xx–5xx telemetry streaming, clear_telemetry, diagnostics save, & inspect_element."""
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
                        "id": "TAB_QA",
                        "type": "page",
                        "title": "App Under Test",
                        "url": "http://localhost:5173/checkout",
                        "webSocketDebuggerUrl": f"ws://127.0.0.1:{port}/devtools/page/TAB_QA",
                    }
                ]
                return Response(200, "OK", Headers([("Content-Type", "application/json")]), json.dumps(tabs).encode())
            return Response(404, "Not Found", Headers(), b"{}")

        async def ws_handler(ws):
            async for raw in ws:
                msg = json.loads(raw)
                method = msg.get("method")
                if method == "Runtime.evaluate":
                    await ws.send(
                        json.dumps(
                            {
                                "id": msg["id"],
                                "result": {
                                    "result": {
                                        "type": "object",
                                        "value": {
                                            "url": "http://localhost:5173/checkout",
                                            "tag": "button",
                                            "id": "pay-btn",
                                            "selector": "button#pay-btn",
                                            "classes": "cta primary",
                                            "role": "button",
                                            "text": "Submit Order",
                                            "outerHTML": '<button id="pay-btn" class="cta primary">Submit Order</button>',
                                            "rect": {"x": 400, "y": 520, "width": 160, "height": 44},
                                            "styles": {"display": "inline-flex", "zIndex": "auto", "color": "rgb(255, 255, 255)"},
                                        },
                                    }
                                },
                            }
                        )
                    )
                    continue

                if "id" in msg and method != "Page.screencastFrameAck":
                    await ws.send(json.dumps({"id": msg["id"], "result": {}}))

                if method == "Page.startScreencast":
                    await ws.send(
                        json.dumps(
                            {
                                "method": "Runtime.exceptionThrown",
                                "params": {
                                    "exceptionDetails": {
                                        "text": "TypeError: Cannot read properties of undefined (reading 'total')",
                                        "url": "http://localhost:5173/src/Checkout.jsx",
                                    }
                                },
                            }
                        )
                    )
                    await ws.send(
                        json.dumps(
                            {
                                "method": "Network.responseReceived",
                                "params": {
                                    "requestId": "req-500",
                                    "response": {"url": "http://localhost:5173/api/pay", "status": 500, "statusText": "Internal Server Error"},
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
        headers = {"X-API-Token": admin_ctx["token"]}

        with client.websocket_connect("/ws/browser") as ws:
            ws.send_text(json.dumps({"type": "auth", "token": admin_ctx["token"], "target_id": "TAB_QA"}))
            telemetry_msgs = []
            for _ in range(6):
                m = json.loads(ws.receive_text())
                if m.get("type") == "tab_telemetry":
                    telemetry_msgs.append(m)
                    if m["console_errors"] and m["failed_requests"]:
                        break

            assert telemetry_msgs
            latest = telemetry_msgs[-1]
            assert "TypeError" in latest["console_errors"][0]["text"]
            assert latest["failed_requests"][0]["status"] == 500

            # Pick Element at (420, 535) -> writes 0600 markdown diagnostic into shots/ and returns path
            ws.send_text(json.dumps({"type": "inspect_element", "x": 420, "y": 535}))
            picked = None
            for _ in range(4):
                m = json.loads(ws.receive_text())
                if m.get("type") == "element_inspected":
                    picked = m
                    break
            assert picked is not None
            assert picked["element"]["selector"] == "button#pay-btn"
            assert os.path.isfile(picked["path"])
            md_text = open(picked["path"], encoding="utf-8").read()
            assert "button#pay-btn" in md_text
            assert "Submit Order" in md_text

            # Clear telemetry resets counts to 0
            ws.send_text(json.dumps({"type": "clear_telemetry"}))
            cleared = json.loads(ws.receive_text())
            assert cleared["type"] == "tab_telemetry"
            assert cleared["console_errors"] == []
            assert cleared["failed_requests"] == []

        # Save error report via POST /api/browser/diagnostics/save
        r_diag = client.post(
            "/api/browser/diagnostics/save",
            headers=headers,
            json={"kind": "errors", "url": "http://localhost:5173/checkout", "content_markdown": "# Browser Errors\n- 500 /api/pay\n"},
        )
        assert r_diag.status_code == 200
        assert os.path.isfile(r_diag.json()["path"])
    finally:
        if "stop" in server_info:
            server_info["stop"]()
        t.join(timeout=2.0)


def test_browser_pane_exposes_pick_element_and_auto_hidden_error_badge():
    pane_path = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "src", "components", "BrowserPane.jsx")
    )
    with open(pane_path, "r", encoding="utf-8") as fh:
        src = fh.read()
    assert "inspect_element" in src
    assert "/api/browser/diagnostics/save" in src
    assert "totalTabIssues > 0" in src
