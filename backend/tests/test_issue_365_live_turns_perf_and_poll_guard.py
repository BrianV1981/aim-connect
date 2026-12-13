"""TDD suite for #365: live-turns / history caching, OpenCode COUNT(*) SQL, and LiveTranscriptStage poll guard."""

import json
import os
import sqlite3
import time
from pathlib import Path

import main  # noqa: F401
import routes_forensics as rf

WORKTREE_ROOT = Path(__file__).resolve().parents[2]
LIVE_TRANSCRIPT_JSX = WORKTREE_ROOT / "frontend" / "src" / "components" / "LiveTranscriptStage.jsx"
ROUTES_FORENSICS_PY = WORKTREE_ROOT / "backend" / "routes_forensics.py"


def _make_agy_fixture(tmp_path: Path, cid: str = "conv-365", turns: list[str] | None = None) -> tuple[Path, Path]:
    agy_root = tmp_path / "agy"
    logs_dir = agy_root / "brain" / cid / ".system_generated" / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    tx = logs_dir / "transcript.jsonl"
    turns = turns or ["First prompt"]
    lines = []
    step_idx = 0
    for prompt in turns:
        lines.append(json.dumps({"step_index": step_idx, "type": "USER_INPUT", "content": prompt}))
        step_idx += 1
        lines.append(
            json.dumps(
                {
                    "step_index": step_idx,
                    "type": "PLANNER_RESPONSE",
                    "content": f"Reply to {prompt}",
                    "usage": {"input_tokens": 1200, "output_tokens": 100},
                }
            )
        )
        step_idx += 1
    tx.write_text("\n".join(lines) + "\n", encoding="utf-8")

    db_path = agy_root / "conversation_summaries.db"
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
    conn.execute("DELETE FROM conversation_summaries")
    conn.execute(
        "INSERT INTO conversation_summaries VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
        (
            cid,
            "Demo 365",
            "Preview",
            len(lines),
            "2026-12-08T04:00:00Z",
            json.dumps(["file:///workspace/demo-repo"]),
            "RUNNING",
        ),
    )
    conn.commit()
    conn.close()
    return agy_root, tx


def test_history_records_ttl_cache_avoids_redundant_scans_and_invalidates_on_db_change(monkeypatch, tmp_path):
    """#365: _collect_project_history_records() caches repeated polls and invalidates when DB/env changes."""
    agy_root, _ = _make_agy_fixture(tmp_path)
    monkeypatch.setenv("AIM_AGY_APP_DATA_DIR", str(agy_root))
    monkeypatch.setenv("AIM_CLAUDE_HOME", str(tmp_path / "no-claude"))
    monkeypatch.setenv("AIM_GROK_HOME", str(tmp_path / "no-grok"))
    monkeypatch.setenv("AIM_OPENCODE_DATA_DIR", str(tmp_path / "no-oc"))
    monkeypatch.setenv("AIM_FORENSICS_DIR", str(tmp_path / "no-vault"))
    monkeypatch.setattr(rf, "AGENT_WORKSPACES_DIR", str(tmp_path / "no-workspaces"))
    rf.clear_history_caches()

    claude_scan_calls = 0
    orig_scan_claude = rf._scan_claude_session_records

    def counting_claude_scan(seen_paths):
        nonlocal claude_scan_calls
        claude_scan_calls += 1
        return orig_scan_claude(seen_paths)

    monkeypatch.setattr(rf, "_scan_claude_session_records", counting_claude_scan)

    recs1 = rf._collect_project_history_records()
    recs2 = rf._collect_project_history_records()
    assert len(recs1) == 1
    assert len(recs2) == 1
    assert claude_scan_calls == 1, "Second call within TTL with unchanged DB/env must hit history cache"

    # Mutate conversation_summaries.db -> stat changes -> automatic cache invalidation
    db_path = agy_root / "conversation_summaries.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "INSERT INTO conversation_summaries VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
        (
            "conv-365-b",
            "Second Conv",
            "Preview B",
            2,
            "2026-12-08T04:05:00Z",
            json.dumps(["file:///workspace/demo-repo"]),
            "IDLE",
        ),
    )
    conn.commit()
    conn.close()
    # Ensure distinct mtime_ns even on coarse filesystems
    st = os.stat(db_path)
    os.utime(db_path, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000))

    recs3 = rf._collect_project_history_records()
    assert len(recs3) == 2
    assert claude_scan_calls == 2, "DB update must invalidate history cache immediately"


def test_parse_transcript_source_and_turn_count_cache_invalidate_on_growth_and_rewind(tmp_path):
    """#365: File-backed transcript parsing and turn counting cache by (mtime_ns, size) and invalidate immediately on append/rewind."""
    rf.clear_history_caches()
    agy_root, tx = _make_agy_fixture(tmp_path, cid="conv-cache", turns=["Turn one"])

    # Warm cache
    cnt1, title1 = rf._count_jsonl_user_turns(str(tx))
    steps1 = rf.parse_transcript_source(str(tx), max_turns=240)
    assert cnt1 == 1
    assert title1 == "Turn one"
    assert len(steps1) == 2

    # Mutating returned list/dicts must not poison the cached copy
    steps1[0]["content"] = "MUTATED_BY_CALLER"
    steps1_again = rf.parse_transcript_source(str(tx), max_turns=240)
    assert steps1_again[0]["content"] == "Turn one"

    # Append a second turn -> size/mtime changes -> immediate invalidation
    with tx.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"step_index": 2, "type": "USER_INPUT", "content": "Turn two"}) + "\n")
        fh.write(json.dumps({"step_index": 3, "type": "PLANNER_RESPONSE", "content": "Reply two"}) + "\n")
    st = os.stat(tx)
    os.utime(tx, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000))

    cnt2, _ = rf._count_jsonl_user_turns(str(tx))
    steps2 = rf.parse_transcript_source(str(tx), max_turns=240)
    assert cnt2 == 2
    assert len(steps2) == 4

    # Simulate AGY /rewind deleting step_index >= 2 in conversations/<cid>.db
    conv_dir = agy_root / "conversations"
    conv_dir.mkdir(parents=True, exist_ok=True)
    conv_db = conv_dir / "conv-cache.db"
    conn = sqlite3.connect(str(conv_db))
    conn.execute("CREATE TABLE steps (idx INTEGER)")
    conn.execute("INSERT INTO steps VALUES (0), (1)")
    conn.commit()
    conn.close()

    cnt3, _ = rf._count_jsonl_user_turns(str(tx))
    steps3 = rf.parse_transcript_source(str(tx), max_turns=240)
    assert cnt3 == 1, "Rewind in conversations/<cid>.db must invalidate cached turn count"
    assert len(steps3) == 2, "Rewind in conversations/<cid>.db must invalidate cached transcript parse"


def test_opencode_scan_uses_sql_count_instead_of_loading_full_message_blobs(monkeypatch, tmp_path):
    """#365: _scan_opencode_session_records() uses SQL COUNT(*) GROUP BY instead of fetching full message.data blobs."""
    src = ROUTES_FORENSICS_PY.read_text(encoding="utf-8")
    assert "SELECT session_id, data FROM message" not in src
    assert "GROUP BY session_id" in src

    oc_dir = tmp_path / "opencode"
    oc_dir.mkdir(parents=True, exist_ok=True)
    oc_db = oc_dir / "opencode.db"
    now_ms = int(time.time() * 1000)
    conn = sqlite3.connect(str(oc_db))
    conn.execute(
        """
        CREATE TABLE session (
            id TEXT PRIMARY KEY,
            parent_id TEXT,
            title TEXT,
            directory TEXT,
            time_created INTEGER,
            time_updated INTEGER,
            tokens_input INTEGER,
            tokens_cache_read INTEGER
        )
        """
    )
    conn.execute("CREATE TABLE message (id TEXT PRIMARY KEY, session_id TEXT, data TEXT)")
    conn.execute(
        "INSERT INTO session VALUES (?, NULL, ?, ?, ?, ?, ?, ?)",
        ("ses_365", "Perf Check", "/workspace/demo-repo", now_ms, now_ms, 5000, 1000),
    )
    conn.execute("INSERT INTO message VALUES ('m1', 'ses_365', ?)", (json.dumps({"role": "user"}),))
    conn.execute("INSERT INTO message VALUES ('m2', 'ses_365', ?)", (json.dumps({"role": "assistant"}),))
    conn.execute("INSERT INTO message VALUES ('m3', 'ses_365', ?)", (json.dumps({"role": "user"}),))
    conn.commit()
    conn.close()

    monkeypatch.setenv("AIM_OPENCODE_DATA_DIR", str(oc_dir))
    monkeypatch.setattr(rf, "AGENT_WORKSPACES_DIR", str(tmp_path / "no-workspaces"))
    rf.clear_history_caches()
    recs = rf._scan_opencode_session_records()
    assert len(recs) == 1
    assert recs[0]["id"] == "ses_365"
    assert recs[0]["turns"] == 2


def test_frontend_live_transcript_stage_aborts_stale_and_dedups_inflight_polls():
    """#365: LiveTranscriptStage.jsx aborts stale live-turns requests on switch/unmount and skips overlapping interval polls."""
    src = LIVE_TRANSCRIPT_JSX.read_text(encoding="utf-8")
    assert "AbortController" in src
    assert "signal:" in src or "signal }" in src or "{ signal }" in src
    assert "inFlight" in src
