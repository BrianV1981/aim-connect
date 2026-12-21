import json
import sqlite3
import time
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import main


@pytest.fixture
def admin_token():
    tok = "m" * 64
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 3600,
        "user": "operator",
        "role": "admin",
        "prefix": "",
    }
    yield tok
    main.VALID_API_TOKENS.pop(tok, None)


def test_live_turns_preserves_chronological_segments_for_mid_task_and_final_replies(
    admin_token, tmp_path, monkeypatch
):
    """#394: Consecutive mid-task and final assistant replies emit separate ordered segments."""
    agy_dir = tmp_path / "agy_394"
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

    cid = "conv-agy-394"
    tx_dir = agy_dir / "brain" / cid / ".system_generated" / "logs"
    tx_dir.mkdir(parents=True)

    mid_body = "Full monorepo `npm test` is running in `workspace/issue-222`; waiting for completion."
    mid_spoken = "I am running the full test suite for issue 222 now and will wrap up Phase 2 as soon as it finishes."
    final_body = (
        "**Roadmap Phase 2 (`#207`, `#215`, `#222`) is complete.**\n\n"
        "4. **Wiki & Phase 3 Handoff (`1af7994`):** Prepared `HANDOFF.md` for Phase 3."
    )
    final_spoken = "Roadmap Phase 2 is completely shipped, verified, and live."

    steps = [
        {
            "step_index": 1,
            "type": "USER_INPUT",
            "created_at": "2026-12-21T09:34:56Z",
            "content": "<USER_REQUEST>\nproceed\n</USER_REQUEST>",
        },
        {
            "step_index": 2,
            "type": "PLANNER_RESPONSE",
            "created_at": "2026-12-21T09:35:05Z",
            "content": "",
            "tool_calls": [
                {"name": "read_file", "arguments": {"Path": "/tmp/baseball-mmo/memory-wiki/log.md"}, "output": "ok"}
            ],
        },
        {
            "step_index": 3,
            "type": "PLANNER_RESPONSE",
            "created_at": "2026-12-21T09:35:21Z",
            "content": f"{mid_body}\n\n🔊 {mid_spoken}",
            "tool_calls": [],
        },
        # Exact duplicate repeat should not emit an extra segment
        {
            "step_index": 4,
            "type": "PLANNER_RESPONSE",
            "created_at": "2026-12-21T09:35:22Z",
            "content": f"{mid_body}\n\n🔊 {mid_spoken}",
            "tool_calls": [],
        },
        {
            "step_index": 5,
            "type": "PLANNER_RESPONSE",
            "created_at": "2026-12-21T09:37:00Z",
            "content": "",
            "tool_calls": [
                {"name": "run_command", "arguments": {"CommandLine": "npm test"}, "output": "877 passed"}
            ],
        },
        {
            "step_index": 6,
            "type": "PLANNER_RESPONSE",
            "created_at": "2026-12-21T09:38:40Z",
            "content": "",
            "tool_calls": [
                {"name": "run_command", "arguments": {"CommandLine": "git commit -m done"}, "output": "1af7994"}
            ],
        },
        {
            "step_index": 7,
            "type": "PLANNER_RESPONSE",
            "created_at": "2026-12-21T09:38:52Z",
            "content": f"{final_body}\n\n🔊 {final_spoken}",
            "tool_calls": [],
        },
    ]

    (tx_dir / "transcript.jsonl").write_text(
        "\n".join(json.dumps(s) for s in steps) + "\n", encoding="utf-8"
    )
    conn.execute(
        "INSERT INTO conversation_summaries VALUES (?, ?, ?, 7, ?, ?, 'IDLE', 0)",
        (
            cid,
            "Phase 2 Completion",
            "Phase 2 Completion",
            "2026-12-21 09:38:52+00:00",
            json.dumps(["file:///tmp/baseball-mmo"]),
        ),
    )
    conn.commit()
    conn.close()

    monkeypatch.setenv("AIM_AGY_APP_DATA_DIR", str(agy_dir))
    monkeypatch.setenv("AIM_FORENSICS_DIR", str(tmp_path / "empty_vault"))
    monkeypatch.setenv("AIM_GROK_HOME", str(tmp_path / "empty_grok"))
    monkeypatch.setenv("AIM_CLAUDE_HOME", str(tmp_path / "empty_claude"))

    client = TestClient(main.app)
    with patch("routes_forensics._detect_active_session_pane_hint", return_value=("AGY", "/tmp/baseball-mmo")):
        resp = client.get("/api/sessions/baseball-mmo/live-turns?limit=10", headers={"x-api-token": admin_token})
    assert resp.status_code == 200
    turns = resp.json()["turns"]
    assert len(turns) == 1
    turn = turns[0]

    # Backward-compatible aggregated fields remain populated
    assert mid_body in turn["body"]
    assert final_body in turn["body"]

    # Chronological segments isolate each reply's tools, body, and spoken card
    segments = turn["segments"]
    assert len(segments) == 2

    assert segments[0]["stamp"] == "09:35:21"
    assert segments[0]["tools"] == ["read_file(/tmp/baseball-mmo/memory-wiki/log.md)"]
    assert segments[0]["body"] == mid_body
    assert segments[0]["spoken"] == mid_spoken

    assert segments[1]["stamp"] == "09:38:52"
    assert segments[1]["tools"] == ["run_command(npm test)", "run_command(git commit -m done)"]
    assert segments[1]["body"] == final_body
    assert segments[1]["spoken"] == final_spoken
