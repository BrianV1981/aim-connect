"""TDD suite for J.O.S.H.U.A. Single-Stream Auto-Handoff, 5-Gen Stream & FTS5 History (#340)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import sqlite3
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main
import routes_joshua_analyst as rja


def _mint_token(secret: str, email: str, purpose: str = "ai-analyst", ttl: int = 3600) -> str:
    payload = {"p": purpose, "e": email.lower(), "exp": int(time.time()) + ttl}
    body = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii").rstrip("=")
    sig = base64.urlsafe_b64encode(
        hmac.new(secret.encode("utf-8"), body.encode("utf-8"), hashlib.sha256).digest()
    ).decode("ascii").rstrip("=")
    return f"{body}.{sig}"


def _seed_workspace(root: Path, wid: str, email: str, pipeline: str = "commercial") -> Path:
    ws = root / f"agent-{wid}"
    (ws / "shared_database").mkdir(parents=True, exist_ok=True)
    (ws / "memory-wiki" / "pages").mkdir(parents=True, exist_ok=True)
    (ws / ".env").write_text(
        f"OPERATOR_EMAIL={email}\nOPERATOR_ID={wid}\nPIPELINE_TYPE={pipeline}\n",
        encoding="utf-8",
    )
    (ws / "AGENTS.md").write_text(
        f"# J.O.S.H.U.A. ({pipeline.upper()} Edition)\n",
        encoding="utf-8",
    )
    db_path = ws / "shared_database" / "joshua.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE master_leads (
            business_name TEXT,
            address TEXT,
            city TEXT,
            state TEXT,
            zip TEXT,
            county TEXT,
            owner_name TEXT,
            contact_phone TEXT,
            lead_score INTEGER,
            muted INTEGER,
            date_discovered TEXT
        );
        INSERT INTO master_leads VALUES (
            'CLEARWATER SIGNWORKS STUDIO LLC',
            '1200 Gulf To Bay Blvd',
            'Clearwater',
            'FL',
            '33755',
            'PINELLAS',
            'Marcus Vance',
            '(727) 555-0188',
            9800,
            0,
            '2026-11-29'
        );
        """
    )
    conn.close()
    return ws


@pytest.fixture
def handoff_env(monkeypatch, tmp_path):
    secret = "unit_test_handoff_secret_340"
    ws_root = tmp_path / "agent_workspaces"
    ws_root.mkdir()
    monkeypatch.setenv("AIM_GATEWAY_SIGNING_SECRET", secret)
    monkeypatch.setenv("AIM_JOSHUA_API_KEY", "test_key_340")
    monkeypatch.setattr(main, "ALLOW_HTTP", True)
    monkeypatch.setattr(rja, "AGENT_WORKSPACES_DIR", str(ws_root))
    monkeypatch.setattr(
        rja,
        "resolve_workspace_id_for_email",
        lambda em: "op_aaaa1111aaaa1111aaaa1111aaaa1111"
        if "alpha" in em
        else "op_bbbb2222bbbb2222bbbb2222bbbb2222",
    )
    ws_a = _seed_workspace(
        ws_root,
        "op_aaaa1111aaaa1111aaaa1111aaaa1111",
        "alpha@pilot.example",
        pipeline="waas",
    )
    ws_b = _seed_workspace(
        ws_root,
        "op_bbbb2222bbbb2222bbbb2222bbbb2222",
        "bravo@pilot.example",
        pipeline="commercial",
    )
    return {
        "ws_a": ws_a,
        "ws_b": ws_b,
        "hdr_a": {"Authorization": f"Bearer {_mint_token(secret, 'alpha@pilot.example')}"},
        "hdr_b": {"Authorization": f"Bearer {_mint_token(secret, 'bravo@pilot.example')}"},
    }


def test_waas_pipeline_detection_and_single_stream_bootstrap(handoff_env):
    client = TestClient(main.app)
    res = client.get("/api/joshua/bootstrap", headers=handoff_env["hdr_a"])
    assert res.status_code == 200
    body = res.json()
    assert body["pipeline_type"] == "waas"
    assert "active_generation" in body
    assert body["active_generation"]["gen_number"] == 1
    assert body["active_generation"]["status"] == "ACTIVE"
    assert body["total_generations"] == 1
    assert len(body["stream_generations"]) == 1


def test_auto_baton_handoff_5_gen_stream_and_fts5_history_vault(handoff_env, monkeypatch):
    client = TestClient(main.app)
    hdr_a = handoff_env["hdr_a"]
    hdr_b = handoff_env["hdr_b"]

    # Set a tight handoff budget (2 messages = 1 full exchange per generation) so each turn auto-handoffs!
    monkeypatch.setenv("AIM_JOSHUA_HANDOFF_MAX_MESSAGES", "2")

    captured_system_prompts: list[str] = []

    async def fake_llm(_http_client, *, base_url, api_key, model, messages, tools=None):
        sys_msg = next((m["content"] for m in messages if m["role"] == "system"), "")
        if tools is not None:
            captured_system_prompts.append(sys_msg)
        user_msg = messages[-1]["content"]
        return {
            "choices": [
                {
                    "message": {
                        "content": f"Processed territory request: {user_msg}\n\n🔊 Completed analysis for your request."
                    }
                }
            ],
            "usage": {"prompt_tokens": 200, "completion_tokens": 50},
        }

    monkeypatch.setattr(rja, "_call_openai_chat", fake_llm)

    # Run 6 sequential turns WITHOUT specifying thread_id -> creates Gen 1..Gen 6 (6 sealed + Gen 7 active!)
    topics = [
        "Pinellas channel letter sign permits on Gulf To Bay",
        "Fort Lauderdale Las Olas restaurant hood installations",
        "Clearwater monument signage leads with direct phone",
        "St. Petersburg retail lease signed crossovers",
        "Largo warehouse flex space tenant buildouts",
        "Dunedin brewery patio expansion filings",
    ]
    last_done = {}
    for topic in topics:
        resp = client.post(
            "/api/joshua/chat",
            headers=hdr_a,
            json={"message": topic, "stream": False},
        )
        assert resp.status_code == 200
        last_done = resp.json()
        assert last_done.get("handoff") is not None

    # Verify HANDOFF.md was written and injected into subsequent generation system prompts!
    handoff_md = handoff_env["ws_a"] / "HANDOFF.md"
    assert handoff_md.is_file()
    assert "GEN #" in handoff_md.read_text(encoding="utf-8")
    assert any("ACTIVE BATON HANDOFF" in sp for sp in captured_system_prompts[1:])

    # 1. Stream endpoint returns ONLY the last 5 generations in chronological order for seamless scroll-up
    stream_res = client.get("/api/joshua/stream?limit_generations=5", headers=hdr_a)
    assert stream_res.status_code == 200
    s_body = stream_res.json()
    assert s_body["total_generations"] == 7  # Gen 1..6 sealed + Gen 7 active
    gens = s_body["generations"]
    assert len(gens) == 5
    assert [g["gen_number"] for g in gens] == [3, 4, 5, 6, 7]
    assert gens[-1]["status"] == "ACTIVE"
    assert gens[0]["status"] == "SEALED"

    # 2. History Vault endpoint returns ALL 7 generations + baton_relay chain
    hist_res = client.get("/api/joshua/history", headers=hdr_a)
    assert hist_res.status_code == 200
    h_body = hist_res.json()
    assert h_body["total_generations"] == 7
    assert len(h_body["baton_relay"]) == 7
    assert h_body["baton_relay"][0]["gen"] == "GEN 1"
    assert h_body["baton_relay"][-1]["is_current"] is True

    # Inspect turns of Gen 1 (which scrolled off the 5-gen live window, proving zero data loss!)
    gen1_tid = h_body["baton_relay"][0]["thread_id"]
    turns_res = client.get(f"/api/joshua/history/{gen1_tid}/turns", headers=hdr_a)
    assert turns_res.status_code == 200
    turns = turns_res.json()["turns"]
    assert len(turns) == 1
    assert "Gulf To Bay" in turns[0]["operator"]

    # Tenant B cannot read Tenant A's Gen 1 turns or FTS5 search results
    assert client.get(f"/api/joshua/history/{gen1_tid}/turns", headers=hdr_b).status_code == 404

    # 3. FTS5 search finds Gen 1 ("Gulf To Bay") AND Gen 2 ("Las Olas") instantly for Tenant A, 0 for Tenant B
    fts_a = client.get("/api/joshua/history/search?q=Gulf%20To%20Bay", headers=hdr_a)
    assert fts_a.status_code == 200
    hits_a = fts_a.json()["results"]
    assert len(hits_a) >= 1
    assert hits_a[0]["gen_number"] == 1

    fts_b = client.get("/api/joshua/history/search?q=Gulf%20To%20Bay", headers=hdr_b)
    assert fts_b.status_code == 200
    assert fts_b.json()["results"] == []

    # 4. Agent's own `search_conversation_history` tool recalls Gen 2 ("Las Olas")
    tool_json, ui_meta = rja.asyncio.run(
        rja.dispatch_joshua_tool(
            "search_conversation_history",
            {"query": "Las Olas"},
            ws_dir=handoff_env["ws_a"],
            operator_id="op_aaaa1111aaaa1111aaaa1111aaaa1111",
            seat_email="alpha@pilot.example",
            raw_token="tok",
        )
    )
    parsed_tool = json.loads(tool_json)
    assert parsed_tool["ok"] is True
    assert len(parsed_tool["results"]) >= 1
    assert parsed_tool["results"][0]["gen_number"] == 2
