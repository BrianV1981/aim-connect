import base64
import hashlib
import hmac
import json
import sqlite3
import time

from fastapi.testclient import TestClient

import main
import routes_joshua_analyst as rja
import ws_handler

TEST_SECRET = "b" * 64


def _mint_jwt(email: str, purpose: str = "ai-analyst", ttl: int = 600) -> str:
    payload = {"p": purpose, "e": email, "exp": int(time.time()) + ttl}
    b64 = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    sig = base64.urlsafe_b64encode(
        hmac.new(TEST_SECRET.encode(), b64.encode(), hashlib.sha256).digest()
    ).decode().rstrip("=")
    return f"{b64}.{sig}"


def _create_seed_joshua_db(db_path, rows: int = 120):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE master_leads (
            business_name TEXT,
            address TEXT,
            city TEXT,
            state TEXT,
            zip TEXT,
            muted TEXT
        )
        """
    )
    conn.executemany(
        "INSERT INTO master_leads VALUES (?, ?, ?, ?, ?, ?)",
        [(f"Biz {i}", f"{i} Main St", "Tampa", "FL", "33602", "1" if i % 10 == 0 else "0") for i in range(rows)],
    )
    conn.commit()
    conn.close()


def test_raw_recursive_cte_blocked_by_default_while_muted_with_cte_still_works(monkeypatch, tmp_path):
    """#370 (CONN-026): Deny SQLITE_RECURSIVE on raw_user_query=True while preserving plain WITH CTEs."""
    db_path = tmp_path / "joshua.db"
    _create_seed_joshua_db(db_path, rows=20)
    monkeypatch.delenv("AIM_JOSHUA_ALLOW_RECURSIVE_SQL", raising=False)

    # Normal query (which injects non-recursive WITH master_leads AS (...) for muted!='1') succeeds
    ok_res = rja.execute_safe_joshua_sql(
        db_path,
        "SELECT business_name, city FROM master_leads ORDER BY business_name LIMIT 5",
        raw_user_query=True,
    )
    assert ok_res["ok"] is True
    assert len(ok_res["rows"]) == 5

    # Raw recursive CTE must be denied by sqlite3 authorizer
    rec_res = rja.execute_safe_joshua_sql(
        db_path,
        "WITH RECURSIVE spin(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM spin WHERE x < 1000) SELECT COUNT(*) AS n FROM spin",
        raw_user_query=True,
    )
    assert rec_res["ok"] is False
    assert "not authorized" in rec_res["error"].lower() or "recursive" in rec_res["error"].lower()

    # Explicit opt-in environment override permits benign recursive CTE
    monkeypatch.setenv("AIM_JOSHUA_ALLOW_RECURSIVE_SQL", "true")
    opt_in_res = rja.execute_safe_joshua_sql(
        db_path,
        "WITH RECURSIVE seq(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM seq WHERE x < 5) SELECT x FROM seq",
        raw_user_query=True,
    )
    assert opt_in_res["ok"] is True
    assert len(opt_in_res["rows"]) == 5


def test_sqlite_progress_handler_aborts_runaway_cross_join_within_timeout(monkeypatch, tmp_path):
    """#370 (CONN-026): conn.set_progress_handler aborts heavy Cartesian joins at AIM_JOSHUA_SQL_TIMEOUT_MS."""
    db_path = tmp_path / "joshua.db"
    _create_seed_joshua_db(db_path, rows=160)
    monkeypatch.setenv("AIM_JOSHUA_SQL_TIMEOUT_MS", "25")

    t0 = time.monotonic()
    # 144^4 = 429,981,696 virtual join combinations aggregated before outer LIMIT
    res = rja.execute_safe_joshua_sql(
        db_path,
        "SELECT COUNT(*) AS total FROM master_leads a, master_leads b, master_leads c, master_leads d",
        raw_user_query=True,
    )
    elapsed_ms = (time.monotonic() - t0) * 1000.0

    assert res["ok"] is False
    assert res["error"] == "SQL query exceeded execution time limit."
    assert elapsed_ms < 1500.0


def test_export_endpoint_enforces_per_seat_rate_limit_and_bounded_exports_retention(monkeypatch, tmp_path):
    """#370 (CONN-026): POST /api/joshua/export throttles bursts (HTTP 429) and bounds exports/ file count & bytes."""
    monkeypatch.setenv("AIM_ENABLE_HOSTED_MODULES", "true")
    monkeypatch.setenv("AIM_GATEWAY_SIGNING_SECRET", TEST_SECRET)
    monkeypatch.setenv("AIM_JOSHUA_EXPORT_RATE_LIMIT_PER_MIN", "3")
    monkeypatch.setenv("AIM_JOSHUA_MAX_EXPORT_FILES", "2")
    monkeypatch.setenv("AIM_JOSHUA_MAX_EXPORT_BYTES", "200000")
    monkeypatch.setattr(rja, "AGENT_WORKSPACES_DIR", str(tmp_path))
    if hasattr(rja, "_analyst_export_timestamps"):
        rja._analyst_export_timestamps.clear()

    email = "exporter@example.org"
    ws_id = ws_handler.resolve_workspace_id_for_email(email)
    ws_dir = tmp_path / f"agent-{ws_id}"
    _create_seed_joshua_db(ws_dir / "shared_database" / "joshua.db", rows=15)

    tok = _mint_jwt(email)
    client = TestClient(main.app, client=("127.0.0.1", 55370))
    headers = {"Authorization": f"Bearer {tok}"}

    for idx in range(3):
        resp = client.post(
            "/api/joshua/export",
            headers=headers,
            json={
                "rows": [{"business_name": f"Company {idx}", "city": "Tampa"}],
                "filename_stem": f"batch_{idx}",
                "format": "csv",
            },
        )
        assert resp.status_code == 200, resp.text

    # Bounded exports/ file cap of 2 keeps at most 2 files in exports/
    export_files = list((ws_dir / "exports").glob("*.csv"))
    assert len(export_files) <= 2

    # 4th call inside the same 60s window MUST return HTTP 429
    throttled = client.post(
        "/api/joshua/export",
        headers=headers,
        json={
            "rows": [{"business_name": "Burst", "city": "Tampa"}],
            "filename_stem": "batch_4",
            "format": "csv",
        },
    )
    assert throttled.status_code == 429
