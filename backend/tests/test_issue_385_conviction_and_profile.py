"""TDD suite for aim-connect Issue #385 (companion to aim-ld#736 / Client Ticket #9 #728):
- SAFE_MASTER_COLUMNS exposes conviction_score / conviction_tier / conviction_factors / signal_modules.
- search_leads ranks conviction-first, excludes SKIP by default, supports conviction_tier / exclude_skip,
  and returns conviction fields in rows + table preview.
- _build_joshua_system_prompt injects the subscriber's Rep Profile and mandatory Conviction-first
  ranking, Conviction Tier column, exclusion-override, and quick-start playbook instructions.
- Rep Profile remains per-AI-analyst (profile.md is read, never overwritten by prompt generation).
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path

import pytest

import routes_joshua_analyst as rja


def _make_ws(tmp_path: Path) -> Path:
    ws = tmp_path / "agent-op_54caf88006074b73b4da5d55c3b6bc42"
    (ws / "shared_database").mkdir(parents=True)
    (ws / "memory-wiki" / "pages").mkdir(parents=True)
    (ws / "AGENTS.md").write_text(
        "# J.O.S.H.U.A. Commercial\n- **Operator Name:** Cory Weicht\n- **Operator Email:** cory.weicht@signarama.com\n",
        encoding="utf-8",
    )
    (ws / "profile.json").write_text(
        json.dumps(
            {
                "company_name": "Signarama Oldsmar",
                "what_we_sell": "exterior channel letters, monument signs, vehicle wraps",
                "target_geography": "Safety Harbor, Dunedin, Oldsmar, Palm Harbor, Westchase",
                "ideal_decision_makers": "Owner, Principal, GM, Director",
                "outreach_style": "Trusted local partner",
                "exclusions": "Skip national chains",
            }
        ),
        encoding="utf-8",
    )
    (ws / "profile.md").write_text(
        "# Sales Rep & Territory Profile\n\n"
        "- **Company / Team:** Signarama Oldsmar\n"
        "- **What We Sell:** exterior channel letters, monument signs, vehicle wraps\n"
        "- **Target Geography (Counties / Cities / ZIPs):** Safety Harbor, Dunedin, Oldsmar, Palm Harbor, Westchase\n"
        "- **Ideal Buyer Roles:** Owner, Principal, GM, Director\n"
        "- **Outreach Tone & Value Hook:** Trusted local partner\n"
        "- **Exclusions / Skip Rules:** Skip national chains\n",
        encoding="utf-8",
    )
    db = ws / "shared_database" / "joshua.db"
    conn = sqlite3.connect(str(db))
    conn.execute(
        """
        CREATE TABLE master_leads (
            business_name TEXT,
            address TEXT,
            mailing_address TEXT,
            city TEXT,
            county TEXT,
            zip TEXT,
            priority_class TEXT,
            source_provenance TEXT,
            lead_score TEXT,
            conviction_score TEXT,
            conviction_tier TEXT,
            conviction_factors TEXT,
            signal_modules TEXT,
            owner_name TEXT,
            corp_officer1_name TEXT,
            contact_phone TEXT,
            broker_name TEXT,
            ucc_secured_party TEXT,
            muted TEXT
        )
        """
    )
    rows = [
        # HIGH conviction but lower raw lead_score than SKIP
        ("HELL'S DETAILING LLC", "4201 62ND AVE N UNIT 8", "4201 62ND AVE N UNIT 8", "PINELLAS PARK", "Pinellas", "33781",
         "MULTI_HIT: LEASE_SIGNED (CORP)", "corp:1|loopnet:1", "25000", "62", "HIGH",
         "Commercial Lease Signed + Operating Filing Convergence", "corp,loopnet", "JAKUB GRADZKI", "JAKUB GRADZKI", "727-555-0101", "", "", "0"),
        ("CHASE DIAMOND LLC", "7291 US HWY 19 N", "", "PINELLAS PARK", "Pinellas", "33781",
         "SINGLE_HIT: UCC", "ucc:1", "39000", "20", "SKIP",
         "UCC Equipment / Growth Financing", "ucc", "CHASE DIAMOND LLC", "", "", "", "CLIMATE FIRST BANK", "0"),
        ("MID TOWN CAFE", "100 MAIN ST", "100 MAIN ST", "PINELLAS PARK", "Pinellas", "33781",
         "SINGLE_HIT: DBPR", "dbpr:1", "15000", "48", "MEDIUM",
         "Active Restaurant or Liquor Operating License", "dbpr", "Jane Owner", "", "727-555-0199", "", "", "0"),
        ("LOW SIGNAL CORP", "200 ELM ST", "2844 67TH WAY", "PINELLAS PARK", "Pinellas", "33781",
         "SINGLE_HIT: CORP", "corp:1", "9000", "22", "LOW",
         "New Business / Trade Name Filing", "corp", "DAHM MATTHEW C", "DAHM MATTHEW C", "", "", "", "0"),
    ]
    conn.executemany(
        "INSERT INTO master_leads VALUES (" + ",".join(["?"] * len(rows[0])) + ")",
        rows,
    )
    conn.commit()
    conn.close()
    return ws


def test_385_safe_columns_and_tool_schema_expose_conviction_fields():
    for col in ("conviction_score", "conviction_tier", "conviction_factors", "signal_modules"):
        assert col.lower() in rja.SAFE_MASTER_COLUMNS_SET
    search_tool = next(t for t in rja.JOSHUA_TOOLS_SCHEMA if t["function"]["name"] == "search_leads")
    props = search_tool["function"]["parameters"]["properties"]
    assert "conviction_tier" in props
    assert "exclude_skip" in props


def test_385_system_prompt_contains_profile_conviction_rubric_and_playbook(tmp_path: Path):
    ws = _make_ws(tmp_path)
    prompt = rja._build_joshua_system_prompt(
        ws,
        "cory.weicht@signarama.com",
        "op_54caf88006074b73b4da5d55c3b6bc42",
    )
    assert "Signarama Oldsmar" in prompt
    assert "Skip national chains" in prompt
    upper = prompt.upper()
    for token in ("CONVICTION", "CONVICTION TIER", "HIGH", "MEDIUM", "LOW", "SKIP", "EXCLUSION", "SIGNAL_MODULES"):
        assert token in upper, f"Prompt missing {token}"
    assert "Genuine New Openings" in prompt
    assert "60-Second" in prompt


def test_385_search_leads_orders_conviction_first_excludes_skip_and_filters(tmp_path: Path):
    ws = _make_ws(tmp_path)

    async def _run():
        raw, ui = await rja.dispatch_joshua_tool(
            "search_leads",
            {"city": "PINELLAS PARK", "limit": 10},
            ws_dir=ws,
            operator_id="op_54caf88006074b73b4da5d55c3b6bc42",
            seat_email="cory.weicht@signarama.com",
            raw_token="tok_test",
        )
        data = json.loads(raw)
        rows = data["rows"]
        assert [r["business_name"] for r in rows] == [
            "HELL'S DETAILING LLC",
            "MID TOWN CAFE",
            "LOW SIGNAL CORP",
        ]
        assert rows[0]["conviction_tier"] == "HIGH"
        assert rows[0]["conviction_score"] == "62"
        assert "corp" in rows[0]["signal_modules"]
        preview_cols = ui["table_preview"]["columns"]
        assert "conviction_tier" in preview_cols

        raw2, _ = await rja.dispatch_joshua_tool(
            "search_leads",
            {"city": "PINELLAS PARK", "limit": 10, "exclude_skip": False, "exclude_ucc_only": False},
            ws_dir=ws,
            operator_id="op_54caf88006074b73b4da5d55c3b6bc42",
            seat_email="cory.weicht@signarama.com",
            raw_token="tok_test",
        )
        names2 = [r["business_name"] for r in json.loads(raw2)["rows"]]
        assert "CHASE DIAMOND LLC" in names2
        assert names2.index("HELL'S DETAILING LLC") < names2.index("CHASE DIAMOND LLC")

        raw3, _ = await rja.dispatch_joshua_tool(
            "search_leads",
            {"city": "PINELLAS PARK", "limit": 10, "conviction_tier": "MEDIUM"},
            ws_dir=ws,
            operator_id="op_54caf88006074b73b4da5d55c3b6bc42",
            seat_email="cory.weicht@signarama.com",
            raw_token="tok_test",
        )
        assert [r["business_name"] for r in json.loads(raw3)["rows"]] == ["MID TOWN CAFE"]

    asyncio.run(_run())


def test_385_read_rep_profile_preserves_profile_md(tmp_path: Path):
    ws = _make_ws(tmp_path)
    original = (ws / "profile.md").read_text(encoding="utf-8")

    async def _run():
        raw, ui = await rja.dispatch_joshua_tool(
            "read_rep_profile",
            {},
            ws_dir=ws,
            operator_id="op_54caf88006074b73b4da5d55c3b6bc42",
            seat_email="cory.weicht@signarama.com",
            raw_token="tok_test",
        )
        data = json.loads(raw)
        assert data["company_name"] == "Signarama Oldsmar"
        assert "Skip national chains" in data["exclusions"]
        assert ui["profile"]["markdown"] == original

    asyncio.run(_run())
    assert (ws / "profile.md").read_text(encoding="utf-8") == original
