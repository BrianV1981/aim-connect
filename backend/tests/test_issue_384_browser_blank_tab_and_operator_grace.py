import json
import os
import time

import pytest
from fastapi.testclient import TestClient

import main
from tests.test_issue_382_browser_black_screen_and_multitab import _start_mock_cdp_server


@pytest.fixture
def admin_env(monkeypatch, tmp_path):
    state_dir = tmp_path / "aim-browser-state"
    state_dir.mkdir()
    profile_dir = tmp_path / "aim-browser-profile"
    profile_dir.mkdir()
    monkeypatch.setenv("AIM_BROWSER_STATE_DIR", str(state_dir))
    monkeypatch.setenv("CDP_PROFILE_DIR", str(profile_dir))

    tok = "d" * 64
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 3600,
        "user": "operator",
        "role": "admin",
        "prefix": "",
    }
    yield {"token": tok, "state_dir": state_dir}
    main.VALID_API_TOKENS.pop(tok, None)


def test_operator_new_tab_writes_operator_activity_timestamp_while_leased_tab_does_not(admin_env, monkeypatch):
    """Unleased POST /api/browser/tabs must persist operator_activity.json so aim-browser#18 protects fresh Operator +TAB windows (#384)."""
    srv, thread, _, _ = _start_mock_cdp_server(
        user_agent="Mozilla/5.0 (X11; Linux x86_64) HeadlessChrome/158.0.0.0 Safari/537.36"
    )
    try:
        monkeypatch.setenv("AIM_BROWSER_CDP_PORT", str(srv["port"]))
        client = TestClient(main.app)
        headers = {"X-API-Token": admin_env["token"]}
        op_file = admin_env["state_dir"] / "operator_activity.json"

        # 1. Agent-leased tab creation must NOT write operator_activity.json
        r_agent = client.post(
            "/api/browser/tabs",
            headers=headers,
            json={"url": "https://example.org", "lease": "baseball-mmo", "actor": "baseball-mmo"},
        )
        assert r_agent.status_code == 200
        assert not op_file.exists()

        # 2. Unleased Operator + TAB creation MUST record operatorActiveAt (ms)
        before_ms = int(time.time() * 1000)
        r_op = client.post(
            "/api/browser/tabs",
            headers=headers,
            json={"url": "about:blank", "lease": "", "background": False},
        )
        after_ms = int(time.time() * 1000)
        assert r_op.status_code == 200
        assert op_file.exists()
        payload = json.loads(op_file.read_text(encoding="utf-8"))
        assert before_ms <= int(payload["operatorActiveAt"]) <= after_ms + 50
    finally:
        srv["stop"]()
        thread.join(timeout=2.0)


def test_browser_pane_renders_explicit_blank_tab_overlay_actions():
    """Verify BrowserPane.jsx renders describeBlankBrowserTabState overlay over about:blank canvases (#384)."""
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    pane_path = os.path.join(repo_root, "frontend", "src", "components", "BrowserPane.jsx")
    with open(pane_path, "r", encoding="utf-8") as fh:
        pane_src = fh.read()

    assert "describeBlankBrowserTabState" in pane_src
    assert "RELEASE & CLOSE TAB" in pane_src
