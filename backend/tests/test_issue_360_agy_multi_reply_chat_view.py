import json
import sqlite3
import time
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import main
import routes_forensics


@pytest.fixture
def admin_token():
    tok = "k" * 64
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 3600,
        "user": "operator",
        "role": "admin",
        "prefix": "",
    }
    yield tok
    main.VALID_API_TOKENS.pop(tok, None)


def test_agy_live_turns_and_history_preserve_full_main_reply_after_background_followup(
    admin_token, tmp_path, monkeypatch
):
    """#360: Consecutive AGY PLANNER_RESPONSE after SYSTEM_MESSAGE wakeup must never overwrite the main reply."""
    agy_dir = tmp_path / "agy_360"
    agy_dir.mkdir(parents=True)
    db_path = agy_dir / "conversation_summaries.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE conversation_summaries (
            conversation_id TEXT,
            title TEXT,
            preview TEXT,
            step_count INTEGER,
            last_modified_time TEXT,
            workspace_uris TEXT,
            status TEXT,
            nesting_depth INTEGER
        )
        """
    )

    cid = "conv-agy-360"
    tx_dir = agy_dir / "brain" / cid / ".system_generated" / "logs"
    tx_dir.mkdir(parents=True)

    main_body = (
        "100% Agree — Shipped WaaS-Only NO_WEBSITE Moat Isolation (#595/#596), "
        "Upgraded Judith to 3-County Tampa Bay Signs & Wraps, and Restaged Her Launchpad Dossier.\n\n"
        + ("Detailed verification line for Judith 3-county Signs & Wraps migration. " * 70).strip()
    )
    main_spoken = (
        "I completely agree with protecting the website-as-a-service moat and upgraded Judith "
        "to all three Tampa Bay counties with her food truck pipeline stacked."
    )
    full_main_reply = f"{main_body}\n\n🔊 {main_spoken}"

    followup_body = "GHA CI run 47255237698 (e00ded59, #596) passed ✓ success across both jobs."
    followup_spoken = "GitHub Actions CI passed completely across both Python and TypeScript checks."
    followup_reply = f"{followup_body}\n\n🔊 {followup_spoken}"

    compact_steps = [
        {
            "step_index": 1,
            "type": "USER_INPUT",
            "created_at": "2026-12-03T21:50:00Z",
            "content": "<USER_REQUEST>\nFlip Judith contract to 3 counties and isolate WaaS NO_WEBSITE.\n</USER_REQUEST>",
        },
        {
            "step_index": 2,
            "type": "PLANNER_RESPONSE",
            "created_at": "2026-12-03T21:55:00Z",
            "content": "",
            "tool_calls": [
                {"name": "run_command", "arguments": {"CommandLine": "pytest -q"}, "output": "906 passed"}
            ],
        },
        {
            "step_index": 3,
            "type": "PLANNER_RESPONSE",
            "created_at": "2026-12-03T21:58:25Z",
            "content": full_main_reply[:3900],
            "truncated_fields": ["content"],
            "tool_calls": [],
        },
        {
            "step_index": 4,
            "type": "SYSTEM_MESSAGE",
            "created_at": "2026-12-03T22:00:10Z",
            "content": "The following is a <SYSTEM_MESSAGE> not actually sent by the user. Background CI completed.",
        },
        {
            "step_index": 5,
            "type": "PLANNER_RESPONSE",
            "created_at": "2026-12-03T22:00:15Z",
            "content": followup_reply,
            "tool_calls": [],
        },
    ]
    full_steps = [
        compact_steps[0],
        compact_steps[1],
        {
            "step_index": 3,
            "type": "PLANNER_RESPONSE",
            "created_at": "2026-12-03T21:58:25Z",
            "content": full_main_reply,
            "tool_calls": [],
        },
        compact_steps[3],
        compact_steps[4],
    ]
    (tx_dir / "transcript.jsonl").write_text(
        "\n".join(json.dumps(s) for s in compact_steps) + "\n", encoding="utf-8"
    )
    (tx_dir / "transcript_full.jsonl").write_text(
        "\n".join(json.dumps(s) for s in full_steps) + "\n", encoding="utf-8"
    )

    conn.execute(
        "INSERT INTO conversation_summaries VALUES (?, ?, ?, 5, ?, ?, 'RUNNING', 0)",
        (
            cid,
            "Judith 3-County Upgrade",
            "Judith 3-County Upgrade",
            "2026-12-03 22:00:15+00:00",
            json.dumps(["file:///workspace/aim-ld"]),
        ),
    )
    conn.commit()
    conn.close()

    monkeypatch.setenv("AIM_AGY_APP_DATA_DIR", str(agy_dir))
    monkeypatch.setenv("AIM_FORENSICS_DIR", str(tmp_path / "empty_vault"))
    monkeypatch.setenv("AIM_GROK_HOME", str(tmp_path / "empty_grok"))
    monkeypatch.setenv("AIM_CLAUDE_HOME", str(tmp_path / "empty_claude"))

    client = TestClient(main.app)
    with patch("routes_forensics._detect_active_session_pane_hint", return_value=("AGY", "/workspace/aim-ld")):
        live_resp = client.get("/api/sessions/aim-ld/live-turns?limit=10", headers={"x-api-token": admin_token})
    assert live_resp.status_code == 200
    payload = live_resp.json()
    assert payload["vessel"] == "AGY"
    assert payload["turn_count"] == 1
    turn = payload["turns"][0]

    assert "100% Agree — Shipped WaaS-Only NO_WEBSITE Moat Isolation" in turn["body"]
    assert main_body in turn["body"]
    assert followup_body in turn["body"]
    assert main_spoken in turn["spoken"]
    assert followup_spoken in turn["spoken"]
    assert any("run_command(pytest -q)" in t for t in turn["tools"])

    # Also verify History Vault /api/sessions/history/{record_id}/turns preserves both replies
    hist_list = client.get("/api/sessions/history?session=aim-ld", headers={"x-api-token": admin_token})
    assert hist_list.status_code == 200
    recs = hist_list.json()["records"]
    assert recs
    rec_id = recs[0]["id"]
    hist_turns_resp = client.get(
        f"/api/sessions/history/{rec_id}/turns",
        headers={"x-api-token": admin_token},
    )
    assert hist_turns_resp.status_code == 200
    hturns = hist_turns_resp.json()["turns"]
    assert len(hturns) == 1
    assert "100% Agree — Shipped WaaS-Only NO_WEBSITE Moat Isolation" in hturns[0]["agent"]
    assert followup_body in hturns[0]["agent"]
    assert "(Tool step executed)" not in hturns[0]["agent"]


def test_merge_consecutive_assistant_text_deduplicates_prefixes_and_replaces_placeholders():
    """#360: Helper appends distinct consecutive replies while deduplicating exact & streaming-prefix repeats."""
    merge = routes_forensics._merge_consecutive_assistant_text
    assert merge("", "Hello") == "Hello"
    assert merge("Hello", "") == "Hello"
    assert merge("Hello world", "Hello world") == "Hello world"
    assert merge("Hello world", "Hello") == "Hello world"
    assert merge("Hello", "Hello world expanded") == "Hello world expanded"
    combined = merge("First full answer.", "Second async CI update.", separator="\n\n---\n\n")
    assert combined == "First full answer.\n\n---\n\nSecond async CI update."
