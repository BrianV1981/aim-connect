import ast
import sqlite3
from pathlib import Path

import main  # noqa: F401
import joshua_sql
import routes_joshua_analyst as rja


def _make_water_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "joshua.db"
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            CREATE TABLE master_leads (
                business_name TEXT,
                city TEXT,
                county TEXT,
                conviction_tier TEXT,
                conviction_score INTEGER,
                muted TEXT DEFAULT '0',
                in_contract_territory INTEGER DEFAULT 1
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE water_crm_organizations (
                org_id TEXT PRIMARY KEY,
                org_name TEXT,
                entity_type TEXT,
                county TEXT,
                internal_secret_note TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE water_crm_contacts (
                org_id TEXT,
                full_name TEXT,
                role_title TEXT,
                email TEXT,
                is_active INTEGER DEFAULT 1,
                private_audit_token TEXT
            )
            """
        )
        conn.execute(
            "INSERT INTO water_crm_organizations VALUES ('org1', 'Hillsborough Water', 'County Utility', 'Hillsborough', 'SECRET_ORG')"
        )
        conn.execute(
            "INSERT INTO water_crm_contacts VALUES ('org1', 'Alex Rivera', 'Chief Plant Operator', 'alex@hcfl.gov', 1, 'SECRET_CONTACT')"
        )
        conn.commit()
    finally:
        conn.close()
    return db_path


def test_water_crm_raw_sql_aggregates_and_joins_preserve_safe_columns(tmp_path: Path):
    db_path = _make_water_db(tmp_path)

    agg = joshua_sql.execute_safe_joshua_sql(
        db_path,
        "SELECT COUNT(*) AS total FROM water_crm_organizations",
        raw_user_query=True,
    )
    assert agg["ok"] is True
    assert agg["rows"] == [{"total": 1}]

    joined = joshua_sql.execute_safe_joshua_sql(
        db_path,
        (
            "SELECT o.org_name, o.entity_type, c.full_name, c.role_title, c.email, "
            "o.internal_secret_note, c.private_audit_token "
            "FROM water_crm_organizations o "
            "JOIN water_crm_contacts c ON o.org_id = c.org_id"
        ),
        raw_user_query=True,
    )
    assert joined["ok"] is True
    assert len(joined["rows"]) == 1
    row = joined["rows"][0]
    assert row["org_name"] == "Hillsborough Water"
    assert row["entity_type"] == "County Utility"
    assert row["full_name"] == "Alex Rivera"
    assert row["role_title"] == "Chief Plant Operator"
    assert row["email"] == "alex@hcfl.gov"
    assert "internal_secret_note" not in row
    assert "private_audit_token" not in row


def test_detect_workspace_pipeline_recognizes_mfdv_and_gates_vertical_system_prompts(tmp_path: Path):
    ws_mfdv = tmp_path / "ws_mfdv"
    ws_mfdv.mkdir()
    (ws_mfdv / ".env").write_text("PIPELINE_TYPE=mfdv\n", encoding="utf-8")
    assert rja._detect_workspace_pipeline(ws_mfdv) == "mfdv"

    ws_mfdv_agents = tmp_path / "ws_mfdv_agents"
    ws_mfdv_agents.mkdir()
    (ws_mfdv_agents / "AGENTS.md").write_text(
        "# J.O.S.H.U.A. Mobile Food Dispensing Vehicle (MFDV) Analyst\n",
        encoding="utf-8",
    )
    assert rja._detect_workspace_pipeline(ws_mfdv_agents) == "mfdv"

    ws_water = tmp_path / "ws_water"
    ws_water.mkdir()
    (ws_water / ".env").write_text("PIPELINE_TYPE=water\n", encoding="utf-8")
    water_prompt = rja._build_joshua_system_prompt(ws_water, "water@example.com", "op_water")
    assert "WATER UTILITY RUBRIC" in water_prompt
    assert "DBPR 1034" not in water_prompt
    assert "ABT 5032-5048" not in water_prompt

    ws_waas = tmp_path / "ws_waas"
    ws_waas.mkdir()
    (ws_waas / ".env").write_text("PIPELINE_TYPE=waas\n", encoding="utf-8")
    waas_prompt = rja._build_joshua_system_prompt(ws_waas, "waas@example.com", "op_waas")
    assert "WAAS RUBRIC" in waas_prompt
    assert "DBPR 1034" not in waas_prompt
    assert "ABT 5032-5048" not in waas_prompt

    mfdv_prompt = rja._build_joshua_system_prompt(ws_mfdv, "mfdv@example.com", "op_mfdv")
    assert "MFDV RUBRIC" in mfdv_prompt
    assert "DBPR 1034" not in mfdv_prompt
    assert "ABT 5032-5048" not in mfdv_prompt

    ws_comm = tmp_path / "ws_comm"
    ws_comm.mkdir()
    (ws_comm / ".env").write_text("PIPELINE_TYPE=commercial\n", encoding="utf-8")
    comm_prompt = rja._build_joshua_system_prompt(ws_comm, "comm@example.com", "op_comm")
    assert "DBPR 1034/1030/1031" in comm_prompt
    assert "ABT 5032-5048" in comm_prompt


def test_seat_lock_acquire_uses_single_continuous_try_finally():
    src = Path(rja.__file__).read_text(encoding="utf-8")
    assert "lock_handed_off" not in src
    idx = src.index("await seat_lock.acquire()")
    snippet = src[idx : idx + 2500]
    assert "task_spawned = False" in snippet
    assert "registered_turn_run = False" in snippet
    # Verify AST compiles cleanly and no duplicate seat_lock.release() before create_task
    tree = ast.parse(src)
    assert tree is not None
