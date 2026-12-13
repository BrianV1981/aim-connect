"""TDD suite for aim-connect Issue #381 (companion to aim-ld#665):
1. Standard 15.0s RFC 8895 SSE proxy keepalive (`DEFAULT_SSE_HEARTBEAT_S == 15.0`).
2. Persistent `turns` table & decoupled background `_ActiveTurnRun` engine:
   - Emits `event: turn` (`turn_id`, `thread_id`, `status: 'running'`) + `X-Joshua-Turn-Id` header.
   - Survives immediate mobile HTTP client stream disconnect without cancelling turn execution,
     persisting the completed assistant reply & usage to `conversations.db`.
   - Exposes lightweight `GET /api/joshua/turns/{turn_id}` (`running` -> `completed` / `error`)
     and `active_turn` in `GET /api/joshua/bootstrap` without full-history polling.
3. Idempotent `turn_id` retries: re-submitting an existing `turn_id` does not duplicate user
   messages or double-charge monthly seat query quota.
4. Orphaned restart recovery & security isolation:
   - Stale `'running'` DB row without a live in-process runner transitions cleanly to `'error'`
     (never leaving clients polling forever after a service restart), while `ro: true` Admin
     Mirror tokens remain strictly non-mutating (`?mode=ro`).
   - Cross-tenant `GET /api/joshua/turns/{turn_id}` returns `HTTP 404`.
5. Bounded `_JOSHUA_IO_POOL` threadpool offloads synchronous SQLite/filesystem operations
   (`describe_workspace_data`, `/bootstrap`, `/stream`, turn persistence) off the asyncio loop.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi import HTTPException

import routes_joshua_analyst as rja


def _mint_test_analyst_token(
    *,
    secret: str,
    email: str = "rep@leaddeeds.com",
    operator_id: str = "op_11112222333344445555666677778888",
    quota_limit: int = 250,
    ro: bool = False,
) -> str:
    payload: dict[str, Any] = {
        "p": "ai-analyst",
        "purpose": "ai-analyst",
        "e": email,
        "sub": email,
        "email": email,
        "op": operator_id,
        "ql": quota_limit,
        "exp": int(time.time()) + 3600,
    }
    if ro:
        payload["ro"] = True
    body = (
        base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
        .decode("ascii")
        .rstrip("=")
    )
    sig = (
        base64.urlsafe_b64encode(
            hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
        )
        .decode("ascii")
        .rstrip("=")
    )
    return f"{body}.{sig}"


def _setup_workspace(
    tmp_path: Path,
    monkeypatch,
    operator_id: str = "op_11112222333344445555666677778888",
    email_map: dict[str, str] | None = None,
) -> tuple[Path, str]:
    secret = "test-gateway-signing-secret-381"
    monkeypatch.setenv("LEADDEED_DOWNLOAD_SIGNING_SECRET", secret)
    monkeypatch.setenv("AIM_JOSHUA_API_KEY", "sk-test-deepseek-381")
    monkeypatch.setenv("AIM_JOSHUA_HIDE_INTERNAL_TOOL_EVENTS", "true")
    monkeypatch.setattr(rja, "AGENT_WORKSPACES_DIR", str(tmp_path))
    mapping = dict(email_map or {"rep@leaddeeds.com": operator_id})
    monkeypatch.setattr(rja, "resolve_workspace_id_for_email", lambda em: mapping.get(em, operator_id))

    ws_dir = tmp_path / f"agent-{operator_id}"
    (ws_dir / "shared_database").mkdir(parents=True, exist_ok=True)
    (ws_dir / "exports").mkdir(parents=True, exist_ok=True)
    (ws_dir / ".env").write_text("LEADDEED_PIPELINE_TYPE=commercial\n", encoding="utf-8")

    db_path = ws_dir / "shared_database" / "joshua.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE master_leads (
            business_name TEXT,
            city TEXT,
            county TEXT,
            contact_phone TEXT,
            lead_score TEXT,
            muted TEXT
        )
        """
    )
    conn.execute(
        "INSERT INTO master_leads VALUES ('ACME SIGN CO', 'Tampa', 'Hillsborough', '813-555-0199', '34000', '0')"
    )
    conn.commit()
    conn.close()
    return ws_dir, secret


def test_381_default_sse_heartbeat_is_standard_15_seconds():
    assert rja.DEFAULT_SSE_HEARTBEAT_S == 15.0


def test_381_background_turn_survives_mobile_stream_disconnect_and_resolves_via_turn_endpoint(
    tmp_path: Path, monkeypatch
):
    operator_id = "op_11112222333344445555666677778888"
    ws_dir, secret = _setup_workspace(tmp_path, monkeypatch, operator_id=operator_id)
    token = _mint_test_analyst_token(secret=secret, operator_id=operator_id)

    llm_gate = asyncio.Event()

    async def _fake_openai_chat(client, *, base_url, api_key, model, messages, tools=None):
        # Round 1 calls an internal SQL tool + customer-visible export; Round 2 returns final answer
        has_tool_reply = any(m.get("role") == "tool" for m in messages)
        if not has_tool_reply:
            return {
                "choices": [
                    {
                        "message": {
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_sql_1",
                                    "function": {
                                        "name": "query_leads_sql",
                                        "arguments": json.dumps(
                                            {"query": "SELECT business_name, city FROM master_leads LIMIT 5"}
                                        ),
                                    },
                                }
                            ],
                        }
                    }
                ],
                "usage": {"prompt_tokens": 120, "completion_tokens": 25},
            }
        await llm_gate.wait()
        return {
            "choices": [
                {
                    "message": {
                        "content": "Top lead in Hillsborough is ACME SIGN CO.\n\n🔊 Top lead is Acme Sign Company in Tampa."
                    }
                }
            ],
            "usage": {"prompt_tokens": 180, "completion_tokens": 35},
        }

    monkeypatch.setattr(rja, "_call_openai_chat", _fake_openai_chat)

    async def _scenario():
        turn_id = "turn_mobile_drop_test_0001"
        req = rja.ChatTurnRequest(
            message="Find top Hillsborough leads",
            stream=True,
            turn_id=turn_id,
        )
        resp = await rja.joshua_chat_turn(req, authorization=f"Bearer {token}")
        assert resp.headers.get("X-Joshua-Turn-Id") == turn_id

        # Read ONLY the first SSE frame (`event: turn`), then abruptly close generator (mobile disconnect!)
        body_iter = resp.body_iterator
        first_chunk = await anext(body_iter)
        if isinstance(first_chunk, bytes):
            first_chunk = first_chunk.decode("utf-8")
        assert "event: turn" in first_chunk
        assert turn_id in first_chunk
        await body_iter.aclose()

        # While llm_gate is closed, GET /api/joshua/turns/{turn_id} and /bootstrap report running turn
        running_status = await rja.get_joshua_turn_status(turn_id, authorization=f"Bearer {token}")
        assert running_status["ok"] is True
        assert running_status["turn_id"] == turn_id
        assert running_status["status"] in ("running", "completed")

        boot = await rja.joshua_bootstrap(authorization=f"Bearer {token}")
        assert boot["active_turn"] is not None
        assert boot["active_turn"]["turn_id"] == turn_id

        # Release LLM completion even though client HTTP stream was already closed!
        llm_gate.set()

        final_turn: dict[str, Any] = {}
        for _ in range(40):
            final_turn = await rja.get_joshua_turn_status(turn_id, authorization=f"Bearer {token}")
            if final_turn["status"] == "completed":
                break
            await asyncio.sleep(0.03)

        assert final_turn["status"] == "completed"
        done_obj = final_turn["done"]
        assert isinstance(done_obj, dict)
        assert "ACME SIGN CO" in done_obj["content"]
        assert "Acme Sign Company" in done_obj["spoken_summary"]
        # Internal SQL query tool event must be hidden
        assert done_obj["tool_events"] == []
        assert done_obj["usage"]["query_count"] == 1

        # Idempotent retry with the SAME turn_id must NOT duplicate messages or increment quota to 2
        retry_resp = await rja.joshua_chat_turn(
            rja.ChatTurnRequest(message="Find top Hillsborough leads", stream=False, turn_id=turn_id),
            authorization=f"Bearer {token}",
        )
        assert "ACME SIGN CO" in retry_resp["content"]

        conn = rja._open_conversations_db(ws_dir)
        try:
            msg_rows = conn.execute("SELECT role, content FROM messages ORDER BY created_at ASC").fetchall()
            assert [r["role"] for r in msg_rows] == ["user", "assistant"]
            usage_row = conn.execute("SELECT query_count FROM seat_monthly_usage").fetchone()
            assert int(usage_row["query_count"]) == 1
        finally:
            conn.close()

    asyncio.run(_scenario())


def test_381_orphaned_turn_restart_detection_and_cross_tenant_and_mirror_ro_isolation(
    tmp_path: Path, monkeypatch
):
    op_a = "op_aaaa1111222233334444555566667777"
    op_b = "op_bbbb1111222233334444555566667777"
    email_map = {"a@leaddeeds.com": op_a, "b@leaddeeds.com": op_b}
    ws_a, secret = _setup_workspace(tmp_path, monkeypatch, operator_id=op_a, email_map=email_map)
    _setup_workspace(tmp_path, monkeypatch, operator_id=op_b, email_map=email_map)

    tok_a = _mint_test_analyst_token(secret=secret, email="a@leaddeeds.com", operator_id=op_a)
    tok_a_ro = _mint_test_analyst_token(secret=secret, email="a@leaddeeds.com", operator_id=op_a, ro=True)
    tok_b = _mint_test_analyst_token(secret=secret, email="b@leaddeeds.com", operator_id=op_b)

    orphan_id = "turn_orphaned_after_restart_01"
    now = time.time() - 45.0
    conn = rja._open_conversations_db(ws_a)
    try:
        active = rja._ensure_seat_generation_chain(conn, op_a, "a@leaddeeds.com", now=now)
        conn.execute(
            """
            INSERT INTO turns (
                turn_id, operator_id, seat_email, thread_id, gen_number,
                status, step_message, created_at, updated_at
            )
            VALUES (?, ?, 'a@leaddeeds.com', ?, 1, 'running', 'Analyzing...', ?, ?)
            """,
            (orphan_id, op_a, active["thread_id"], now, now),
        )
        conn.commit()
    finally:
        conn.close()

    async def _checks():
        # 1. Cross-tenant lookup must 404
        with pytest.raises(HTTPException) as exc_other:
            await rja.get_joshua_turn_status(orphan_id, authorization=f"Bearer {tok_b}")
        assert exc_other.value.status_code == 404

        # 2. Read-only Mirror token sees orphaned error cleanly WITHOUT mutating SQLite row
        ro_view = await rja.get_joshua_turn_status(orphan_id, authorization=f"Bearer {tok_a_ro}")
        assert ro_view["status"] == "error"
        assert "interrupted" in ro_view["error_message"].lower()

        conn_check = sqlite3.connect(f"file:{ws_a / 'conversations.db'}?mode=ro", uri=True)
        try:
            raw_status = conn_check.execute(
                "SELECT status FROM turns WHERE turn_id = ?", (orphan_id,)
            ).fetchone()[0]
            assert raw_status == "running"
        finally:
            conn_check.close()

        # 3. Normal writable subscriber lookup transitions orphaned DB row to 'error'
        rw_view = await rja.get_joshua_turn_status(orphan_id, authorization=f"Bearer {tok_a}")
        assert rw_view["status"] == "error"
        conn_check2 = sqlite3.connect(f"file:{ws_a / 'conversations.db'}?mode=ro", uri=True)
        try:
            raw_status2 = conn_check2.execute(
                "SELECT status FROM turns WHERE turn_id = ?", (orphan_id,)
            ).fetchone()[0]
            assert raw_status2 == "error"
        finally:
            conn_check2.close()

    asyncio.run(_checks())


def test_381_bounded_io_threadpool_offloads_describe_workspace_and_bootstrap(
    tmp_path: Path, monkeypatch
):
    operator_id = "op_cccc1111222233334444555566667777"
    ws_dir, secret = _setup_workspace(tmp_path, monkeypatch, operator_id=operator_id)
    token = _mint_test_analyst_token(secret=secret, operator_id=operator_id)

    offloaded_fns: list[str] = []
    orig_run_io = rja._run_joshua_io

    async def _spy_run_io(fn, *args, **kwargs):
        offloaded_fns.append(getattr(fn, "__name__", str(fn)))
        return await orig_run_io(fn, *args, **kwargs)

    monkeypatch.setattr(rja, "_run_joshua_io", _spy_run_io)

    async def _exercise():
        tool_json, _ = await rja.dispatch_joshua_tool(
            "describe_workspace_data",
            {},
            ws_dir=ws_dir,
            operator_id=operator_id,
            seat_email="rep@leaddeeds.com",
            raw_token=token,
        )
        parsed = json.loads(tool_json)
        assert parsed["tables"]["master_leads"]["row_count"] == 1

        boot = await rja.joshua_bootstrap(authorization=f"Bearer {token}")
        assert boot["ready"] is True

    asyncio.run(_exercise())
    assert len(offloaded_fns) >= 2
