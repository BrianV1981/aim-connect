import base64
import hashlib
import hmac
import json
import time

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import main
import routes_agents
import routes_joshua_analyst as rja
import ws_handler

TEST_SECRET = "d" * 64


def _mint_jwt(
    email: str = "sub@example.org",
    *,
    purpose: str | None = "ai-analyst",
    ro: bool = False,
    ttl: int = 900,
) -> str:
    payload: dict = {"e": email, "exp": int(time.time()) + ttl}
    if purpose is not None:
        payload["p"] = purpose
    if ro:
        payload["ro"] = True
    b64 = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    sig = base64.urlsafe_b64encode(
        hmac.new(TEST_SECRET.encode(), b64.encode(), hashlib.sha256).digest()
    ).decode().rstrip("=")
    return f"{b64}.{sig}"


def test_public_tui_ws_disabled_by_default_and_rejects_analyst_purpose_even_when_enabled(monkeypatch, tmp_path):
    """#372 (CONN-028): AIM_ENABLE_PUBLIC_TUI_WS defaults to false; ai-analyst/ai-database JWTs never access TUI routes."""
    monkeypatch.setenv("AIM_ENABLE_HOSTED_MODULES", "true")
    monkeypatch.setenv("AIM_GATEWAY_SIGNING_SECRET", TEST_SECRET)
    monkeypatch.delenv("AIM_ENABLE_PUBLIC_TUI_WS", raising=False)
    monkeypatch.setattr(routes_agents, "AGENT_WORKSPACES_DIR", str(tmp_path))
    monkeypatch.setattr(ws_handler, "AGENT_WORKSPACES_DIR", str(tmp_path))
    monkeypatch.setattr(rja, "AGENT_WORKSPACES_DIR", str(tmp_path))

    email = "sub@example.org"
    ws_id = ws_handler.resolve_workspace_id_for_email(email)
    (tmp_path / f"agent-{ws_id}").mkdir(parents=True, exist_ok=True)

    analyst_tok = _mint_jwt(email, purpose="ai-analyst")
    tui_tok = _mint_jwt(email, purpose="web-session")
    client = TestClient(main.app, client=("127.0.0.1", 55372))

    # 1. HTTP analyst gateway works cleanly while AIM_ENABLE_PUBLIC_TUI_WS is false
    boot = client.get("/api/joshua/bootstrap", headers={"Authorization": f"Bearer {analyst_tok}"})
    assert boot.status_code == 200

    # 2. With AIM_ENABLE_PUBLIC_TUI_WS unset/false, TUI endpoints reject BOTH web-session and ai-analyst JWTs
    for tok in (tui_tok, analyst_tok):
        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect("/ws") as ws:
                ws.send_text(json.dumps({"type": "auth", "token": tok, "harness": "opencode"}))
                ws.receive_text()
        assert exc.value.code == 4003

        assert client.post("/api/grok/oauth/init", params={"token": tok}).status_code == 403
        assert client.get("/api/grok/oauth/status", params={"token": tok}).status_code == 403
        assert client.get(f"/api/fleet/sessions/agent-{ws_id}", params={"token": tok}).status_code == 403
        assert client.delete(f"/api/fleet/sessions/agent-{ws_id}-chat-1", params={"token": tok}).status_code == 403

    # 3. Even when AIM_ENABLE_PUBLIC_TUI_WS=true is explicitly enabled, ai-analyst & ai-database tokens stay blocked
    monkeypatch.setenv("AIM_ENABLE_PUBLIC_TUI_WS", "true")
    db_tok = _mint_jwt(email, purpose="ai-database")
    for non_tui_tok in (analyst_tok, db_tok):
        with pytest.raises(WebSocketDisconnect) as exc2:
            with client.websocket_connect("/ws") as ws:
                ws.send_text(json.dumps({"type": "auth", "token": non_tui_tok, "harness": "opencode"}))
                ws.receive_text()
        assert exc2.value.code == 4003
        assert client.post("/api/grok/oauth/init", params={"token": non_tui_tok}).status_code == 403
        assert client.get(f"/api/fleet/sessions/agent-{ws_id}", params={"token": non_tui_tok}).status_code == 403


def test_read_only_ro_jwt_allows_analyst_reads_without_db_writes_and_blocks_all_mutations(monkeypatch, tmp_path):
    """#372 (CONN-028): Signed 'ro': true JWT permits read views (zero disk mutation) and blocks all writes with 403."""
    monkeypatch.setenv("AIM_ENABLE_HOSTED_MODULES", "true")
    monkeypatch.setenv("AIM_GATEWAY_SIGNING_SECRET", TEST_SECRET)
    monkeypatch.setattr(rja, "AGENT_WORKSPACES_DIR", str(tmp_path))

    email = "customer@example.org"
    ws_id = ws_handler.resolve_workspace_id_for_email(email)
    ws_dir = tmp_path / f"agent-{ws_id}"

    ro_tok = _mint_jwt(email, purpose="ai-analyst", ro=True)
    ro_hdr = {"Authorization": f"Bearer {ro_tok}"}
    client = TestClient(main.app, client=("127.0.0.1", 55373))

    # 1. Read endpoints succeed on an uninitialized workspace WITHOUT creating directories or conversations.db
    for path in (
        "/api/joshua/bootstrap",
        "/api/joshua/stream",
        "/api/joshua/history",
        "/api/joshua/history/search?q=test",
        "/api/joshua/threads",
        "/api/joshua/profile",
        "/api/joshua/macros",
    ):
        resp = client.get(path, headers=ro_hdr)
        assert resp.status_code == 200, f"GET {path} failed with {resp.status_code}: {resp.text}"
    assert not ws_dir.exists(), "Read-only mirror view must not create workspace directories on disk"

    # 2. All mutating endpoints MUST return HTTP 403 under ro=True
    mutations = [
        ("POST", "/api/joshua/chat", {"message": "Run a turn", "stream": False}),
        ("POST", "/api/joshua/export", {"rows": [{"business_name": "Acme"}], "format": "csv"}),
        ("POST", "/api/joshua/threads", {"title": "Injected Thread"}),
        ("PATCH", "/api/joshua/threads/thr_123", {"title": "Renamed"}),
        ("DELETE", "/api/joshua/threads/thr_123", None),
        ("PUT", "/api/joshua/profile", {"company_name": "Tampered"}),
        ("DELETE", "/api/joshua/profile", None),
        ("PUT", "/api/joshua/macros", {"macros": []}),
    ]
    for method, path, body in mutations:
        resp = client.request(method, path, headers=ro_hdr, json=body) if body is not None else client.request(method, path, headers=ro_hdr)
        assert resp.status_code == 403, f"Expected 403 on {method} {path} with ro=True, got {resp.status_code}"


def test_bwrap_argv_includes_unshare_pid_die_with_parent_and_opt_in_unshare_net(monkeypatch, tmp_path):
    """#372 (CONN-028): build_public_sandbox_bwrap_argv enforces --unshare-pid, --die-with-parent, and AIM_BWRAP_UNSHARE_NET."""
    fake_home = tmp_path / "home"
    (fake_home / ".grok" / "bin").mkdir(parents=True)
    seat_dir = tmp_path / "seat"
    (seat_dir / "shared_database").mkdir(parents=True)
    (seat_dir / "brain").mkdir(parents=True)
    (seat_dir / "conversations").mkdir(parents=True)
    (seat_dir / "grok_data").mkdir(parents=True)

    monkeypatch.delenv("AIM_BWRAP_UNSHARE_NET", raising=False)
    argv_default = ws_handler.build_public_sandbox_bwrap_argv(
        harness="grok",
        home_dir=str(fake_home),
        workspace_dir=str(seat_dir),
        shared_data_dir=str(seat_dir / "shared_database"),
        agent_brain_dir=str(seat_dir / "brain"),
        agent_conv_dir=str(seat_dir / "conversations"),
        smtp_setenv_args=[],
    )
    assert "--unshare-pid" in argv_default
    assert "--die-with-parent" in argv_default
    assert "--unshare-net" not in argv_default

    monkeypatch.setenv("AIM_BWRAP_UNSHARE_NET", "true")
    argv_net_isolated = ws_handler.build_public_sandbox_bwrap_argv(
        harness="grok",
        home_dir=str(fake_home),
        workspace_dir=str(seat_dir),
        shared_data_dir=str(seat_dir / "shared_database"),
        agent_brain_dir=str(seat_dir / "brain"),
        agent_conv_dir=str(seat_dir / "conversations"),
        smtp_setenv_args=[],
    )
    assert "--unshare-pid" in argv_net_isolated
    assert "--die-with-parent" in argv_net_isolated
    assert "--unshare-net" in argv_net_isolated
