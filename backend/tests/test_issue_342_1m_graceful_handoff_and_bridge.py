"""TDD suite for Issue #342:
1. 1M-token context window (`300,000` 30% graceful next-turn warning mark + `500,000` 50% hard cliff)
2. Graceful `prepare_baton_handoff` LLM-authored `HANDOFF.md` during the armed turn (user never left hanging)
3. Verbatim final-exchange bridge into `GEN #(N+1)` `prior_history` for immediate post-handoff awareness
4. Removal of legacy `LIMIT 24` message truncation
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import sqlite3
import time
from pathlib import Path

from fastapi.testclient import TestClient

import main
import routes_joshua_analyst as rja


def _mint_token(secret: str, email: str) -> str:
    payload = {"p": "ai-analyst", "e": email.lower(), "exp": int(time.time()) + 3600}
    body = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii").rstrip("=")
    sig = base64.urlsafe_b64encode(
        hmac.new(secret.encode("utf-8"), body.encode("utf-8"), hashlib.sha256).digest()
    ).decode("ascii").rstrip("=")
    return f"{body}.{sig}"


def test_30pct_graceful_next_turn_warning_prepare_baton_and_verbatim_last_reply_bridge(monkeypatch, tmp_path):
    secret = "test_secret_342"
    ws_root = tmp_path / "workspaces"
    ws = ws_root / "agent-op_graceful342"
    (ws / "shared_database").mkdir(parents=True)
    (ws / "memory-wiki" / "pages").mkdir(parents=True)
    (ws / ".env").write_text("OPERATOR_EMAIL=rep@example.com\nPIPELINE_TYPE=hospitality\n", encoding="utf-8")
    conn = sqlite3.connect(str(ws / "shared_database" / "joshua.db"))
    conn.execute("CREATE TABLE master_leads (business_name TEXT, seats TEXT, contact_phone TEXT)")
    conn.close()

    monkeypatch.setenv("AIM_GATEWAY_SIGNING_SECRET", secret)
    monkeypatch.setenv("AIM_JOSHUA_API_KEY", "test_key_342")
    monkeypatch.setattr(main, "ALLOW_HTTP", True)
    monkeypatch.setattr(rja, "AGENT_WORKSPACES_DIR", str(ws_root))
    monkeypatch.setattr(rja, "resolve_workspace_id_for_email", lambda _e: "op_graceful342")

    hdr = {"Authorization": f"Bearer {_mint_token(secret, 'rep@example.com')}"}
    client = TestClient(main.app)

    recorded_calls: list[list[dict]] = []
    call_idx = {"n": 0}

    async def fake_llm(_http_client, *, base_url, api_key, model, messages, tools=None):
        call_idx["n"] += 1
        n = call_idx["n"]
        recorded_calls.append(list(messages))

        if n == 1:
            # Turn 1 crosses 30% (315,000 / 1,000,000) -> arms warning for Turn 2 WITHOUT abruptly sealing yet!
            return {
                "choices": [{"message": {"content": "Found Innisbrook Resort and 400 Coronado Dr.\n\n🔊 Found two multi-outlet resorts."}}],
                "usage": {"prompt_tokens": 315_000, "completion_tokens": 600},
            }
        if n == 2:
            # Turn 2 Round 1: verify system prompt warned J.O.S.H.U.A. and invoke prepare_baton_handoff!
            sys_prompt = messages[0]["content"]
            assert "GRACEFUL BATON HANDOFF ARMED" in sys_prompt
            return {
                "choices": [
                    {
                        "message": {
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_prep_1",
                                    "type": "function",
                                    "function": {
                                        "name": "prepare_baton_handoff",
                                        "arguments": json.dumps(
                                            {
                                                "active_objectives": "Recurring exterior storefront & resort route across Pinellas",
                                                "shortlisted_accounts": "1. Innisbrook Resort (727-942-2000) | 2. 400 Coronado Dr (727-229-8171)",
                                                "insights_and_traps": "Skip 1936 W Main St commissary kitchen (29 food trucks, no storefront).",
                                                "next_steps": "Option A: Beach Corridor Route | Option B: Deep recon on Innisbrook GM",
                                            }
                                        ),
                                    },
                                }
                            ],
                        }
                    }
                ],
                "usage": {"prompt_tokens": 322_000, "completion_tokens": 250},
            }
        if n == 3:
            # Turn 2 Round 2: complete user answer cleanly (user is NEVER left hanging!)
            return {
                "choices": [
                    {
                        "message": {
                            "content": "Here is your Coronado Dr breakdown. Want Option A (Beach Corridor Route) or Option B (Innisbrook GM recon) next?\n\n🔊 Ready for Option A or Option B."
                        }
                    }
                ],
                "usage": {"prompt_tokens": 323_000, "completion_tokens": 300},
            }
        # Turn 3 (first turn of GEN #2): verify GEN #2 has the FULL verbatim final reply of GEN #1 in messages!
        return {
            "choices": [{"message": {"content": "Executing Option A Beach Corridor Route right away!\n\n🔊 Building your Beach Corridor Route now."}}],
            "usage": {"prompt_tokens": 4_500, "completion_tokens": 120},
        }

    monkeypatch.setattr(rja, "_call_openai_chat", fake_llm)

    # Turn 1: hits 315k tokens (>=300k warn, <500k cliff) -> stays on GEN 1, arms handoff for Turn 2
    r1 = client.post("/api/joshua/chat", headers=hdr, json={"message": "Find multi-outlet beachfront properties", "stream": False})
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["gen_number"] == 1
    assert d1["active_gen_number"] == 1
    assert d1["handoff"] is None
    assert d1["context_warning"]["armed_for_next_turn"] is True

    # Turn 2: runs with graceful warning banner, calls prepare_baton_handoff, answers user completely, THEN rotates GEN 1 -> GEN 2!
    r2 = client.post("/api/joshua/chat", headers=hdr, json={"message": "Break down 400 Coronado Dr for me", "stream": False})
    assert r2.status_code == 200
    d2 = r2.json()
    assert "Option A (Beach Corridor Route)" in d2["content"]
    assert d2["gen_number"] == 1
    assert d2["active_gen_number"] == 2
    assert d2["handoff"]["from_gen"] == 1
    assert d2["handoff"]["to_gen"] == 2

    handoff_text = (ws / "HANDOFF.md").read_text(encoding="utf-8")
    assert "Innisbrook Resort (727-942-2000)" in handoff_text
    assert "Skip 1936 W Main St commissary kitchen" in handoff_text
    assert "## 5. Final Verbatim Exchange of GEN #1 (Immediate Awareness)" in handoff_text
    assert "Option A (Beach Corridor Route) or Option B (Innisbrook GM recon)" in handoff_text

    # Turn 3 (GEN #2): user simply says "Let's do Option A" — verify GEN #2 received GEN #1's full verbatim last exchange!
    r3 = client.post("/api/joshua/chat", headers=hdr, json={"message": "Let's do Option A", "stream": False})
    assert r3.status_code == 200
    gen2_msgs = recorded_calls[-1]
    assistant_history_msgs = [m["content"] for m in gen2_msgs if m["role"] == "assistant"]
    assert any("Option A (Beach Corridor Route) or Option B (Innisbrook GM recon)" in c for c in assistant_history_msgs)


def test_50pct_hard_cliff_triggers_immediate_handoff(monkeypatch, tmp_path):
    secret = "test_secret_cliff_342"
    ws_root = tmp_path / "workspaces"
    ws = ws_root / "agent-op_cliff342"
    (ws / "shared_database").mkdir(parents=True)
    (ws / "memory-wiki" / "pages").mkdir(parents=True)
    (ws / ".env").write_text("OPERATOR_EMAIL=cliff@example.com\nPIPELINE_TYPE=commercial\n", encoding="utf-8")

    monkeypatch.setenv("AIM_GATEWAY_SIGNING_SECRET", secret)
    monkeypatch.setenv("AIM_JOSHUA_API_KEY", "test_key_342")
    monkeypatch.setattr(main, "ALLOW_HTTP", True)
    monkeypatch.setattr(rja, "AGENT_WORKSPACES_DIR", str(ws_root))
    monkeypatch.setattr(rja, "resolve_workspace_id_for_email", lambda _e: "op_cliff342")

    async def fake_cliff_llm(_http_client, *, base_url, api_key, model, messages, tools=None):
        return {
            "choices": [{"message": {"content": "Massive analysis complete.\n\n🔊 Analysis complete."}}],
            "usage": {"prompt_tokens": 505_000, "completion_tokens": 1_000},
        }

    monkeypatch.setattr(rja, "_call_openai_chat", fake_cliff_llm)

    hdr = {"Authorization": f"Bearer {_mint_token(secret, 'cliff@example.com')}"}
    client = TestClient(main.app)
    r = client.post("/api/joshua/chat", headers=hdr, json={"message": "Run full sweep", "stream": False})
    assert r.status_code == 200
    d = r.json()
    assert d["handoff"] is not None
    assert d["handoff"]["from_gen"] == 1
    assert d["handoff"]["to_gen"] == 2
