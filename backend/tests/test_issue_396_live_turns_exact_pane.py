"""TDD suite for #396: exact live pane conversation ID resolution for Chat View (/live-turns) & AGY telemetry."""

import json
import os
import sqlite3
import time
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import harness_registry as hr
import main
import pane_sessions as ps
import routes_forensics
import routes_sessions


CID_PANE_ACTIVE = "b91aa50f-9a93-410c-8800-043276909150"
CID_SIBLING_NEW = "331504bf-9df1-4429-b9a1-20e6a7b55ba6"
CID_OLD_UNINDEXED = "8c9f2d45-46e5-4810-b79f-c82465c4befd"


@pytest.fixture
def admin_token():
    tok = "test-admin-token-396"
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 1800,
        "user": "admin",
        "role": "admin",
        "prefix": "",
    }
    yield tok
    main.VALID_API_TOKENS.pop(tok, None)


def _write_agy_transcript(agy_dir, cid: str, user_text: str, reply_text: str, *, tokens: int = 0, mtime: float | None = None):
    tx_path = agy_dir / "brain" / cid / ".system_generated" / "logs" / "transcript.jsonl"
    tx_path.parent.mkdir(parents=True, exist_ok=True)
    planner_entry = {
        "step_index": 1,
        "type": "PLANNER_RESPONSE",
        "created_at": "2026-12-21T14:41:52Z",
        "content": reply_text,
        "tool_calls": [],
    }
    if tokens > 0:
        planner_entry["input_tokens"] = tokens
        planner_entry["cache_read_tokens"] = 0
    lines = [
        json.dumps(
            {
                "step_index": 0,
                "type": "USER_INPUT",
                "created_at": "2026-12-21T14:41:24Z",
                "content": f"<USER_REQUEST>\n{user_text}\n</USER_REQUEST>",
            }
        ),
        json.dumps(planner_entry),
    ]
    tx_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if mtime is not None:
        os.utime(tx_path, (mtime, mtime))
    return tx_path


def _seed_summaries_db(agy_dir, rows: list[tuple[str, str, str, str]]):
    db_path = agy_dir / "conversation_summaries.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS conversation_summaries (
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
    for cid, title, last_mod, cwd in rows:
        conn.execute(
            "INSERT INTO conversation_summaries VALUES (?, ?, ?, 2, ?, ?, 'IDLE', 0)",
            (cid, title, title, last_mod, json.dumps([f"file://{cwd}"])),
        )
    conn.commit()
    conn.close()


def test_agy_open_file_pattern_matches_presence_lock():
    """#396: Idle AGY processes hold presence/<uuid>.lock even when conversations/<uuid>.db is closed."""
    pat = hr.OPEN_FILE_PATTERNS["agy"]
    assert pat.search(f"/tmp/agy/presence/{CID_PANE_ACTIVE}.lock").group(1) == CID_PANE_ACTIVE
    assert pat.search(f"/tmp/agy/conversations/{CID_PANE_ACTIVE}.db").group(1) == CID_PANE_ACTIVE


def test_resolve_live_pane_session_id_supports_direct_exec_pane_pid(monkeypatch):
    """#396: resolve_live_pane_session_id inspects pane_pid directly when no intermediate shell exists."""
    monkeypatch.setattr(ps, "_read_argv", lambda pid: ["/opt/bin/agy.real", "--dangerously-skip-permissions"] if pid == 9001 else [])
    monkeypatch.setattr(ps, "process_tree", lambda pid: [])
    monkeypatch.setattr(ps, "open_files", lambda pid: [f"/tmp/agy/presence/{CID_PANE_ACTIVE}.lock"] if pid == 9001 else [])

    harness, sid, source = ps.resolve_live_pane_session_id(9001)
    assert harness == "agy"
    assert sid == CID_PANE_ACTIVE
    assert source == "open-file"


def test_live_turns_picks_exact_pane_conversation_when_sibling_shares_cwd(tmp_path, monkeypatch, admin_token):
    """#396: baseball-mmo holding b91aa50f must not show sibling baseball-mmo-tfdfo9's newer 331504bf transcript."""
    proj_dir = tmp_path / "baseball-mmo"
    proj_dir.mkdir(parents=True)
    agy_dir = tmp_path / "agy"
    agy_dir.mkdir(parents=True)

    now = time.time()
    _write_agy_transcript(
        agy_dir,
        CID_PANE_ACTIVE,
        "Forward Batch 4 completion report to successor.",
        "Forwarded Batch 4 to baseball-mmo-tfdfo9.\n\n🔊 Forwarded Batch 4.",
        mtime=now - 300,
    )
    _write_agy_transcript(
        agy_dir,
        CID_SIBLING_NEW,
        "Baton pass from previous J.O.S.H.U.A. session.",
        "Working on #212 and #239 clips.\n\n🔊 Working on issue two twelve.",
        mtime=now,
    )
    _seed_summaries_db(
        agy_dir,
        [
            (CID_PANE_ACTIVE, "Dispatcher session", "2026-12-21T14:41:52Z", str(proj_dir)),
            (CID_SIBLING_NEW, "Successor session", "2026-12-21T14:46:46Z", str(proj_dir)),
        ],
    )

    monkeypatch.setenv("AIM_AGY_APP_DATA_DIR", str(agy_dir))
    monkeypatch.setenv("AIM_FORENSICS_DIR", str(tmp_path / "empty_vault"))
    routes_forensics.clear_history_caches()

    client = TestClient(main.app)
    with (
        patch("routes_forensics._detect_active_session_pane_hint", return_value=("AGY", str(proj_dir))),
        patch("routes_forensics._detect_active_pane_session_id", return_value=CID_PANE_ACTIVE),
    ):
        resp = client.get("/api/sessions/baseball-mmo/live-turns?limit=24", headers={"x-api-token": admin_token})

    assert resp.status_code == 200
    data = resp.json()
    assert CID_PANE_ACTIVE in data["source"]
    assert len(data["turns"]) == 1
    assert "Batch 4" in data["turns"][0]["user"]
    assert "baseball-mmo-tfdfo9" in data["turns"][0]["body"]


def test_live_turns_resolves_unindexed_active_agy_conversation_directly_by_id(tmp_path, monkeypatch, admin_token):
    """#396: When active pane holds an older conversation ID outside LIMIT 250, load its transcript directly."""
    proj_dir = tmp_path / "demo-project"
    proj_dir.mkdir(parents=True)
    agy_dir = tmp_path / "agy"
    agy_dir.mkdir(parents=True)

    _write_agy_transcript(
        agy_dir,
        CID_OLD_UNINDEXED,
        "Standby status check for Demo Project.",
        "Demo Project is standing by on clean tip.\n\n🔊 Standing by.",
        mtime=time.time() - 86400 * 20,
    )
    # Seed DB without CID_OLD_UNINDEXED (simulating >250 newer conversations pushing it out of LIMIT 250)
    _seed_summaries_db(agy_dir, [])

    monkeypatch.setenv("AIM_AGY_APP_DATA_DIR", str(agy_dir))
    monkeypatch.setenv("AIM_FORENSICS_DIR", str(tmp_path / "empty_vault"))
    routes_forensics.clear_history_caches()

    client = TestClient(main.app)
    with (
        patch("routes_forensics._detect_active_session_pane_hint", return_value=("AGY", str(proj_dir))),
        patch("routes_forensics._detect_active_pane_session_id", return_value=CID_OLD_UNINDEXED),
    ):
        resp = client.get("/api/sessions/demo-project/live-turns?limit=24", headers={"x-api-token": admin_token})

    assert resp.status_code == 200
    data = resp.json()
    assert CID_OLD_UNINDEXED in data["source"]
    assert not data["source"].startswith("tmux:")
    assert data["turns"][0]["user"] == "Standby status check for Demo Project."


def test_fleet_telemetry_uses_exact_pane_agy_tokens_when_two_sessions_share_cwd(tmp_path, monkeypatch):
    """#396: Fleet context_tokens must follow each pane's active AGY conversation ID rather than colliding on cwd."""
    proj_dir = tmp_path / "baseball-mmo"
    proj_dir.mkdir(parents=True)
    agy_dir = tmp_path / "agy"
    agy_dir.mkdir(parents=True)

    now = time.time()
    _write_agy_transcript(agy_dir, CID_PANE_ACTIVE, "u1", "a1", tokens=111_000, mtime=now - 300)
    _write_agy_transcript(agy_dir, CID_SIBLING_NEW, "u2", "a2", tokens=222_000, mtime=now)

    monkeypatch.setenv("AIM_AGY_APP_DATA_DIR", str(agy_dir))
    tok1, comp1 = routes_sessions._read_agy_pane_telemetry_by_cid(CID_PANE_ACTIVE, app_data_dir=str(agy_dir))
    tok2, comp2 = routes_sessions._read_agy_pane_telemetry_by_cid(CID_SIBLING_NEW, app_data_dir=str(agy_dir))
    assert tok1 == 111_000 and comp1 == 0
    assert tok2 == 222_000 and comp2 == 0


def test_live_turns_does_not_leak_older_chat_when_new_pane_cid_has_no_transcript_yet(tmp_path, monkeypatch, admin_token):
    """#396: When active pane holds a fresh conversation UUID with no transcript yet, never fall back to an older chat in same cwd."""
    proj_dir = tmp_path / "baseball-mmo"
    proj_dir.mkdir(parents=True)
    agy_dir = tmp_path / "agy"
    agy_dir.mkdir(parents=True)

    _write_agy_transcript(
        agy_dir,
        CID_SIBLING_NEW,
        "Old unrelated prompt in same directory.",
        "Old unrelated reply.\n\n🔊 Old unrelated.",
    )
    _seed_summaries_db(
        agy_dir,
        [(CID_SIBLING_NEW, "Old session", "2026-12-21T10:00:00Z", str(proj_dir))],
    )

    monkeypatch.setenv("AIM_AGY_APP_DATA_DIR", str(agy_dir))
    monkeypatch.setenv("AIM_FORENSICS_DIR", str(tmp_path / "empty_vault"))
    routes_forensics.clear_history_caches()

    fresh_cid = "eeeeeeee-5555-4555-8555-eeeeeeeeeeee"
    client = TestClient(main.app)
    with (
        patch("routes_forensics._detect_active_session_pane_hint", return_value=("AGY", str(proj_dir))),
        patch("routes_forensics._detect_active_pane_session_id", return_value=fresh_cid),
        patch("routes_forensics.subprocess.run", side_effect=FileNotFoundError("no tmux")),
    ):
        resp = client.get("/api/sessions/baseball-mmo/live-turns?limit=24", headers={"x-api-token": admin_token})

    assert resp.status_code == 200
    data = resp.json()
    assert data["turns"] == []
    assert CID_SIBLING_NEW not in (data.get("source") or "")
