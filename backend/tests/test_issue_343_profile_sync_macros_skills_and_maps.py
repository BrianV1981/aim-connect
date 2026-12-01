"""TDD suite for Issue #343: live Rep Profile SSE sync, Macro Studio, /skill commands & Google Maps."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path

import main  # noqa: F401 — ensure main initializes before routes_joshua_analyst
import routes_joshua_analyst as rja


def test_save_and_clear_rep_profile_syncs_tool_meta(tmp_path: Path):
    ws_dir = tmp_path / "agent-op_test"
    ws_dir.mkdir()

    async def _run():
        llm_json, ui_meta = await rja.dispatch_joshua_tool(
            "save_rep_profile",
            {
                "company_name": "Suncoast Signage Co",
                "what_we_sell": "Illuminated storefront channel letters",
                "target_geography": "Pinellas & Hillsborough Counties",
                "ideal_decision_makers": "Owner, Managing Member",
                "outreach_style": "Direct local partner",
                "exclusions": "No national big-box chains",
            },
            ws_dir=ws_dir,
            operator_id="op_test",
            seat_email="rep@example.com",
            raw_token="tok_test",
        )
        parsed = json.loads(llm_json)
        assert parsed["ok"] is True
        assert ui_meta["profile"]["company_name"] == "Suncoast Signage Co"
        assert ui_meta["profile"]["outreach_style"] == "Direct local partner"
        assert (ws_dir / "profile.json").is_file()
        assert (ws_dir / "profile.md").is_file()
        assert (ws_dir / "memory-wiki" / "pages" / "rep-profile.md").is_file()

        cleared = await rja.clear_rep_profile_data(ws_dir)
        assert cleared["company_name"] == ""
        assert not (ws_dir / "profile.json").exists()
        assert not (ws_dir / "profile.md").exists()
        assert not (ws_dir / "memory-wiki" / "pages" / "rep-profile.md").exists()

    asyncio.run(_run())


def test_macros_and_slash_commands_exclude_handoff_and_persist(tmp_path: Path):
    ws_dir = tmp_path / "agent-op_macros"
    ws_dir.mkdir()

    defaults = rja.read_seat_macros(ws_dir)
    assert len(defaults) >= 5
    for m in defaults:
        assert "/handoff" not in m["cmd"].lower()
        assert "/aim-handoff" not in m["cmd"].lower()

    slash_cmds = [c["cmd"].lower() for c in rja.JOSHUA_SLASH_COMMANDS]
    assert "/handoff" not in slash_cmds
    assert "/email-dossier" in slash_cmds
    assert "/week-dossiers" in slash_cmds
    assert "/map-leads" in slash_cmds

    saved = rja.save_seat_macros(
        ws_dir,
        [
            rja.MacroItemPayload(
                id="m1",
                label="Morning Call Sheet",
                cmd="Give me today's dossier\r",
                voiceTrigger="morning sheet",
                isPinned=True,
                isServer=True,
            ),
            rja.MacroItemPayload(
                id="bad-handoff",
                label="Handoff",
                cmd="/handoff\r",
                isPinned=True,
                isServer=True,
            ),
        ],
    )
    assert len(saved) == 1
    assert saved[0]["label"] == "Morning Call Sheet"
    reloaded = rja.read_seat_macros(ws_dir)
    assert len(reloaded) == 1
    assert reloaded[0]["voiceTrigger"] == "morning sheet"


def test_slash_skill_expansion_and_clickable_email_html():
    expanded_email = rja._expand_slash_skill_directive("/email-dossier include top 5")
    assert "email_lead_report" in expanded_email
    assert "get_daily_dossier" in expanded_email
    assert "include top 5" in expanded_email

    expanded_maps = rja._expand_slash_skill_directive("/map-leads Pinellas")
    assert "generate_google_maps_links" in expanded_maps

    md = (
        "# Today's Route\n"
        "- **Bella Bistro** — [📍 Open in Google Maps](https://www.google.com/maps/search/?api=1&query=Bella+Bistro)\n"
    )
    rendered = rja._markdown_to_email_html(md)
    assert '<a href="https://www.google.com/maps/search/?api=1&amp;query=Bella+Bistro"' in rendered
    assert "<strong>Bella Bistro</strong>" in rendered


def test_google_maps_url_scrubbing_and_multi_stop_route_tool(tmp_path: Path):
    ws_dir = tmp_path / "agent-op_maps"
    (ws_dir / "shared_database").mkdir(parents=True)
    db_path = ws_dir / "shared_database" / "joshua.db"

    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE master_leads (
            business_name TEXT,
            owner_name TEXT,
            contact_phone TEXT,
            address TEXT,
            city TEXT,
            state TEXT,
            zip TEXT,
            county TEXT
        )
        """
    )
    conn.execute(
        "INSERT INTO master_leads VALUES ('Harbor Grill', 'Dana Lee', '727-555-0101', '100 Central Ave', 'St Petersburg', 'FL', '33701', 'Pinellas')"
    )
    conn.execute(
        "INSERT INTO master_leads VALUES ('Bay Bakery', 'Marco Ruiz', '727-555-0199', '450 Gulf Blvd', 'Clearwater', 'FL', '33767', 'Pinellas')"
    )
    conn.execute("CREATE TABLE daily_dossiers (date TEXT, markdown_content TEXT)")
    for idx in range(1, 5):
        conn.execute(
            "INSERT INTO daily_dossiers VALUES (?, ?)",
            (f"2026-11-2{idx}", f"# Dossier Day {idx}\nTop account #{idx}"),
        )
    conn.commit()
    conn.close()

    async def _run():
        map_json, map_meta = await rja.dispatch_joshua_tool(
            "generate_google_maps_links",
            {"county": "Pinellas", "limit": 10},
            ws_dir=ws_dir,
            operator_id="op_maps",
            seat_email="rep@example.com",
            raw_token="tok_maps",
        )
        parsed = json.loads(map_json)
        assert parsed["ok"] is True
        assert parsed["count"] == 2
        assert "https://www.google.com/maps/dir/?api=1" in parsed["multi_stop_route_url"]
        assert parsed["leads"][0]["google_maps_url"].startswith("https://www.google.com/maps/search/?api=1&query=")
        assert "table_preview" in map_meta

        dos_json, _ = await rja.dispatch_joshua_tool(
            "get_daily_dossier",
            {"days": 7},
            ws_dir=ws_dir,
            operator_id="op_maps",
            seat_email="rep@example.com",
            raw_token="tok_maps",
        )
        dos_parsed = json.loads(dos_json)
        assert dos_parsed["ok"] is True
        assert dos_parsed["count"] == 4

    asyncio.run(_run())
