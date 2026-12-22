"""TDD suite for #398: downloadPath ELOOP/writability fallback & CDP downloadProgress events."""

import asyncio
import json
import os
from unittest.mock import AsyncMock

import main
import routes_browser


def test_get_downloads_dir_falls_back_on_broken_eloop_symlink(tmp_path, monkeypatch):
    """#398: Broken self-referencing Downloads symlink (ELOOP) must fall back to a writable cache dir."""
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    bad_downloads = fake_home / "Downloads"
    os.symlink(str(bad_downloads / "Downloads"), str(bad_downloads))

    monkeypatch.setattr(routes_browser, "HOME_DIR", str(fake_home))
    monkeypatch.delenv("AIM_BROWSER_DOWNLOAD_DIR", raising=False)

    dl_dir, warning = routes_browser._resolve_downloads_dir_with_status()
    assert os.path.isdir(dl_dir)
    assert os.access(dl_dir, os.W_OK | os.X_OK)
    assert "browser-downloads" in dl_dir
    assert warning and "fallback" in warning.lower()


def test_cdp_bridge_enables_download_events_and_forwards_progress(tmp_path, monkeypatch):
    """#398: CDPTargetBridge enables eventsEnabled=True and forwards downloadWillBegin/downloadProgress."""
    monkeypatch.setenv("AIM_BROWSER_DOWNLOAD_DIR", str(tmp_path / "dl"))

    sent_ws = []

    class DummyClientWS:
        async def send_text(self, payload: str):
            sent_ws.append(json.loads(payload))

    bridge = routes_browser._CdpPageBridge("ws://127.0.0.1:9222/devtools/page/T1", "T1", DummyClientWS())
    cmds = []

    async def fake_send_cmd(method, params=None, timeout=5.0):
        cmds.append((method, params or {}))
        return {}

    bridge.send_cmd = fake_send_cmd
    bridge._apply_metrics_and_screencast = AsyncMock()
    bridge._reader_task = None

    async def _run():
        await bridge._configure_downloads()
        await bridge._handle_cdp_download_event(
            "Page.downloadWillBegin",
            {"guid": "g1", "suggestedFilename": "Sal and Marge.zip", "url": "blob:https://flow.google.com/1"},
        )
        await bridge._handle_cdp_download_event(
            "Page.downloadProgress",
            {"guid": "g1", "state": "completed", "receivedBytes": 22215961, "totalBytes": 22215961},
        )
        await bridge._handle_cdp_download_event(
            "Page.downloadProgress",
            {
                "guid": "g2",
                "state": "canceled",
                "receivedBytes": 0,
                "totalBytes": 1000,
                "interruptReason": "FILE_FAILED",
            },
        )

    asyncio.run(_run())

    page_dl_cmds = [p for m, p in cmds if m == "Page.setDownloadBehavior"]
    assert page_dl_cmds
    assert page_dl_cmds[0]["behavior"] == "allow"
    assert page_dl_cmds[0]["eventsEnabled"] is True

    dl_msgs = [m for m in sent_ws if m.get("type") == "download_event"]
    assert len(dl_msgs) == 3
    assert dl_msgs[0]["state"] == "inProgress"
    assert dl_msgs[0]["filename"] == "Sal and Marge.zip"
    assert dl_msgs[1]["state"] == "completed"
    assert dl_msgs[1]["filename"] == "Sal and Marge.zip"
    assert dl_msgs[1]["received_bytes"] == 22215961
    assert dl_msgs[2]["state"] == "canceled"
    assert dl_msgs[2]["interrupt_reason"] == "FILE_FAILED"
