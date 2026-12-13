"""TDD suite for aim-connect Issue #379:
1. 5-second SSE keepalive comment frames (`: keepalive`) emitted while awaiting slow upstream LLM/tool work,
   preventing mobile browser / proxy idle socket drops.
2. `AIM_JOSHUA_HIDE_INTERNAL_TOOL_EVENTS=true` omits internal SQL/schema debug tool events and strips
   `table_preview` raw SQL payloads from SSE `tool_result`/`done`, `conversations.db`, `/api/joshua/bootstrap`,
   `/api/joshua/stream`, and `/api/joshua/threads/{tid}`, while preserving explicit customer-facing action
   receipts (`export_lead_table` / `export_file`, `email_lead_report`, `save_rep_profile`, tickets).
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import routes_joshua_analyst as rja


def test_379_sanitize_client_tool_events_strips_sql_plumbing_and_table_previews():
    raw_events = [
        {"id": "c1", "tool": "describe_workspace_data", "summary": "Inspected territory workspace schema"},
        {
            "id": "c2",
            "tool": "query_leads_sql",
            "summary": "SQL returned 25 row(s)",
            "row_count": 25,
            "table_preview": {
                "title": "SQL Query Results (25 rows)",
                "columns": ["business_name", "lead_score", "source_provenance"],
                "rows": [{"business_name": "ACME LLC", "lead_score": "38500", "source_provenance": "DBPR"}],
            },
        },
        {
            "id": "c3",
            "tool": "generate_google_maps_links",
            "summary": "Generated 5 Google Maps pin(s)",
            "table_preview": {"title": "Pins", "columns": ["business_name"], "rows": [{"business_name": "ACME"}]},
        },
        {
            "id": "c4",
            "tool": "export_lead_table",
            "summary": "Exported 25 rows to call_sheet.xlsx",
            "export_file": {
                "filename": "call_sheet.xlsx",
                "relative_path": "exports/call_sheet.xlsx",
                "format": "xlsx",
                "row_count": 25,
                "download_path": "/download/agent-op_1?filepath=exports/call_sheet.xlsx&token=abc",
            },
            "table_preview": {
                "title": "call_sheet.xlsx",
                "columns": ["business_name"],
                "rows": [{"business_name": "ACME LLC"}],
            },
        },
        {"id": "c5", "tool": "email_lead_report", "summary": "Emailed territory report"},
        {"id": "c6", "tool": "save_rep_profile", "summary": "Saved Rep Profile", "profile": {"company_name": "Signs"}},
        {"id": "c7", "tool": "create_ticket", "summary": "Opened ticket #5"},
    ]

    cleaned = rja.sanitize_client_tool_events(raw_events, hide_internal=True)
    assert [e["tool"] for e in cleaned] == [
        "export_lead_table",
        "email_lead_report",
        "save_rep_profile",
        "create_ticket",
    ]
    for ev in cleaned:
        assert "table_preview" not in ev
    assert cleaned[0]["export_file"]["filename"] == "call_sheet.xlsx"

    # When hide_internal=False (default Mode A standalone behavior), events remain untouched
    untouched = rja.sanitize_client_tool_events(raw_events, hide_internal=False)
    assert len(untouched) == len(raw_events)
    assert "table_preview" in untouched[1]


def test_379_iter_events_with_heartbeat_emits_keepalive_frames_during_slow_turn():
    async def _slow_source():
        yield ("status", {"step": 1, "message": "Analyzing..."})
        await asyncio.sleep(0.18)
        yield ("done", {"content": "Finished!"})

    async def _collect():
        frames = []
        async for ev_type, ev_data in rja._iter_events_with_heartbeat(
            _slow_source(),
            heartbeat_interval_s=0.06,
        ):
            frames.append((ev_type, ev_data))
        return frames

    frames = asyncio.run(_collect())
    types = [f[0] for f in frames]
    assert types[0] == "status"
    assert "__heartbeat__" in types
    assert types[-1] == "done"


def test_379_env_flag_omits_sql_tool_events_and_table_previews_from_stream_payload(
    tmp_path: Path, monkeypatch
):
    monkeypatch.setenv("AIM_JOSHUA_HIDE_INTERNAL_TOOL_EVENTS", "true")
    ws_dir = tmp_path / "agent-op_test379"
    ws_dir.mkdir(parents=True)

    conn = rja._open_conversations_db(ws_dir)
    active = rja._ensure_seat_generation_chain(conn, "op_test379", "rep@example.com")
    tid = active["thread_id"]
    legacy_events = [
        {
            "id": "sql1",
            "tool": "query_leads_sql",
            "summary": "SQL returned 30 row(s)",
            "table_preview": {"title": "SQL Query Results", "columns": ["a"], "rows": [{"a": "1"}]},
        },
        {
            "id": "exp1",
            "tool": "export_lead_table",
            "summary": "Exported 10 rows to leads.xlsx",
            "export_file": {"filename": "leads.xlsx", "row_count": 10, "format": "xlsx", "download_path": "/dl"},
            "table_preview": {"title": "leads.xlsx", "columns": ["a"], "rows": [{"a": "1"}]},
        },
    ]
    conn.execute(
        """
        INSERT INTO messages (message_id, thread_id, role, content, tool_events_json, spoken_summary, model, created_at)
        VALUES ('m1', ?, 'assistant', 'Clean summary', ?, 'Clean summary', 'deepseek-flash', 100.0)
        """,
        (tid, json.dumps(legacy_events)),
    )
    conn.commit()
    conn.close()

    stream = rja._get_stream_payload(ws_dir, "op_test379", "rep@example.com")
    msgs = stream["generations"][0]["messages"]
    assert len(msgs) == 1
    tes = msgs[0]["tool_events"]
    assert len(tes) == 1
    assert tes[0]["tool"] == "export_lead_table"
    assert "table_preview" not in tes[0]
    assert tes[0]["export_file"]["filename"] == "leads.xlsx"
