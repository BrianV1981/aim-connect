import asyncio
import base64
import hashlib
import hmac
import json
import sqlite3
import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

import main
import routes_api
import routes_joshua_analyst as rja
import sandbox_smtp
import tickets_bridge


TEST_SECRET = "aim-connect-353-gateway-secret-not-prod"


def _mint_jwt(email: str, purpose: str | None = "ai-analyst", secret: str = TEST_SECRET) -> str:
    payload: dict = {"e": email, "exp": int(time.time()) + 3600}
    if purpose is not None:
        payload["p"] = purpose
    body = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii").rstrip("=")
    sig = base64.urlsafe_b64encode(hmac.new(secret.encode("utf-8"), body.encode("utf-8"), hashlib.sha256).digest()).decode("ascii").rstrip("=")
    return f"{body}.{sig}"


def test_api_v1_leads_enforces_safe_columns_mute_exclusion_purpose_and_metering(monkeypatch, tmp_path):
    """#353: GET /api/v1/leads enforces SAFE_MASTER_COLUMNS, muted!='1', JWT 'p' purpose claim, and monthly quota."""
    monkeypatch.setenv("AIM_ENABLE_HOSTED_MODULES", "true")
    monkeypatch.setenv("AIM_GATEWAY_SIGNING_SECRET", TEST_SECRET)
    monkeypatch.setenv("AIM_JOSHUA_MONTHLY_QUERY_LIMIT", "2")
    monkeypatch.setattr(routes_api, "AGENT_WORKSPACES_DIR", str(tmp_path))

    ws_id = rja.resolve_workspace_id_for_email("alice@example.org")
    db_dir = tmp_path / f"agent-{ws_id}" / "shared_database"
    db_dir.mkdir(parents=True)
    db_path = db_dir / "joshua.db"

    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE master_leads (
            business_name TEXT,
            address TEXT,
            city TEXT,
            priority_class TEXT,
            date_discovered TEXT,
            muted TEXT,
            pf_target_acquired INTEGER,
            operator_email TEXT
        )
        """
    )
    conn.executemany(
        "INSERT INTO master_leads VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("Visible Bistro", "100 Main St", "Miami", "HOT", "2026-12-01", "0", 1, "secret_op@internal"),
            ("Muted Commissary", "200 Hide Rd", "Miami", "HOT", "2026-12-01", "1", 1, "secret_op@internal"),
        ],
    )
    conn.commit()
    conn.close()

    client = TestClient(main.app, client=("127.0.0.1", 55300))

    # 1. Missing or wrong JWT purpose claim rejected on /api/v1/leads
    no_purpose_tok = _mint_jwt("alice@example.org", purpose=None)
    assert client.get("/api/v1/leads", headers={"Authorization": f"Bearer {no_purpose_tok}"}).status_code == 401

    wrong_purpose_tok = _mint_jwt("alice@example.org", purpose="sandbox-email-relay")
    assert client.get("/api/v1/leads", headers={"Authorization": f"Bearer {wrong_purpose_tok}"}).status_code == 401

    # 2. Valid purpose returns ONLY unmuted rows and ONLY SAFE_MASTER_COLUMNS (no muted, pf_*, operator_email)
    valid_tok = _mint_jwt("alice@example.org", purpose="ai-database")
    r1 = client.get("/api/v1/leads", headers={"Authorization": f"Bearer {valid_tok}"})
    assert r1.status_code == 200, r1.text
    rows = r1.json()["data"]
    assert len(rows) == 1
    assert rows[0]["business_name"] == "Visible Bistro"
    for hidden_col in ("muted", "pf_target_acquired", "operator_email"):
        assert hidden_col not in rows[0], f"Internal column {hidden_col} leaked!"

    # 3. Monthly query metering enforced (limit=2 -> 2nd call ok, 3rd call 429)
    assert client.get("/api/v1/leads", headers={"Authorization": f"Bearer {valid_tok}"}).status_code == 200
    assert client.get("/api/v1/leads", headers={"Authorization": f"Bearer {valid_tok}"}).status_code == 429


def test_execute_safe_joshua_sql_blocks_main_schema_cte_bypass(tmp_path):
    """#353: Queries referencing main.master_leads or temp.* cannot bypass the muted='1' exclusion CTE."""
    db_path = tmp_path / "joshua.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE master_leads (business_name TEXT, muted TEXT)")
    conn.executemany(
        "INSERT INTO master_leads VALUES (?, ?)",
        [("Active Co", "0"), ("Muted Hub", "1")],
    )
    conn.commit()
    conn.close()

    res_normal = rja.execute_safe_joshua_sql(db_path, "SELECT business_name FROM master_leads")
    assert res_normal["ok"] is True
    assert [r["business_name"] for r in res_normal["rows"]] == ["Active Co"]

    for bypass_sql in (
        "SELECT business_name FROM main.master_leads",
        'SELECT business_name FROM "main"."master_leads"',
        "SELECT business_name FROM temp.master_leads",
    ):
        res_bypass = rja.execute_safe_joshua_sql(db_path, bypass_sql)
        assert res_bypass["ok"] is False
        assert res_bypass["rows"] == []


def test_tickets_bridge_uses_exact_eq_instead_of_ilike_wildcard():
    """#353: tickets_bridge must query PostgREST with exact `eq.<lowercase_email>` so `_` / `%` wildcards never match other seats."""
    fake_resp = MagicMock()
    fake_resp.json.return_value = []
    fake_resp.raise_for_status = MagicMock()

    async def _check():
        with patch("tickets_bridge._rest_request", new_callable=AsyncMock, return_value=fake_resp) as m_rest:
            await tickets_bridge.list_tickets("A_ice@Example.com")
            params = m_rest.call_args.kwargs["params"]
            assert params["submitter_email"] == "eq.a_ice@example.com"
            assert not params["submitter_email"].startswith("ilike.")

    asyncio.run(_check())


def test_sandbox_relay_tokens_enforce_ttl_expiry_and_workspace_binding(monkeypatch):
    """#353: sandbox_smtp relay tokens carry exp + optional workspace_id binding and fail closed when expired or mismatched."""
    with patch("sandbox_smtp.time.time", return_value=1000.0):
        tok = sandbox_smtp.mint_sandbox_relay_token(
            "alice@example.org",
            TEST_SECRET,
            workspace_id="op_alice_1",
            ttl_s=300,
        )
    with patch("sandbox_smtp.time.time", return_value=1100.0):
        assert sandbox_smtp.verify_sandbox_relay_token(tok, TEST_SECRET, expected_workspace_id="op_alice_1") == "alice@example.org"
        # Mismatched workspace_id rejected
        assert sandbox_smtp.verify_sandbox_relay_token(tok, TEST_SECRET, expected_workspace_id="op_bob_2") is None
    # Expired token rejected
    with patch("sandbox_smtp.time.time", return_value=1305.0):
        assert sandbox_smtp.verify_sandbox_relay_token(tok, TEST_SECRET, expected_workspace_id="op_alice_1") is None

    # Seat turn lock returns the same asyncio.Lock per operator_id and distinct locks across seats
    lock_a1 = rja._get_seat_turn_lock("op_alice")
    lock_a2 = rja._get_seat_turn_lock("op_alice")
    lock_b = rja._get_seat_turn_lock("op_bob")
    assert lock_a1 is lock_a2
    assert lock_a1 is not lock_b
