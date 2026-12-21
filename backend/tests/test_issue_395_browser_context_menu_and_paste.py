import asyncio
import json
import socket
import threading
import time
from unittest.mock import patch

import pytest
import websockets
from fastapi.testclient import TestClient

import main
import routes_browser


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def admin_ctx(tmp_path, monkeypatch):
    auth_dir = tmp_path / "auth"
    auth_dir.mkdir(mode=0o700)
    monkeypatch.setattr(main, "AUTH_STATE_DIR", str(auth_dir))
    routes_browser._RECENTLY_CLOSED_TARGETS.clear()

    tok = "c" * 64
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 3600,
        "user": "operator",
        "role": "admin",
        "prefix": "",
    }
    yield tok
    main.VALID_API_TOKENS.pop(tok, None)


def _start_mock_cdp_ws_server():
    port = _free_port()
    cdp_commands = []
    ready_evt = threading.Event()
    holder = {}

    async def handler(ws):
        async for raw in ws:
            req = json.loads(raw)
            method = req.get("method", "")
            cdp_commands.append(req)
            if method == "Runtime.evaluate":
                expr = (req.get("params") or {}).get("expression", "")
                if "linkHref" in expr:
                    result = {
                        "isEditable": True,
                        "hasSelection": True,
                        "linkHref": "https://example.com/docs",
                        "imageSrc": "",
                    }
                else:
                    result = {"focused": True}
                await ws.send(json.dumps({"id": req["id"], "result": {"result": {"value": result}}}))
            else:
                await ws.send(json.dumps({"id": req["id"], "result": {}}))

    def runner():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        async def main_srv():
            async with websockets.serve(handler, "127.0.0.1", port):
                stop_fut = loop.create_future()
                holder["stop"] = lambda: loop.call_soon_threadsafe(lambda: not stop_fut.done() and stop_fut.set_result(True))
                ready_evt.set()
                await stop_fut

        loop.run_until_complete(main_srv())
        loop.close()

    t = threading.Thread(target=runner, daemon=True)
    t.start()
    assert ready_evt.wait(timeout=3.0)
    return port, cdp_commands, holder, t


def test_browser_ws_context_probe_and_paste_focus_before_insert_text(admin_ctx):
    """#395: /ws/browser handles context_probe and focuses editable coords before insert_text."""
    port, cdp_commands, holder, t = _start_mock_cdp_ws_server()
    try:
        async def fake_resolve_target(target_id=""):
            return (
                "TAB_CTX",
                f"ws://127.0.0.1:{port}/devtools/page/TAB_CTX",
                {"title": "Test Page", "url": "https://example.com"},
            )

        client = TestClient(main.app)
        with patch("routes_browser._resolve_target_ws", side_effect=fake_resolve_target):
            with client.websocket_connect("/ws/browser") as ws:
                ws.send_text(json.dumps({"type": "auth", "token": admin_ctx, "target_id": "TAB_CTX"}))
                ready_msg = json.loads(ws.receive_text())
                assert ready_msg["type"] == "ready"

                ws.send_text(
                    json.dumps({"type": "context_probe", "x": 140, "y": 220, "request_id": "probe-1"})
                )
                probe_res = json.loads(ws.receive_text())
                assert probe_res["type"] == "context_probe_result"
                assert probe_res["request_id"] == "probe-1"
                assert probe_res["is_editable"] is True
                assert probe_res["has_selection"] is True
                assert probe_res["link_href"] == "https://example.com/docs"
                assert probe_res["image_src"] == ""

                # Right-click context paste includes (x, y) to focus an unfocused editable element first
                ws.send_text(json.dumps({"type": "insert_text", "text": "hello paste", "x": 140, "y": 220}))
                # Send a follow-up request-response command so prior async steps drain before closing WS
                ws.send_text(json.dumps({"type": "copy_selection"}))
                drain_msg = json.loads(ws.receive_text())
                assert drain_msg["type"] == "clipboard_copied"

        methods = [c.get("method") for c in cdp_commands]
        assert "Runtime.evaluate" in methods
        assert "Input.insertText" in methods
        insert_cmd = next(c for c in cdp_commands if c.get("method") == "Input.insertText")
        assert insert_cmd["params"] == {"text": "hello paste"}
    finally:
        if "stop" in holder:
            holder["stop"]()
        t.join(timeout=2.0)
