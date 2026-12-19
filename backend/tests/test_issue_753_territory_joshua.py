"""Tests for Issue #753: Territory enforcement across JOSHUA SQL & search_leads."""
from __future__ import annotations

from pathlib import Path
import sqlite3
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main as _main  # noqa: F401
import routes_joshua_analyst as rja


def _seed_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "joshua.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE master_leads (
            business_name TEXT,
            address TEXT,
            city TEXT,
            county TEXT,
            zip TEXT,
            priority_class TEXT,
            lead_score INTEGER,
            conviction_score INTEGER,
            conviction_tier TEXT,
            signal_modules TEXT,
            muted TEXT DEFAULT '0',
            in_contract_territory INTEGER DEFAULT 1
        )
        """
    )
    conn.executemany(
        "INSERT INTO master_leads VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("Harbor Tacos", "400 Main St", "Safety Harbor", "Pinellas", "34695", "MULTI_HIT: DBPR+FIC", 25000, 82, "HIGH", "dbpr,fic", "0", 1),
            ("St Pete Diner", "100 Central Ave", "St Petersburg", "Pinellas", "33701", "MULTI_HIT: DBPR+FIC", 29000, 90, "HIGH", "dbpr,fic", "0", 0),
        ],
    )
    conn.commit()
    conn.close()
    return db_path


def test_joshua_raw_sql_cte_excludes_out_of_territory_and_blocks_main_bypass(tmp_path: Path):
    db_path = _seed_db(tmp_path)

    res = rja.execute_safe_joshua_sql(
        db_path,
        "SELECT business_name, zip FROM master_leads ORDER BY lead_score DESC LIMIT 10",
        raw_user_query=True,
    )
    assert res["ok"] is True
    names = [r["business_name"] for r in res["rows"]]
    assert names == ["Harbor Tacos"]
    assert "in_contract_territory" not in res["rows"][0]

    bypass = rja.execute_safe_joshua_sql(
        db_path,
        "SELECT business_name FROM main.master_leads LIMIT 5",
        raw_user_query=True,
    )
    assert bypass["ok"] is False
    assert "not permitted" in bypass["error"].lower()
