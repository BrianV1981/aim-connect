"""TDD suite for Issue #377 — Live Antigravity CLI Active Tool, Step Progress & update_steps Checklist HUD:
1. `parse_pane_telemetry` extracts `thinking_activity` (`tool_call`, `step_progress`, `thought_preview`, `elapsed`, `checklist`) from live AGY TUI snapshots with zero extra subprocesses.
2. Handles 3-to-12 step checklists (`✓` done, `●` in_progress, `○` pending, `✗` failed, `⊘` skipped), strips `(ctrl+o to expand)`, parses trailing elapsed timers (`2s`, `1m 14s`), and keeps `status == "THINKING"` even when checklist rows sit between the Braille spinner and the `────` prompt box.
3. Returns `thinking_activity: None` when `status` is `IDLE` or `WAITING`, or when a harness has no structured HUD block.
4. `collect_fleet_telemetry` propagates `thinking_activity` onto both per-pane objects and the aggregated session `fleet` item.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import main  # noqa: F401
import routes_sessions


def test_parse_pane_telemetry_extracts_full_agy_thinking_activity_and_checklist():
    """#377: Full Antigravity CLI live execution HUD above prompt box parses into structured thinking_activity."""
    pane_snapshot = "\n".join(
        [
            "Previous assistant summary completed.",
            "",
            "● Read(~/aim-ld/ops/oci/aim-connect.service) (ctrl+o to expand)",
            "⣯  2/5 steps · Initial plan to write systemd configuration needs immediate pause. Environment layout requires direct verification... 2s",
            "  ⎿  ✓ Audit Mike's open client tickets and Pass 43 specs",
            "     ✓ Ship #660 SSR quotaLimit and Mirror read-only guard",
            "     ● Ship #661 OCI aim-connect hardening and systemd sandbox",
            "     ○ Reply to and close Ticket #659 and prune archive branches",
            "     ○ Verify live endpoints, CI, and OCI health",
            "──────────────────────────────────────────────────────────────────────────────",
            ">",
            "──────────────────────────────────────────────────────────────────────────────",
            "esc to cancel                                    auto · Gemini 4 Carbon · high",
        ]
    )

    telemetry = routes_sessions.parse_pane_telemetry(
        pane_snapshot,
        command="agy.real",
        session_name="aim-ld",
    )
    assert telemetry["vessel"] == "agy"
    assert telemetry["status"] == "THINKING"
    act = telemetry["thinking_activity"]
    assert act is not None
    assert act["tool_call"] == "● Read(~/aim-ld/ops/oci/aim-connect.service)"
    assert "(ctrl+o to expand)" not in act["tool_call"]
    assert act["step_progress"] == "2/5 steps"
    assert "Initial plan to write systemd configuration" in act["thought_preview"]
    assert act["elapsed"] == "2s"
    assert act["checklist"] == [
        {"status": "done", "title": "Audit Mike's open client tickets and Pass 43 specs"},
        {"status": "done", "title": "Ship #660 SSR quotaLimit and Mirror read-only guard"},
        {"status": "in_progress", "title": "Ship #661 OCI aim-connect hardening and systemd sandbox"},
        {"status": "pending", "title": "Reply to and close Ticket #659 and prune archive branches"},
        {"status": "pending", "title": "Verify live endpoints, CI, and OCI health"},
    ]


def test_parse_pane_telemetry_handles_compound_elapsed_failed_skipped_and_no_footer_esc():
    """#377: Multi-unit elapsed ('1m 14s'), failed/skipped markers ('✗', '⊘'), and checklist pushing spinner above prompt box."""
    pane_snapshot = "\n".join(
        [
            "● Bash(pytest backend/tests/ -q) (ctrl+o to expand)",
            "⣷  4/6 steps · Running security regression suite across isolated worktree... 1m 14s",
            "  ⎿  ✓ Verify baseline and read roadmap",
            "     ⊘ Skip legacy migration check",
            "     ✗ Reproduce edge-case timeout",
            "     ● Run full pytest verification",
            "     ○ Sync dual-host fleet",
            "     ○ Seal memory wiki checkpoint",
            "────────────────────────────────────────────────────────",
            ">",
            "────────────────────────────────────────────────────────",
            "184.2k in | 3.1k out                    Gemini 4 Carbon",
        ]
    )

    telemetry = routes_sessions.parse_pane_telemetry(
        pane_snapshot,
        command="agy",
        session_name="aim-connect",
    )
    assert telemetry["status"] == "THINKING"
    act = telemetry["thinking_activity"]
    assert act is not None
    assert act["tool_call"] == "● Bash(pytest backend/tests/ -q)"
    assert act["step_progress"] == "4/6 steps"
    assert act["elapsed"] == "1m 14s"
    assert "1m 14s" not in act["thought_preview"]
    assert [item["status"] for item in act["checklist"]] == [
        "done",
        "skipped",
        "failed",
        "in_progress",
        "pending",
        "pending",
    ]


def test_parse_pane_telemetry_returns_none_thinking_activity_when_idle_or_waiting():
    """#377: IDLE and WAITING panes must report thinking_activity=None so stale checklists never linger."""
    idle_snapshot = "\n".join(
        [
            "All tests passed cleanly.",
            "────────────────────────────────────────────────────────",
            ">",
            "────────────────────────────────────────────────────────",
            "184.2k in | 3.1k out | ? for shortcuts",
        ]
    )
    idle_tel = routes_sessions.parse_pane_telemetry(idle_snapshot, command="agy", session_name="aim-connect")
    assert idle_tel["status"] == "IDLE"
    assert idle_tel["thinking_activity"] is None

    waiting_snapshot = "\n".join(
        [
            "Run this command?",
            "1. Yes",
            "2. No",
            "↑/↓ Navigate · enter Select · esc Cancel",
        ]
    )
    wait_tel = routes_sessions.parse_pane_telemetry(waiting_snapshot, command="agy", session_name="aim-connect")
    assert wait_tel["status"] == "WAITING"
    assert wait_tel["thinking_activity"] is None


def test_collect_fleet_telemetry_propagates_thinking_activity_to_panes_and_fleet():
    """#377: collect_fleet_telemetry exposes thinking_activity on both pane records and the session fleet summary."""
    list_panes_out = "aim-connect@@@0@@@main@@@0@@@agy.real@@@/workspace/aim-connect@@@4242@@@1@@@100@@@0\n"
    captured_pane = "\n".join(
        [
            "● Edit(backend/routes_sessions.py) (ctrl+o to expand)",
            "⣯  1/3 steps · Wiring thinking_activity into fleet telemetry... 5s",
            "  ⎿  ● Wire backend telemetry parser",
            "     ○ Render Chat View HUD card",
            "     ○ Verify unit tests",
            "────────────────────────────────────────────────────────",
            ">",
            "────────────────────────────────────────────────────────",
            "esc to cancel                    Gemini 4 Carbon · high",
        ]
    )

    def fake_subproc_run(cmd, *args, **kwargs):
        res = MagicMock()
        res.returncode = 0
        if "list-panes" in cmd:
            res.stdout = list_panes_out
        elif "capture-pane" in cmd:
            res.stdout = captured_pane
        else:
            res.stdout = ""
        return res

    with patch("routes_sessions.subprocess.run", side_effect=fake_subproc_run), patch(
        "routes_sessions._read_browser_leases_telemetry", return_value=({}, {})
    ), patch("routes_sessions._resolve_agy_brain_tokens_by_workspace", return_value=({}, {})):
        fleet, panes = routes_sessions.collect_fleet_telemetry(["aim-connect"], force_fresh=True)

    assert len(panes) == 1
    assert panes[0]["thinking_activity"] is not None
    assert panes[0]["thinking_activity"]["tool_call"] == "● Edit(backend/routes_sessions.py)"
    assert len(fleet) == 1
    assert fleet[0]["status"] == "THINKING"
    assert fleet[0]["thinking_activity"] == panes[0]["thinking_activity"]
