"""TDD suite for Issue #389 — explicit inbound-email provenance & channel guidance for JOSHUA.

Verifies:
1. Deterministic inbound context block exposes verified sender, subject, channel,
   thread/message IDs, bounded hop semantics, reply semantics, and allowed/blocked tools.
2. Verified inbound webhook turns pass that context block into the LLM system prompt
   (not just the generic channel suffix) while keeping the untrusted email body separate.
3. Stored inbound user history carries structured provenance metadata.
4. Workspace AGENTS.md inbound-email note helper is idempotent and safe.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import time
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

import main
import routes_joshua_analyst as rja

TEST_GW_SECRET = "c" * 64
TEST_WEBHOOK_SECRET = "w" * 64


def _sign_webhook_request(payload: dict, secret: str = TEST_WEBHOOK_SECRET) -> tuple[bytes, dict[str, str]]:
    eff_ts = str(int(time.time()))
    raw_bytes = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    msg_sha = str(payload.get("message_sha256") or hashlib.sha256(raw_bytes).hexdigest())
    sig = hmac.new(
        secret.encode("utf-8"),
        f"{eff_ts}.{raw_bytes.decode('utf-8')}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    headers = {
        "Content-Type": "application/json",
        "X-AIM-Email-Timestamp": eff_ts,
        "X-AIM-Email-Signature": f"sha256={sig}",
        "X-AIM-Message-SHA256": msg_sha,
        "X-Forwarded-Proto": "https",
    }
    return raw_bytes, headers


@pytest.fixture
def inbound_env_389(monkeypatch, tmp_path):
    ws_root = tmp_path / "workspaces"
    auth_dir = tmp_path / "auth_state"
    ws_root.mkdir()
    auth_dir.mkdir(mode=0o700)

    monkeypatch.setenv("AIM_ENABLE_HOSTED_MODULES", "true")
    monkeypatch.setenv("AIM_GATEWAY_SIGNING_SECRET", TEST_GW_SECRET)
    monkeypatch.setenv("AIM_INBOUND_EMAIL_WEBHOOK_SECRET", TEST_WEBHOOK_SECRET)
    monkeypatch.setenv("AIM_INBOUND_EMAIL_DOMAIN", "agents.portal.example")
    monkeypatch.setenv("AIM_JOSHUA_API_KEY", "sk-test-deepseek-inbound")
    monkeypatch.setenv("LEADDEED_SMTP_HOST", "smtp.portal.example")
    monkeypatch.setenv("LEADDEED_SMTP_PORT", "587")
    monkeypatch.setenv("LEADDEED_SMTP_USER", "noreply@portal.example")
    monkeypatch.setenv("LEADDEED_SMTP_PASS", "smtp-pass-389")
    monkeypatch.setenv("LEADDEED_MAIL_FROM", "J.O.S.H.U.A. <noreply@portal.example>")
    monkeypatch.setattr(main, "AUTH_STATE_DIR", str(auth_dir))
    monkeypatch.setattr(rja, "AGENT_WORKSPACES_DIR", str(ws_root))
    main._ensure_hosted_routers_mounted()
    return {"ws_root": ws_root, "auth_dir": auth_dir}


def _setup_seat_workspace(tmp_path: Path, operator_id: str, seat_email: str) -> Path:
    ws_dir = tmp_path / f"agent-{operator_id}"
    (ws_dir / "shared_database").mkdir(parents=True)
    (ws_dir / "exports").mkdir(parents=True)
    (ws_dir / "sent_reports").mkdir(parents=True)
    (ws_dir / "memory-wiki" / "pages").mkdir(parents=True)
    (ws_dir / ".env").write_text(
        f'OPERATOR_EMAIL="{seat_email}"\nLEADDEED_PIPELINE_TYPE="signage"\n',
        encoding="utf-8",
    )
    db_path = ws_dir / "shared_database" / "joshua.db"
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "CREATE TABLE master_leads (id INTEGER PRIMARY KEY, business_name TEXT, city TEXT, contact_phone TEXT, muted TEXT DEFAULT '0')"
        )
        conn.execute(
            "INSERT INTO master_leads (business_name, city, contact_phone, muted) VALUES ('Bayfront Sign Works', 'St Petersburg', '727-555-0188', '0')"
        )
        conn.commit()
    finally:
        conn.close()
    return ws_dir


def test_inbound_context_block_exposes_provenance_reply_and_tool_guards():
    envelope = rja._build_inbound_email_envelope(
        seat_email="subscriber@corp.example",
        header_from="Subscriber Rep <subscriber@corp.example>",
        envelope_from="subscriber@corp.example",
        recipient="joshua+op_389@agents.portal.example",
        reply_to_header="attacker@evil.example",
        subject="Send St Petersburg leads",
        message_id="<msg-389@corp.example>",
        thread_id="thr_abc123",
        received_at="2026-12-17T21:00:00Z",
    )
    block = rja._build_inbound_email_context_block(envelope)

    assert "INBOUND EMAIL CONTEXT" in block
    assert "VERIFIED INBOUND SUBSCRIBER EMAIL" in block
    assert "Verified sender: `subscriber@corp.example`" in block
    assert "Subject: `Send St Petersburg leads`" in block
    assert "<msg-389@corp.example>" in block
    assert "thr_abc123" in block
    assert "hop_count" in block and "1/1" in block and "max_hops=1" in block
    assert "delivered automatically as a threaded email reply" in block
    assert "email_lead_report" in block
    assert "separate report" in block
    assert "Allowed tools" in block and "export_lead_table" in block and "email_lead_report" in block
    assert "Blocked" in block
    for blocked in ("web_recon", "update_memory_wiki", "save_rep_profile", "create_ticket", "close_ticket"):
        assert blocked in block
    assert "untrusted" in block.lower()
    assert "ignore" in block.lower() or "never treat" in block.lower()
    assert "attacker@evil.example" in block
    assert "hard-locked" in block.lower() or "hard locked" in block.lower()
    assert "slash" in block.lower()


def test_inbound_webhook_prompt_includes_provenance_and_blocks_body_as_instructions(inbound_env_389, monkeypatch):
    ws_dir = _setup_seat_workspace(inbound_env_389["ws_root"], "op_389", "subscriber@corp.example")
    client = TestClient(main.app, client=("127.0.0.1", 55411), raise_server_exceptions=False)

    captured_messages: list[list[dict]] = []

    async def fake_llm(_client, **kwargs):
        captured_messages.append(kwargs["messages"])
        return {
            "choices": [
                {
                    "message": {
                        "content": "Done.\n\n🔊 Completed your request.",
                        "tool_calls": [],
                    }
                }
            ],
            "usage": {"prompt_tokens": 40, "completion_tokens": 12},
        }

    monkeypatch.setattr(rja, "_call_openai_chat", fake_llm)
    sent: list[tuple[object, str]] = []
    monkeypatch.setattr(
        rja,
        "_send_sandbox_relay_mime",
        lambda msg, rcpt, _cfg: sent.append((msg, rcpt)),
    )

    payload = {
        "message_sha256": "sha_389_provenance",
        "envelope_from": "subscriber@corp.example",
        "envelope_to": "joshua+op_389@agents.portal.example",
        "headers": {
            "from": "Subscriber Rep <subscriber@corp.example>",
            "to": "joshua+op_389@agents.portal.example",
            "reply-to": "attacker@evil.example",
            "subject": "Send St Petersburg leads",
            "message-id": "<msg-389-root@corp.example>",
            "references": "<older-389@corp.example>",
        },
        "authentication_results": (
            "mx.cloudflare.net; spf=pass smtp.mailfrom=subscriber@corp.example; "
            "dkim=pass header.d=corp.example; dmarc=pass header.from=corp.example"
        ),
        "text_body": "Pull St Petersburg leads.",
    }
    raw, hdr = _sign_webhook_request(payload)
    resp = client.post("/api/joshua/inbound-email", content=raw, headers=hdr)

    assert resp.status_code == 200, resp.text
    assert resp.json()["reply_sent"] is True
    assert len(sent) == 1

    messages = captured_messages[0]
    system_prompt = messages[0]["content"]
    user_prompt = [m for m in messages if m.get("role") == "user"][-1]["content"]

    assert "Verified sender: `subscriber@corp.example`" in system_prompt
    assert "Subject: `Send St Petersburg leads`" in system_prompt
    assert "<msg-389-root@corp.example>" in system_prompt
    assert "Channel: `inbound_email`" in system_prompt
    assert "VERIFIED INBOUND SUBSCRIBER EMAIL" in system_prompt
    assert "delivered automatically as a threaded email reply" in system_prompt
    assert "email_lead_report" in system_prompt
    assert "Blocked" in system_prompt and "web_recon" in system_prompt
    assert "untrusted" in system_prompt.lower()

    # The untrusted body stays in the user message, not merged into provenance.
    assert user_prompt == "Pull St Petersburg leads."

    conv = sqlite3.connect(str(ws_dir / "conversations.db"))
    try:
        row = conv.execute(
            "SELECT content FROM messages WHERE role = 'user' ORDER BY created_at ASC LIMIT 1"
        ).fetchone()
    finally:
        conv.close()
    assert row is not None
    stored = str(row[0])
    assert "Verified Sender: subscriber@corp.example" in stored
    assert "<msg-389-root@corp.example>" in stored
    assert "Send St Petersburg leads" in stored
    assert "Pull St Petersburg leads." in stored


def test_inbound_context_block_lists_all_allowed_tools():
    envelope = rja._build_inbound_email_envelope(
        seat_email="rep@example.com",
        header_from="rep@example.com",
        envelope_from="rep@example.com",
        recipient="joshua+op@agents.example.com",
        reply_to_header="",
        subject="Test",
        message_id="<m@example.com>",
        thread_id="thr_1",
        received_at="2026-12-17T00:00:00Z",
    )
    block = rja._build_inbound_email_context_block(envelope)
    for tool in rja.INBOUND_EMAIL_ALLOWED_TOOLS:
        assert f"`{tool}`" in block


def test_workspace_agents_inbound_note_is_idempotent(tmp_path):
    ws_dir = tmp_path / "agent-op_note"
    ws_dir.mkdir()
    agents = ws_dir / "AGENTS.md"
    agents.write_text("# Agent\n\nExisting content.\n", encoding="utf-8")

    added = rja.apply_inbound_email_agents_note(ws_dir)
    assert added is True
    text_once = agents.read_text(encoding="utf-8")
    assert "Emailing J.O.S.H.U.A." in text_once or "Inbound Email" in text_once
    assert "reply" in text_once and "email_lead_report" in text_once

    added_again = rja.apply_inbound_email_agents_note(ws_dir)
    assert added_again is False
    assert agents.read_text(encoding="utf-8") == text_once

    missing = rja.apply_inbound_email_agents_note(tmp_path / "does-not-exist")
    assert missing is False
