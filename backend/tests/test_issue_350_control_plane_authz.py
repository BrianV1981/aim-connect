import base64
import hashlib
import hmac
import json
import os
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import main
import routes_agents
import routes_sessions
import ws_handler


TEST_SECRET = "aim-connect-350-test-secret-not-prod"


def _mint_jwt(email: str, secret: str = TEST_SECRET) -> str:
    payload = {"p": "ai-analyst", "e": email, "exp": int(time.time()) + 3600}
    body = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii").rstrip("=")
    sig = base64.urlsafe_b64encode(hmac.new(secret.encode("utf-8"), body.encode("utf-8"), hashlib.sha256).digest()).decode("ascii").rstrip("=")
    return f"{body}.{sig}"


def test_ws_enforces_multi_user_role_and_prefix_scope(monkeypatch):
    """#350: role='user' API tokens on /ws cannot attach to unscoped host sessions or sessions outside their prefix."""
    user_tok = "tok_scoped_user_350"
    no_prefix_tok = "tok_unscoped_user_350"
    main.VALID_API_TOKENS[user_tok] = {
        "expires": time.time() + 3600,
        "user": "alice",
        "role": "user",
        "prefix": "alice-",
    }
    main.VALID_API_TOKENS[no_prefix_tok] = {
        "expires": time.time() + 3600,
        "user": "bob",
        "role": "user",
        "prefix": "",
    }
    client = TestClient(main.app, client=("127.0.0.1", 55000))
    try:
        # 1. Scoped user attempting to attach to host admin session -> closed 1008
        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect("/ws") as ws:
                ws.send_text(json.dumps({"type": "auth", "token": user_tok, "session": "aim-connect-main"}))
                msg = ws.receive_text()
                # Must never receive auth_success for forbidden session
                assert "auth_success" not in msg
        assert exc.value.code == 1008

        # 2. User account with empty prefix -> closed 1008 (fail-closed, never falls back to host sessions)
        with pytest.raises(WebSocketDisconnect) as exc2:
            with client.websocket_connect("/ws") as ws:
                ws.send_text(json.dumps({"type": "auth", "token": no_prefix_tok}))
                msg2 = ws.receive_text()
                assert "auth_success" not in msg2
        assert exc2.value.code == 1008
    finally:
        main.VALID_API_TOKENS.pop(user_tok, None)
        main.VALID_API_TOKENS.pop(no_prefix_tok, None)


def test_history_endpoint_escapes_html_and_sets_sandbox_csp(monkeypatch, tmp_path):
    """#350: GET /history/{agent_id} escapes transcript content & agent_id and sets sandbox CSP."""
    monkeypatch.setenv("AIM_ENABLE_HOSTED_MODULES", "true")
    monkeypatch.setenv("AIM_GATEWAY_SIGNING_SECRET", TEST_SECRET)
    monkeypatch.setattr(routes_agents, "AGENT_WORKSPACES_DIR", str(tmp_path))

    ws_id = ws_handler.resolve_workspace_id_for_email("alice@example.org")
    logs_dir = tmp_path / f"agent-{ws_id}" / "brain" / "conv-1" / ".system_generated" / "logs"
    logs_dir.mkdir(parents=True)
    transcript = logs_dir / "transcript.jsonl"
    transcript.write_text(
        json.dumps({"type": "USER_INPUT", "content": '<img src=x onerror="alert(1)">'}) + "\n"
        + json.dumps({"source": "MODEL", "type": "PLANNER_RESPONSE", "content": "<script>alert('xss')</script>"}) + "\n",
        encoding="utf-8",
    )

    tok = _mint_jwt("alice@example.org")
    client = TestClient(main.app, client=("127.0.0.1", 55001))
    import urllib.parse
    xss_raw = '"><img src=x onerror=alert(9)>'
    xss_encoded = urllib.parse.quote(xss_raw, safe="")
    resp = client.get(f"/history/agent-{ws_id}-{xss_encoded}", params={"token": tok})
    assert resp.status_code == 200
    body = resp.text
    assert "<script>alert('xss')</script>" not in body
    assert '<img src=x onerror="alert(1)">' not in body
    assert xss_raw not in body
    assert "&lt;script&gt;" in body
    assert "&lt;img src=x onerror=alert(9)&gt;" in body
    csp = resp.headers.get("content-security-policy", "")
    assert "default-src 'none'" in csp
    assert "sandbox" in csp


def test_download_endpoint_blocks_sibling_prefix_and_symlink_escape(monkeypatch, tmp_path):
    """#350: GET /download/{agent_id} uses realpath + commonpath boundary and rejects symlink escapes."""
    monkeypatch.setenv("AIM_ENABLE_HOSTED_MODULES", "true")
    monkeypatch.setenv("AIM_GATEWAY_SIGNING_SECRET", TEST_SECRET)
    monkeypatch.setattr(routes_agents, "AGENT_WORKSPACES_DIR", str(tmp_path))

    ws_id = ws_handler.resolve_workspace_id_for_email("alice@example.org")
    alice_dir = tmp_path / f"agent-{ws_id}"
    (alice_dir / "exports").mkdir(parents=True)
    legit_file = alice_dir / "exports" / "report.csv"
    legit_file.write_text("id,name\n1,ok\n", encoding="utf-8")

    # Sibling workspace that shares string prefix with agent-{ws_id}
    sibling_dir = tmp_path / f"agent-{ws_id}_other"
    (sibling_dir / "exports").mkdir(parents=True)
    sibling_secret = sibling_dir / "exports" / "secret.csv"
    sibling_secret.write_text("TOP_SECRET", encoding="utf-8")

    # Symlink inside alice_dir/exports pointing outside alice_dir
    outside_secret = tmp_path / "host_secret.csv"
    outside_secret.write_text("HOST_SECRET", encoding="utf-8")
    symlink_file = alice_dir / "exports" / "escaped.csv"
    os.symlink(outside_secret, symlink_file)

    tok = _mint_jwt("alice@example.org")
    client = TestClient(main.app, client=("127.0.0.1", 55002))

    # 1. Legitimate allowlisted export file succeeds
    ok = client.get(f"/download/agent-{ws_id}", params={"filepath": "exports/report.csv", "token": tok})
    assert ok.status_code == 200
    assert "1,ok" in ok.text

    # 2. Sibling-prefix path bypass MUST return 403
    sib = client.get(
        f"/download/agent-{ws_id}",
        params={"filepath": f"../agent-{ws_id}_other/exports/secret.csv", "token": tok},
    )
    assert sib.status_code == 403

    # 3. Symlink pointing outside workspace MUST return 403
    sym = client.get(f"/download/agent-{ws_id}", params={"filepath": "exports/escaped.csv", "token": tok})
    assert sym.status_code == 403


def test_kill_session_validates_session_name_and_maps_admin_cli_vs_subagent(monkeypatch, tmp_path):
    """#350: DELETE /api/sessions/{name} validates SESSION_NAME_RE and maps 4-part primary admin-cli vs fleet sub-agents."""
    admin_tok = "tok_admin_350"
    main.VALID_API_TOKENS[admin_tok] = {
        "expires": time.time() + 3600,
        "user": "admin",
        "role": "admin",
        "prefix": "",
    }
    monkeypatch.setattr(routes_sessions, "AGENT_WORKSPACES_DIR", str(tmp_path / "agents"))
    monkeypatch.setattr(routes_sessions, "AIM_CONNECT_ROOT", str(tmp_path / "repo"))

    client = TestClient(main.app, client=("127.0.0.1", 55003))
    try:
        # 1. Invalid session name characters rejected with 400 before subprocess or rmtree
        bad = client.delete(
            "/api/sessions/bad..name",
            params={"delete_workspace": "true"},
            headers={"x-api-token": admin_tok},
        )
        assert bad.status_code == 400

        # 2. 4-part primary session `agent-op_123-admin-cli` resolves to primary user_root_dir (NOT fleet_sessions/admin-cli)
        user_root = tmp_path / "agents" / "agent-op_123"
        sub_dir = user_root / "fleet_sessions" / "admin-cli-sub1"
        sub_dir.mkdir(parents=True)

        fake_run = MagicMock(returncode=0, stderr="")
        with patch("routes_sessions.subprocess.run", return_value=fake_run):
            # Deleting fleet sub-agent deletes ONLY fleet_sessions/admin-cli-sub1
            r_sub = client.delete(
                "/api/sessions/agent-op_123-admin-cli-sub1",
                params={"delete_workspace": "true"},
                headers={"x-api-token": admin_tok},
            )
            assert r_sub.status_code == 200
            assert not sub_dir.exists()
            assert user_root.exists()

            # Deleting primary 4-part `agent-op_123-admin-cli` deletes user_root
            r_prim = client.delete(
                "/api/sessions/agent-op_123-admin-cli",
                params={"delete_workspace": "true"},
                headers={"x-api-token": admin_tok},
            )
            assert r_prim.status_code == 200
            assert not user_root.exists()
    finally:
        main.VALID_API_TOKENS.pop(admin_tok, None)
