import asyncio
import base64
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
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    dl_dir = tmp_path / "downloads"
    dl_dir.mkdir()
    shots_dir = tmp_path / "shots"
    shots_dir.mkdir()

    monkeypatch.setenv("AIM_BROWSER_STATE_DIR", str(state_dir))
    monkeypatch.setenv("AIM_BROWSER_UPLOAD_DIR", str(upload_dir))
    monkeypatch.setenv("AIM_BROWSER_DOWNLOAD_DIR", str(dl_dir))
    monkeypatch.setenv("AIM_SHOTS_DIR", str(shots_dir))

    tok = "f" * 64
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 3600,
        "user": "operator",
        "role": "admin",
        "prefix": "",
    }
    yield {
        "token": tok,
        "state_dir": state_dir,
        "upload_dir": upload_dir,
        "dl_dir": dl_dir,
        "shots_dir": shots_dir,
    }
    main.VALID_API_TOKENS.pop(tok, None)


def test_upload_staging_anti_exfiltration_guard_copy_out_and_js_dialogs(admin_ctx, monkeypatch, tmp_path):
    """#330: Verify <input type=file> staging + path sandbox, Ctrl+C copy_selection, and JS dialog handling."""
    cdp_commands = []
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
                        "id": "TAB_IO",
                        "type": "page",
                        "title": "Studio",
                        "url": "https://studio.youtube.com",
                        "webSocketDebuggerUrl": f"ws://127.0.0.1:{port}/devtools/page/TAB_IO",
                    }
                ]
                return Response(200, "OK", Headers([("Content-Type", "application/json")]), json.dumps(tabs).encode())
            return Response(404, "Not Found", Headers(), b"{}")

        async def ws_handler(ws):
            async for raw in ws:
                msg = json.loads(raw)
                method = msg.get("method")
                cdp_commands.append(msg)

                if method == "Runtime.evaluate":
                    await ws.send(
                        json.dumps({"id": msg["id"], "result": {"result": {"type": "string", "value": "OTP-948271"}}})
                    )
                    continue

                if "id" in msg and method != "Page.screencastFrameAck":
                    await ws.send(json.dumps({"id": msg["id"], "result": {}}))

                if method == "Page.startScreencast":
                    # Simulate page opening both a JS confirm dialog and a file chooser!
                    await ws.send(
                        json.dumps(
                            {
                                "method": "Page.javascriptDialogOpening",
                                "params": {"type": "confirm", "message": "Publish video now?", "defaultPrompt": ""},
                            }
                        )
                    )
                    await ws.send(
                        json.dumps(
                            {
                                "method": "Page.fileChooserOpened",
                                "params": {"mode": "selectSingle", "backendNodeId": 42},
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

        # 1. Stage a client file upload into 0600 browser-uploads/
        payload_b64 = base64.b64encode(b"THUMBNAIL_BYTES").decode("ascii")
        r_up = client.post(
            "/api/browser/upload-staging",
            headers=headers,
            json={"filename": "../thumb nail!.png", "data_base64": payload_b64},
        )
        assert r_up.status_code == 200
        staged_path = r_up.json()["path"]
        assert os.path.isfile(staged_path)
        assert os.path.dirname(staged_path) == str(admin_ctx["upload_dir"])

        # 2. Secret file outside allowed dirs MUST be rejected by _validate_allowed_chooser_file
        secret_outside = tmp_path / "secret.env"
        secret_outside.write_text("SECRET=1")
        with pytest.raises(ValueError):
            routes_browser._validate_allowed_chooser_file(str(secret_outside))

        # 3. Connect /ws/browser and verify js_dialog, file_chooser, handle_dialog, set_file_chooser, & copy_selection
        with client.websocket_connect("/ws/browser") as ws:
            ws.send_text(json.dumps({"type": "auth", "token": admin_ctx["token"], "target_id": "TAB_IO"}))
            received = {}
            for _ in range(5):
                m = json.loads(ws.receive_text())
                received[m["type"]] = m
                if {"ready", "js_dialog", "file_chooser"}.issubset(received.keys()):
                    break

            assert received["js_dialog"]["dialog"]["dialogType"] == "confirm"
            assert received["js_dialog"]["dialog"]["message"] == "Publish video now?"
            assert received["file_chooser"]["backend_node_id"] == 42

            # Accept JS confirm dialog
            ws.send_text(json.dumps({"type": "handle_dialog", "accept": True}))
            closed_ev = json.loads(ws.receive_text())
            assert closed_ev["type"] == "js_dialog_closed"

            # Supply staged file to file chooser
            ws.send_text(
                json.dumps({"type": "set_file_chooser", "backend_node_id": 42, "files": [staged_path]})
            )
            fc_res = json.loads(ws.receive_text())
            assert fc_res["type"] == "file_chooser_resolved"
            assert fc_res["count"] == 1

            # Request Ctrl+C copy-out from page selection
            ws.send_text(json.dumps({"type": "copy_selection"}))
            clip_res = json.loads(ws.receive_text())
            assert clip_res["type"] == "clipboard_copied"
            assert clip_res["text"] == "OTP-948271"

        methods = [c["method"] for c in cdp_commands]
        assert "Page.setInterceptFileChooserDialog" in methods
        assert "Page.handleJavaScriptDialog" in methods
        assert "DOM.setFileInputFiles" in methods
    finally:
        if "stop" in server_info:
            server_info["stop"]()
        t.join(timeout=2.0)
