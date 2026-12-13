import base64
import hashlib
import hmac
import json
import time

from fastapi.testclient import TestClient

import main
import routes_joshua_analyst as rja
import ws_handler

TEST_SECRET = "c" * 64


def _mint_jwt(email: str, quota_limit: int | None = None, ttl: int = 600) -> str:
    payload: dict = {"p": "ai-analyst", "e": email, "exp": int(time.time()) + ttl}
    if quota_limit is not None:
        payload["ql"] = quota_limit
    b64 = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    sig = base64.urlsafe_b64encode(
        hmac.new(TEST_SECRET.encode(), b64.encode(), hashlib.sha256).digest()
    ).decode().rstrip("=")
    return f"{b64}.{sig}"


def test_byok_header_and_body_rejected_by_default_and_allowed_when_opted_in(monkeypatch, tmp_path):
    """#371 (CONN-027): AIM_ALLOW_SUBSCRIBER_BYOK defaults to false (HTTP 403 on BYOK) so monthly ql quotas hold."""
    monkeypatch.setenv("AIM_ENABLE_HOSTED_MODULES", "true")
    monkeypatch.setenv("AIM_GATEWAY_SIGNING_SECRET", TEST_SECRET)
    monkeypatch.setenv("AIM_JOSHUA_API_KEY", "sk-host-managed-key")
    monkeypatch.setenv("AIM_JOSHUA_MONTHLY_QUERY_LIMIT", "1")
    monkeypatch.delenv("AIM_ALLOW_SUBSCRIBER_BYOK", raising=False)
    monkeypatch.setattr(rja, "AGENT_WORKSPACES_DIR", str(tmp_path))

    async def _fake_llm_complete(_http_client, *, base_url, api_key, model, messages, tools=None):
        return {
            "choices": [{"message": {"role": "assistant", "content": "Verified reply."}}],
            "usage": {"prompt_tokens": 20, "completion_tokens": 10},
        }

    monkeypatch.setattr(rja, "_call_openai_chat", _fake_llm_complete)

    email = "tiered@example.org"
    ws_id = ws_handler.resolve_workspace_id_for_email(email)
    (tmp_path / f"agent-{ws_id}").mkdir(parents=True, exist_ok=True)
    tok = _mint_jwt(email, quota_limit=1)
    client = TestClient(main.app, client=("127.0.0.1", 55371))
    auth_hdr = {"Authorization": f"Bearer {tok}"}

    # 1. Default (unset -> false): X-Joshua-BYOK-Key header MUST return HTTP 403
    r_hdr = client.post(
        "/api/joshua/chat",
        headers={**auth_hdr, "X-Joshua-BYOK-Key": "sk-attacker-byok"},
        json={"message": "Bypass quota via header", "stream": False},
    )
    assert r_hdr.status_code == 403

    # 2. Explicit false: byok_api_key JSON body field MUST return HTTP 403
    monkeypatch.setenv("AIM_ALLOW_SUBSCRIBER_BYOK", "false")
    r_body = client.post(
        "/api/joshua/chat",
        headers=auth_hdr,
        json={"message": "Bypass quota via body", "byok_api_key": "sk-attacker-byok", "stream": False},
    )
    assert r_body.status_code == 403

    # 3. Normal server-key turn consumes the 1 allowed monthly query, then next turn hits HTTP 429
    r_ok = client.post(
        "/api/joshua/chat",
        headers=auth_hdr,
        json={"message": "First metered query", "stream": False},
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["usage"]["query_count"] == 1

    r_cap = client.post(
        "/api/joshua/chat",
        headers=auth_hdr,
        json={"message": "Second metered query over cap", "stream": False},
    )
    assert r_cap.status_code == 429

    # Trying BYOK after hitting 429 STILL returns HTTP 403 when disabled
    r_cap_byok = client.post(
        "/api/joshua/chat",
        headers={**auth_hdr, "X-Joshua-BYOK-Key": "sk-attacker-byok"},
        json={"message": "Try bypassing 429 with BYOK", "stream": False},
    )
    assert r_cap_byok.status_code == 403

    # 4. Opt-in AIM_ALLOW_SUBSCRIBER_BYOK=true restores BYOK turn execution
    monkeypatch.setenv("AIM_ALLOW_SUBSCRIBER_BYOK", "true")
    r_optin = client.post(
        "/api/joshua/chat",
        headers={**auth_hdr, "X-Joshua-BYOK-Key": "sk-legit-optin-byok"},
        json={"message": "Opt-in BYOK query", "stream": False},
    )
    assert r_optin.status_code == 200
    assert r_optin.json()["usage"]["query_count"] == 1
    assert r_optin.json()["usage"]["byok_query_count"] == 1
