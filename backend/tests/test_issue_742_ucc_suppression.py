"""Issue #742: JOSHUA search_leads defaults exclude UCC-only financing rows + Rep Profile toggle."""
from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path

import main  # noqa: F401 - load FastAPI app before route module (matches CI collection order)
import routes_joshua_analyst as rja


def _make_ws(tmp_path: Path, *, profile_flag=None) -> Path:
    ws = tmp_path / "agent-op_742"
    (ws / "shared_database").mkdir(parents=True)
    profile = {
        "company_name": "Test Co",
        "what_we_sell": "Fiber",
        "target_geography": "Pinellas",
        "ideal_decision_makers": "Owner",
        "outreach_style": "Direct",
        "exclusions": "established businesses whose only signal is a change-of-owner or equipment UCC",
    }
    if profile_flag is not None:
        profile["exclude_ucc_only"] = profile_flag
    (ws / "profile.json").write_text(json.dumps(profile), encoding="utf-8")
    (ws / "profile.md").write_text("# Sales Rep & Territory Profile\n", encoding="utf-8")
    db = ws / "shared_database" / "joshua.db"
    conn = sqlite3.connect(str(db))
    conn.execute(
        """
        CREATE TABLE master_leads (
            business_name TEXT, address TEXT, city TEXT, county TEXT, zip TEXT,
            priority_class TEXT, source_provenance TEXT, lead_score TEXT,
            conviction_score TEXT, conviction_tier TEXT, conviction_factors TEXT,
            signal_modules TEXT, muted TEXT
        )
        """
    )
    rows = [
        ("HELL'S DETAILING LLC", "4201 62ND AVE N UNIT 8", "PINELLAS PARK", "Pinellas", "33781",
         "MULTI_HIT: LEASE_SIGNED (CORP)", "corp:1|loopnet:1", "25000", "62", "HIGH",
         "Commercial Lease Signed", "corp,loopnet", "0"),
        ("CHASE DIAMOND LLC", "7291 US HWY 19 N", "PINELLAS PARK", "Pinellas", "33781",
         "SINGLE_HIT: UCC", "ucc:1", "17000", "1", "SKIP",
         "UCC Equipment / Growth Financing; Financing Only - Not a Business Event", "ucc", "0"),
        ("MID TOWN CAFE", "100 MAIN ST", "PINELLAS PARK", "Pinellas", "33781",
         "SINGLE_HIT: DBPR", "dbpr:1", "15000", "48", "MEDIUM",
         "Active Restaurant or Liquor Operating License", "dbpr", "0"),
    ]
    conn.executemany(
        "INSERT INTO master_leads VALUES (" + ",".join(["?"] * len(rows[0])) + ")", rows
    )
    conn.commit()
    conn.close()
    return ws


async def _search(ws: Path, args: dict) -> list[str]:
    raw, _ = await rja.dispatch_joshua_tool(
        "search_leads",
        {"city": "PINELLAS PARK", "limit": 10, **args},
        ws_dir=ws,
        operator_id="op_742",
        seat_email="rep@example.com",
        raw_token="tok_test",
    )
    return [r["business_name"] for r in json.loads(raw)["rows"]]


def test_742_schema_and_profile_toggle(tmp_path: Path):
    search_tool = next(t for t in rja.JOSHUA_TOOLS_SCHEMA if t["function"]["name"] == "search_leads")
    assert "exclude_ucc_only" in search_tool["function"]["parameters"]["properties"]

    ws = _make_ws(tmp_path / "default")
    prof = rja.read_rep_profile_data(ws)
    assert prof["exclude_ucc_only"] is True

    ws_off = _make_ws(tmp_path / "off", profile_flag=False)
    assert rja.read_rep_profile_data(ws_off)["exclude_ucc_only"] is False


def test_742_search_leads_excludes_ucc_only_even_when_skip_inspection_enabled(tmp_path: Path):
    ws = _make_ws(tmp_path / "search")
    rows_skip_only = asyncio.run(_search(ws, {"exclude_skip": False}))
    assert "CHASE DIAMOND LLC" not in rows_skip_only
    assert rows_skip_only == ["HELL'S DETAILING LLC", "MID TOWN CAFE"]

    rows_with_ucc = asyncio.run(
        _search(ws, {"exclude_skip": False, "exclude_ucc_only": False})
    )
    assert "CHASE DIAMOND LLC" in rows_with_ucc


def test_742_profile_exclude_ucc_only_false_allows_ucc_only_when_explicitly_inspecting(tmp_path: Path):
    ws = _make_ws(tmp_path / "profile_off", profile_flag=False)
    rows = asyncio.run(_search(ws, {"exclude_skip": False}))
    assert "CHASE DIAMOND LLC" in rows


def test_742_save_rep_profile_persists_exclude_ucc_only_toggle(tmp_path: Path):
    ws = _make_ws(tmp_path / "save")
    payload = rja.RepProfilePayload(
        company_name="Test Co",
        exclusions="equipment UCC excluded",
        exclude_ucc_only=False,
    )
    saved = asyncio.run(rja.save_rep_profile_data(ws, payload))
    assert saved["exclude_ucc_only"] is False
    assert rja.read_rep_profile_data(ws)["exclude_ucc_only"] is False
    assert "Exclude Equipment UCC-Only Rows" in (ws / "profile.md").read_text(encoding="utf-8")
