"""Regression tests for EGM v3 Phase 5 (LD-111) in aim-connect:
- P1-20: async tmux subprocesses in opencode_skills/ws_handler/routes_fleet (zero subprocess.run),
  async billing checks in routes_joshua_analyst/routes_agents, & per-seat turn lock across _prepare_turn_sync
- Pass 65 Adv #1: Mode B /ws JWT billing gate calls aenforce_subscriber_entitlement
- P1-23: WaaS/MFDV/Hospitality/Water-permit SAFE_MASTER_COLUMNS + water_crm_contacts.is_active + SQLITE_LIMIT_LENGTH
"""
from __future__ import annotations

import asyncio
import inspect
import json
import sqlite3
import sys
import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def test_p1_20_no_blocking_subprocess_run_in_routes_fleet_or_ws_paste():
    fleet_src = (BACKEND_DIR / "routes_fleet.py").read_text(encoding="utf-8")
    assert "subprocess.run(" not in fleet_src
    assert "create_subprocess_exec" in fleet_src

    ws_src = (BACKEND_DIR / "ws_handler.py").read_text(encoding="utf-8")
    assert "await ainspect_tmux_pane_context(session_name)" in ws_src
    assert "await asyncio.to_thread(opencode_max_part_ts, opencode_db_path)" in ws_src


def test_p1_20_ainspect_tmux_pane_context_uses_async_subprocess():
    import opencode_skills

    fake_proc = MagicMock()
    fake_proc.returncode = 0
    fake_proc.communicate = AsyncMock(return_value=(b"1\topencode\t/tmp/ws\t12345\n", b""))

    async def _run():
        with patch("asyncio.create_subprocess_exec", new=AsyncMock(return_value=fake_proc)) as mock_exec:
            with patch.object(opencode_skills, "get_linux_process_start_epoch", return_value=1700000000.0):
                vessel, cwd, start_ts = await opencode_skills.ainspect_tmux_pane_context("agent-test")
        assert mock_exec.await_count == 1
        assert vessel == "opencode"
        assert cwd == "/tmp/ws"
        assert start_ts == 1700000000.0

    asyncio.run(_run())


def test_pass65_adv2_async_seat_context_and_workspace_token_in_all_async_routes():
    rja_src = (BACKEND_DIR / "routes_joshua_analyst.py").read_text(encoding="utf-8")
    assert "async def _aresolve_seat_context(" in rja_src
    assert "await aenforce_subscriber_entitlement(" in rja_src
    # Only the sync helper definition itself should define `def _resolve_seat_context(`;
    # zero FastAPI route handlers may invoke sync `_resolve_seat_context(`.
    sync_calls = [
        ln for ln in rja_src.splitlines()
        if "_resolve_seat_context(" in ln and not ln.strip().startswith("def _resolve_seat_context(")
    ]
    assert sync_calls == [], f"Found sync _resolve_seat_context calls in routes_joshua_analyst.py: {sync_calls}"

    ra_src = (BACKEND_DIR / "routes_agents.py").read_text(encoding="utf-8")
    assert "async def _aworkspace_dir_from_token(" in ra_src
    ra_sync_calls = [
        ln for ln in ra_src.splitlines()
        if "_workspace_dir_from_token(" in ln and not ln.strip().startswith("def _workspace_dir_from_token(")
    ]
    assert ra_sync_calls == [], f"Found sync _workspace_dir_from_token calls in routes_agents.py: {ra_sync_calls}"


def test_pass65_adv1_ws_mode_b_billing_gate_wired():
    ws_src = (BACKEND_DIR / "ws_handler.py").read_text(encoding="utf-8")
    assert "await aenforce_subscriber_entitlement(jwt_operator_email, read_only=False)" in ws_src


def test_p1_20_seat_lock_held_across_prepare_turn_and_serializes_concurrent_retries(tmp_path: Path):
    import routes_joshua_analyst as rja
    from fastapi import HTTPException

    ws_dir = tmp_path / "agent-op_locktest"
    (ws_dir / "shared_database").mkdir(parents=True, exist_ok=True)

    # Set up minimal quota of 1 turn remaining so concurrent turns MUST NOT over-burn
    state_dir = ws_dir / "joshua_data"
    state_dir.mkdir(parents=True, exist_ok=True)

    prepare_concurrency = {"active": 0, "max_seen": 0, "calls": 0}
    orig_prepare_io = rja._run_joshua_io

    async def _instrumented_io(fn, *args, **kwargs):
        if getattr(fn, "__name__", "") == "_prepare_turn_sync":
            prepare_concurrency["active"] += 1
            prepare_concurrency["calls"] += 1
            prepare_concurrency["max_seen"] = max(
                prepare_concurrency["max_seen"], prepare_concurrency["active"]
            )
            try:
                await asyncio.sleep(0.05)
                return await orig_prepare_io(fn, *args, **kwargs)
            finally:
                prepare_concurrency["active"] -= 1
        return await orig_prepare_io(fn, *args, **kwargs)

    async def _fake_llm(*args, **kwargs):
        await asyncio.sleep(0.05)
        return {
            "choices": [{"message": {"role": "assistant", "content": "Done.\n\n🔊 Completed."}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20},
        }

    async def _run():
        req1 = rja.ChatTurnRequest(message="Turn 1", stream=False, turn_id="turn_same_retry_id_1234")
        req2 = rja.ChatTurnRequest(message="Turn 1", stream=False, turn_id="turn_same_retry_id_1234")
        with (
            patch.object(
                rja,
                "_aresolve_seat_context",
                new=AsyncMock(return_value=("pilot@example.com", "op_locktest", ws_dir, "tok")),
            ),
            patch.object(rja, "_extract_signed_quota_limit", return_value=250),
            patch.object(rja, "_resolve_llm_credentials", return_value=("k", "https://example.invalid/v1", "deepseek-chat", False)),
            patch.object(rja, "_call_openai_chat", new=AsyncMock(side_effect=_fake_llm)),
            patch.object(rja, "_run_joshua_io", side_effect=_instrumented_io),
        ):
            res1, res2 = await asyncio.gather(
                rja.joshua_chat_turn(req1, token="tok", authorization=None, x_joshua_byok_key=None),
                rja.joshua_chat_turn(req2, token="tok", authorization=None, x_joshua_byok_key=None),
            )
        assert prepare_concurrency["max_seen"] == 1
        assert prepare_concurrency["calls"] == 1, "Duplicate concurrent turn_id must replay without IntegrityError"
        assert res1.get("reply") or res1.get("assistant_message") or res1.get("turn_id")
        assert res2.get("reply") or res2.get("assistant_message") or res2.get("turn_id")

    asyncio.run(_run())


def test_p1_23_joshua_sql_vertical_columns_water_is_active_and_zeroblob_limit(tmp_path: Path):
    import joshua_sql

    db_path = tmp_path / "joshua.db"
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            """
            CREATE TABLE master_leads (
                business_name TEXT,
                waas_vertical TEXT,
                has_website INTEGER,
                mfdv_segment TEXT,
                is_commissary_hub INTEGER,
                hospitality_venue_type TEXT,
                permit_id TEXT,
                facility_id TEXT,
                key_date TEXT,
                muted TEXT DEFAULT '0',
                in_contract_territory TEXT DEFAULT '1'
            )
            """
        )
        conn.execute(
            "INSERT INTO master_leads VALUES ('Demo Bistro', 'FOOD_BEV', 0, 'TRUCK', 0, 'RESTAURANT', 'WP-101', 'FAC-7', '2026-12-20', '0', '1')"
        )
        conn.execute(
            """
            CREATE TABLE water_crm_organizations (
                org_id TEXT, org_name TEXT, active_permits_json TEXT
            )
            """
        )
        conn.execute("INSERT INTO water_crm_organizations VALUES ('org1', 'Sample Utility', '[\"WUP-1\"]')")
        conn.execute(
            """
            CREATE TABLE water_crm_contacts (
                org_id TEXT, full_name TEXT, contact_key TEXT, is_active INTEGER
            )
            """
        )
        conn.execute("INSERT INTO water_crm_contacts VALUES ('org1', 'Alex Rivera', 'ck1', 1)")
        conn.commit()
    finally:
        conn.close()

    res = joshua_sql.execute_safe_joshua_sql(
        db_path,
        "SELECT business_name, waas_vertical, has_website, mfdv_segment, is_commissary_hub, hospitality_venue_type, permit_id, facility_id, key_date FROM master_leads LIMIT 5",
        raw_user_query=True,
    )
    assert res["ok"] is True
    assert len(res["rows"]) == 1
    row = res["rows"][0]
    assert row["waas_vertical"] == "FOOD_BEV"
    assert row["mfdv_segment"] == "TRUCK"
    assert row["hospitality_venue_type"] == "RESTAURANT"
    assert row["permit_id"] == "WP-101"
    assert row["key_date"] == "2026-12-20"

    c_res = joshua_sql.execute_safe_joshua_sql(
        db_path,
        "SELECT full_name, contact_key, is_active FROM water_crm_contacts WHERE is_active = 1 LIMIT 5",
        raw_user_query=True,
    )
    assert c_res["ok"] is True
    assert c_res["rows"][0]["is_active"] == 1

    o_res = joshua_sql.execute_safe_joshua_sql(
        db_path,
        "SELECT org_name, active_permits_json FROM water_crm_organizations LIMIT 5",
        raw_user_query=True,
    )
    assert o_res["ok"] is True
    assert "WUP-1" in o_res["rows"][0]["active_permits_json"]

    # zeroblob OOM DoS blocked by SQLITE_LIMIT_LENGTH (2_000_000)
    if hasattr(sqlite3, "SQLITE_LIMIT_LENGTH"):
        oom_res = joshua_sql.execute_safe_joshua_sql(
            db_path,
            "SELECT zeroblob(10000000) AS blob_oom FROM master_leads LIMIT 1",
            raw_user_query=True,
        )
        assert oom_res["ok"] is False
