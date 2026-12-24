"""TDD suite for #400: cross-harness interrupt key resolution & POST /api/sessions/{name}/interrupt."""

import subprocess
import time
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import harness_registry as hr
import main


@pytest.fixture
def client():
    return TestClient(main.app)


@pytest.fixture
def admin_token():
    tok = "test-admin-token-400"
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 1800,
        "user": "admin",
        "role": "admin",
        "prefix": "",
    }
    yield tok
    main.VALID_API_TOKENS.pop(tok, None)


def test_harness_registry_resolves_per_harness_interrupt_key():
    """#400: AGY/OC/Claude/Codex/Gemini interrupt with Escape; Grok THINKING/Aider/shell interrupt with C-c."""
    assert hr.resolve_interrupt_tmux_key("AGY", status="THINKING") == "Escape"
    assert hr.resolve_interrupt_tmux_key("OC", status="THINKING") == "Escape"
    assert hr.resolve_interrupt_tmux_key("CLAUDE", status="THINKING") == "Escape"
    assert hr.resolve_interrupt_tmux_key("CDX", status="THINKING") == "Escape"
    assert hr.resolve_interrupt_tmux_key("GEMINI", status="THINKING") == "Escape"
    assert hr.resolve_interrupt_tmux_key("GROK", status="THINKING") == "C-c"
    assert hr.resolve_interrupt_tmux_key("GROK", status="WAITING") == "Escape"
    assert hr.resolve_interrupt_tmux_key("AIDER", status="THINKING") == "C-c"
    assert hr.resolve_interrupt_tmux_key("shell", status="THINKING") == "C-c"


def test_interrupt_endpoint_validates_auth_and_sends_harness_key(client, admin_token):
    """#400: POST /api/sessions/{name}/interrupt enforces auth & name regex and dispatches Escape or C-c via tmux."""
    assert client.post("/api/sessions/aim-connect/interrupt", json={}).status_code in (401, 403)
    assert (
        client.post(
            "/api/sessions/bad;name/interrupt",
            headers={"x-api-token": admin_token},
            json={},
        ).status_code
        == 400
    )

    with patch(
        "routes_sessions.subprocess.run",
        return_value=subprocess.CompletedProcess(["tmux"], 0, stdout="", stderr=""),
    ) as mock_run:
        r_agy = client.post(
            "/api/sessions/aim-connect/interrupt",
            headers={"x-api-token": admin_token},
            json={"vessel": "AGY", "status": "THINKING"},
        )
        assert r_agy.status_code == 200
        assert r_agy.json() == {"status": "interrupted", "session": "aim-connect", "key": "Escape"}
        mock_run.assert_called_with(
            ["tmux", "send-keys", "-t", "aim-connect", "Escape"],
            capture_output=True,
            text=True,
            check=True,
        )

        r_grok = client.post(
            "/api/sessions/aim-auditor/interrupt",
            headers={"x-api-token": admin_token},
            json={"vessel": "GROK", "status": "THINKING"},
        )
        assert r_grok.status_code == 200
        assert r_grok.json() == {"status": "interrupted", "session": "aim-auditor", "key": "C-c"}
        mock_run.assert_called_with(
            ["tmux", "send-keys", "-t", "aim-auditor", "C-c"],
            capture_output=True,
            text=True,
            check=True,
        )
