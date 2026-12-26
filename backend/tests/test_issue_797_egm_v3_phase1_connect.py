"""TDD regression suite for EGM Audit v3 Phase 1 (Issue #797 / LD-107) in aim-connect."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import sqlite3
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import joshua_exports
import joshua_sql
import main
import routes_agents
import routes_files
import routes_joshua_analyst as rja
import ws_handler


def _mint_gw_jwt(
    secret: str,
    email: str,
    *,
    purpose: str = "ai-database",
    ttl: int = 86400 * 365,
    read_only: bool = False,
) -> str:
    payload: dict[str, object] = {
        "p": purpose,
        "e": email,
        "exp": int(time.time()) + ttl,
    }
    if read_only:
        payload["ro"] = True
    body = (
        base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8"))
        .decode("utf-8")
        .rstrip("=")
    )
    sig = (
        base64.urlsafe_b64encode(
            hmac.new(secret.encode("utf-8"), body.encode("utf-8"), hashlib.sha256).digest()
        )
        .decode("utf-8")
        .rstrip("=")
    )
    return f"{body}.{sig}"


def _seed_operator_workspace(ws_root: Path, op_id: str, email: str) -> Path:
    ws_dir = ws_root / f"agent-{op_id}"
    (ws_dir / "shared_database").mkdir(parents=True, exist_ok=True)
    (ws_dir / "exports").mkdir(parents=True, exist_ok=True)
    (ws_dir / ".env").write_text(f"OPERATOR_EMAIL={email}\n", encoding="utf-8")
    (ws_dir / "exports" / "sample.csv").write_text("business_name\nAllowed Cafe\n", encoding="utf-8")
    db_path = ws_dir / "shared_database" / "joshua.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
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
            contact_email TEXT,
            muted TEXT,
            in_contract_territory TEXT,
            matched_pattern TEXT,
            date_discovered TEXT
        )
        """
    )
    conn.executemany(
        "INSERT INTO master_leads VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                "Allowed Cafe",
                "100 Main St",
                "Safety Harbor",
                "FL",
                "34695",
                "Pinellas",
                "Jane Owner",
                "727-555-0100",
                "jane@allowed.example",
                "0",
                "1",
                "INTERNAL_SECRET",
                "2026-12-26",
            ),
            (
                "Muted Residential",
                "200 Home Ln",
                "Safety Harbor",
                "FL",
                "34695",
                "Pinellas",
                "John Home",
                "727-555-0101",
                "",
                "1",
                "1",
                "INTERNAL_SECRET",
                "2026-12-26",
            ),
            (
                "Unpaid Neighboring Zip",
                "300 Central Ave",
                "St Petersburg",
                "FL",
                "33701",
                "Pinellas",
                "Bob Neighbor",
                "727-555-0102",
                "",
                "0",
                "0",
                "INTERNAL_SECRET",
                "2026-12-26",
            ),
        ],
    )
    conn.execute("CREATE TABLE daily_dossiers (date TEXT, emailed INTEGER, markdown_content TEXT)")
    conn.execute("INSERT INTO daily_dossiers VALUES ('2026-12-26', 0, '# Brief')")
    conn.commit()
    conn.close()
    return ws_dir


def test_p0_04_joshua_sql_comment_lexer_and_temp_view_authorizer(tmp_path: Path) -> None:
    ws_dir = _seed_operator_workspace(tmp_path, "op_test797", "pilot@example.com")
    db_path = ws_dir / "shared_database" / "joshua.db"

    # 1. Comment-injected, single-quoted schema, and CTE shadow bypass vectors MUST fail closed (incl. Pass 65)
    bypasses = [
        "SELECT business_name FROM main/**/.master_leads",
        "SELECT business_name FROM main--x\n.master_leads",
        'SELECT business_name FROM "main"/*x*/."master_leads"',
        "SELECT business_name FROM 'main'.master_leads",
        "SELECT business_name FROM 'temp'.master_leads",
        "SELECT business_name FROM [main]/**/.[master_leads]",
        "SELECT business_name FROM `main`--x\n.`master_leads`",
        "WITH sneaky AS (SELECT * FROM main/**/.master_leads) SELECT business_name FROM sneaky",
        "WITH master_leads AS (SELECT * FROM 'main'.master_leads) SELECT * FROM master_leads",
        "WITH master_leads AS (SELECT * FROM main.master_leads) SELECT * FROM master_leads",
        "SELECT business_name FROM master_leads /* unterminated",
    ]
    for q in bypasses:
        res = joshua_sql.execute_safe_joshua_sql(db_path, q, raw_user_query=True)
        assert res["ok"] is False, f"Bypass succeeded unexpectedly: {q} -> {res}"

    # Legitimate user CTEs and self-joins over filtered master_leads MUST succeed with hidden rows excluded
    cte_ok = joshua_sql.execute_safe_joshua_sql(
        db_path,
        "WITH top_leads AS (SELECT business_name FROM master_leads) SELECT business_name FROM top_leads",
        raw_user_query=True,
    )
    assert cte_ok["ok"] is True
    assert [r["business_name"] for r in cte_ok["rows"]] == ["Allowed Cafe"]

    # 2. Aliasing internal columns must NOT expose hidden rows or internal values
    alias_res = joshua_sql.execute_safe_joshua_sql(
        db_path,
        "SELECT business_name, in_contract_territory AS t, matched_pattern AS p FROM master_leads",
        raw_user_query=True,
    )
    assert alias_res["ok"] is True
    assert len(alias_res["rows"]) == 1
    assert alias_res["rows"][0]["business_name"] == "Allowed Cafe"
    assert alias_res["rows"][0]["t"] is None
    assert alias_res["rows"][0]["p"] is None

    # 3. `-- master_leads` comment on daily_dossiers query must NOT leak `emailed`
    dos_res = joshua_sql.execute_safe_joshua_sql(
        db_path,
        "SELECT date, emailed, markdown_content FROM daily_dossiers -- master_leads",
        raw_user_query=True,
    )
    assert dos_res["ok"] is True
    assert len(dos_res["rows"]) == 1
    assert "emailed" not in dos_res["rows"][0]


def test_p0_01_layer2_billing_tos_legacy_and_export_metering_across_aim_connect(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import subscriber_billing_guard as sbg

    assert sbg.DEFAULT_ADMIN_EMAILS == frozenset()
    monkeypatch.setenv("AIM_ADMIN_CLI_EMAILS", "ops-admin@example.com")
    assert sbg.evaluate_billing_row("ops-admin@example.com", {"billing_status": "PAUSED"})["has_active_data_access"] is True

    gw_secret = "test-gw-secret-issue-797-connect-123456"
    ws_root = tmp_path / "workspaces"
    ws_root.mkdir()

    monkeypatch.setenv("AIM_ENABLE_HOSTED_MODULES", "true")
    monkeypatch.setenv("AIM_GATEWAY_SIGNING_SECRET", gw_secret)
    monkeypatch.setenv("LEADDEED_DOWNLOAD_SIGNING_SECRET", gw_secret)
    monkeypatch.setattr(main, "AGENT_WORKSPACES_DIR", str(ws_root))
    monkeypatch.setattr(rja, "AGENT_WORKSPACES_DIR", str(ws_root))
    monkeypatch.setattr(routes_agents, "AGENT_WORKSPACES_DIR", str(ws_root))
    import routes_api

    monkeypatch.setattr(routes_api, "AGENT_WORKSPACES_DIR", str(ws_root))
    main._ensure_hosted_routers_mounted()

    _seed_operator_workspace(ws_root, "expired_example_com", "expired@example.com")
    _seed_operator_workspace(ws_root, "notos_example_com", "notos@example.com")
    _seed_operator_workspace(ws_root, "active_example_com", "active@example.com")

    exp_tok = _mint_gw_jwt(gw_secret, "expired@example.com", purpose="ai-database")
    notos_tok = _mint_gw_jwt(gw_secret, "notos@example.com", purpose="ai-database")
    active_tok = _mint_gw_jwt(gw_secret, "active@example.com", purpose="ai-database")
    ro_tok = _mint_gw_jwt(gw_secret, "expired@example.com", purpose="ai-analyst", read_only=True)

    # 1. Missing SUPABASE_URL without test mock MUST fail closed (503)
    sbg.clear_billing_cache()
    monkeypatch.setattr(sbg, "_DEFAULT_ROW_FETCHER", None)
    monkeypatch.setenv("SUPABASE_URL", "")
    monkeypatch.setenv("NEXT_PUBLIC_SUPABASE_URL", "")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "")
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "")

    client = TestClient(main.app)
    r_503 = client.get("/api/v1/leads", headers={"Authorization": f"Bearer {active_tok}"})
    assert r_503.status_code == 503

    # 2. Configure mock billing rows: expired pilot -> 402 across /api/v1/leads, /api/joshua/*, /download/*, /history/*
    mock_data = {
        "expired@example.com": {
            "row": {
                "email": "expired@example.com",
                "billing_status": "PILOT_FREE",
                "pilot_started_at": "2026-01-01T00:00:00Z",
                "pilot_expires_at": "2026-01-31T00:00:00Z",
            },
            "tos_accepted": True,
        },
        "notos@example.com": {
            "row": {"email": "notos@example.com", "billing_status": "ACTIVE"},
            "tos_accepted": False,
        },
        "active@example.com": {
            "row": {"email": "active@example.com", "billing_status": "ACTIVE"},
            "tos_accepted": True,
        },
    }
    monkeypatch.setattr(sbg, "_DEFAULT_ROW_FETCHER", lambda em: mock_data.get(em))
    sbg.clear_billing_cache()

    assert client.get("/api/v1/leads", headers={"Authorization": f"Bearer {exp_tok}"}).status_code == 402
    assert client.get("/api/joshua/bootstrap", headers={"Authorization": f"Bearer {exp_tok}"}).status_code == 402
    assert client.get(f"/download/agent-expired_example_com?filepath=exports/sample.csv&token={exp_tok}").status_code == 402
    assert client.get(f"/history/agent-expired_example_com?token={exp_tok}").status_code == 402

    # Missing ToS -> 403
    assert client.get("/api/v1/leads", headers={"Authorization": f"Bearer {notos_tok}"}).status_code == 403
    assert client.get("/api/joshua/bootstrap", headers={"Authorization": f"Bearer {notos_tok}"}).status_code == 403

    # Read-Safe Admin Mirror (`ro=True`) can inspect paused/expired seat read-only without spawning WAL sidecars (S17-10)
    r_ro = client.get("/api/joshua/bootstrap", headers={"Authorization": f"Bearer {ro_tok}"})
    assert r_ro.status_code == 200
    assert not (ws_root / "agent-expired_example_com" / "conversations.db").exists()

    # Seed a rollback-mode conversations.db and verify `ro=True` reads history without creating -wal/-shm sidecars
    conv_db = ws_root / "agent-expired_example_com" / "conversations.db"
    wconn = rja._open_conversations_db(ws_root / "agent-expired_example_com")
    wconn.execute("PRAGMA journal_mode=DELETE")
    wconn.close()
    for suf in ("-wal", "-shm"):
        Path(f"{conv_db}{suf}").unlink(missing_ok=True)
    r_hist_ro = client.get("/api/joshua/history", headers={"Authorization": f"Bearer {ro_tok}"})
    assert r_hist_ro.status_code == 200
    assert not Path(f"{conv_db}-wal").exists()
    assert not Path(f"{conv_db}-shm").exists()

    # Active 365d token succeeds AND POST /api/joshua/export with sql_query meters monthly quota
    r_exp = client.post(
        "/api/joshua/export",
        headers={"Authorization": f"Bearer {active_tok}"},
        json={
            "filename_stem": "metered_test",
            "format": "csv",
            "sql_query": 'SELECT business_name AS "=CMD()" FROM master_leads',
        },
    )
    assert r_exp.status_code == 200
    usage = rja.get_seat_usage(ws_root / "agent-active_example_com", "active_example_com", "active@example.com")
    assert usage["query_count"] == 1

    # S17-07: CSV header formula injection MUST be neutralized
    rel_csv = r_exp.json()["export_file"]["relative_path"]
    csv_text = (ws_root / "agent-active_example_com" / rel_csv).read_text(encoding="utf-8")
    first_line = csv_text.splitlines()[0]
    assert not first_line.startswith("=CMD"), f"Unneutralized formula header: {first_line}"
    assert "'=CMD()" in first_line


def test_p0_05_bwrap_ro_shared_database_scoped_gemini_and_tmpfs_masks(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_home = tmp_path / "home"
    (fake_home / ".gemini" / "antigravity-cli" / "bin").mkdir(parents=True)
    (fake_home / ".gemini" / "secret_host_note.txt").write_text("TOP_SECRET", encoding="utf-8")
    ext_connect_root = tmp_path / "opt_aim_connect"
    ext_auth_dir = tmp_path / "var_aim_auth"
    ext_workspaces = tmp_path / "srv_workspaces"
    ext_connect_root.mkdir()
    ext_auth_dir.mkdir()
    seat_dir = ext_workspaces / "agent-op_1"
    for sub in ("shared_database", "brain/.system_generated/logs", "brain/.system_generated/crashes", "brain/.system_generated/implicit", "conversations", "opencode_data", "grok_data"):
        (seat_dir / sub).mkdir(parents=True, exist_ok=True)
    (seat_dir / ".env").write_text("OPERATOR_EMAIL=pilot@example.com\n", encoding="utf-8")

    monkeypatch.setattr(ws_handler, "AIM_CONNECT_ROOT", str(ext_connect_root))
    monkeypatch.setattr(ws_handler, "AGENT_WORKSPACES_DIR", str(ext_workspaces))
    monkeypatch.setattr(main, "AUTH_STATE_DIR", str(ext_auth_dir))

    for harness in ("opencode", "grok", "admin-cli"):
        argv = ws_handler.build_public_sandbox_bwrap_argv(
            harness=harness,
            home_dir=str(fake_home),
            workspace_dir=str(seat_dir),
            shared_data_dir=str(seat_dir / "shared_database"),
            agent_brain_dir=str(seat_dir / "brain"),
            agent_conv_dir=str(seat_dir / "conversations"),
            smtp_setenv_args=[],
        )
        # 1. shared_database MUST be mounted --ro-bind (never RW --bind)
        found_ro_shared = False
        for idx in range(len(argv) - 2):
            if argv[idx] in ("--bind", "--ro-bind", "--ro-bind-try"):
                if argv[idx + 2] == f"{seat_dir}/shared_database":
                    assert argv[idx] == "--ro-bind", f"{harness} mounted shared_database with {argv[idx]}!"
                    found_ro_shared = True
                # 2. Full ~/.gemini MUST NOT be mounted with --bind / --ro-bind / --ro-bind-try
                assert argv[idx + 1] != str(fake_home / ".gemini"), f"{harness} exposed full ~/.gemini!"
        assert found_ro_shared, f"{harness} did not mount shared_database!"

        # 3. AIM_CONNECT_ROOT and AUTH_STATE_DIR outside $HOME MUST be masked with --tmpfs
        tmpfs_targets = [argv[i + 1] for i in range(len(argv) - 1) if argv[i] == "--tmpfs"]
        assert str(ext_connect_root) in tmpfs_targets
        assert str(ext_auth_dir) in tmpfs_targets


def test_s17_08_and_s17_09_file_view_scope_byte_range_and_inbound_authserv(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # S17-08a: Relative target_path in _verify_admin_file_view_ticket must resolve against DEFAULT_WORKSPACE, not CWD
    ws_default = tmp_path / "default_ws"
    ws_default.mkdir()
    (ws_default / "notes.txt").write_text("hello", encoding="utf-8")
    other_cwd = tmp_path / "other_cwd"
    other_cwd.mkdir()
    (other_cwd / "notes.txt").write_text("wrong", encoding="utf-8")

    monkeypatch.setattr(routes_files, "DEFAULT_WORKSPACE", str(ws_default))
    vt = routes_files.mint_admin_file_view_ticket(str(ws_default))
    old_cwd = os.getcwd()
    try:
        os.chdir(str(other_cwd))
        verified = routes_files._verify_admin_file_view_ticket(vt, "notes.txt")
        assert verified["p"] == "admin-file-view"
    finally:
        os.chdir(old_cwd)

    # S17-09: Untrusted raw headers["authentication-results"] must NOT be accepted when top-level Worker field is absent
    extracted = rja._extract_verified_authentication_results(
        payload={"headers": {"authentication-results": "attacker.invalid; dmarc=pass header.from=corp.example"}},
        headers={"authentication-results": "attacker.invalid; dmarc=pass header.from=corp.example"},
    )
    assert extracted == ""
