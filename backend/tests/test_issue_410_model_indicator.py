"""TDD regression tests for Issue #410:
Active model + effort indicator extraction across harnesses and Fleet cards.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch


def test_format_compact_model_badge_normalizes_models_and_effort():
    import routes_sessions as rs

    assert rs.format_compact_model_badge("Gemini Neon", "high") == "neon-high"
    assert rs.format_compact_model_badge("Gemini Neon", "xhigh") == "neon-xhigh"
    assert rs.format_compact_model_badge("Gemini Neon", "extra") == "neon-xhigh"
    assert rs.format_compact_model_badge("Gemini Carbon", "medium") == "carbon-med"
    assert rs.format_compact_model_badge("Gemini Hydrogen", "high") == "hydrogen-high"
    assert rs.format_compact_model_badge("Gemini Helium", "low") == "helium-low"
    assert rs.format_compact_model_badge("Claude Opus 5.5", "high") == "opus-5.5-high"
    assert rs.format_compact_model_badge("gemini-4-carbon-high") == "carbon-high"
    assert rs.format_compact_model_badge("gemini-4-neon-xhigh") == "neon-xhigh"
    assert rs.format_compact_model_badge("claude-sonnet-4-6") == "sonnet-4.6"
    assert rs.format_compact_model_badge("DeepSeek V4.1 Flash 1214 DeepSeek", "high") == "deepseek-v4.1-flash-high"
    assert rs.format_compact_model_badge("Grok 4") == "grok-4"


def test_parse_pane_telemetry_extracts_live_footer_model_and_effort():
    import routes_sessions as rs

    agy_pane = "\n".join(
        [
            "● Done checking tests.",
            "────────────────────────────────────────",
            ">",
            "────────────────────────────────────────",
            "esc to cancel                                   auto · Gemini Hydrogen · high",
        ]
    )
    res_agy = rs.parse_pane_telemetry(agy_pane, command="agy.real", session_name="aim-connect")
    assert res_agy["model_short"] == "hydrogen-high"
    assert res_agy["model"] == "Gemini Hydrogen · high"

    agy_opus = "\n".join(
        [
            "────────────────────────────────────────",
            ">",
            "────────────────────────────────────────",
            "? for shortcuts                                 auto · Claude Opus 5.5 · high",
        ]
    )
    assert rs.parse_pane_telemetry(agy_opus, command="agy.real", session_name="aim-ld")["model_short"] == "opus-5.5-high"

    agy_med = "\n".join(
        [
            "────────────────────────────────────────",
            ">",
            "────────────────────────────────────────",
            "? for shortcuts                                 auto · Gemini Carbon · medium",
        ]
    )
    assert rs.parse_pane_telemetry(agy_med, command="agy.real", session_name="aim-ld")["model_short"] == "carbon-med"

    oc_pane = "\n".join(
        [
            "┃",
            "┃  Build auto · DeepSeek V4.1 Flash 1214 DeepSeek · high",
            "╹▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀",
            "                                285.4K (27%) · $0.22  ctrl+p commands",
        ]
    )
    res_oc = rs.parse_pane_telemetry(oc_pane, command="opencode", session_name="aim-mailbox")
    assert res_oc["vessel"] == "opencode"
    assert res_oc["model_short"] == "deepseek-v4.1-flash-high"

    # Shell / service sessions must never show a fake model
    shell_pane = "notes about Gemini Neon · high\nkingb@host:~$ "
    with (
        patch.object(rs.pane_sessions, "_read_argv", return_value=["-bash"]),
        patch.object(rs.pane_sessions, "_agent_process", return_value=(None, None)),
    ):
        res_shell = rs.parse_pane_telemetry(shell_pane, command="bash", session_name="svc", pane_pid=101)
    assert res_shell["vessel"] == "shell"
    assert res_shell["model_short"] == ""


def test_collect_fleet_telemetry_falls_back_to_agy_transcript_model(tmp_path, monkeypatch):
    import routes_sessions as rs

    cid = "11111111-2222-3333-4444-555555555555"
    brain_dir = tmp_path / ".gemini" / "antigravity-cli" / "brain" / cid / ".system_generated" / "logs"
    brain_dir.mkdir(parents=True)
    (brain_dir / "transcript.jsonl").write_text(
        json.dumps(
            {
                "type": "PLANNER_RESPONSE",
                "model": "gemini-4-carbon-high",
                "input_tokens": 12000,
                "cache_read_tokens": 8000,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("AIM_AGY_APP_DATA_DIR", str(tmp_path / ".gemini" / "antigravity-cli"))

    list_panes_out = "demo-agy@@@0@@@main@@@0@@@agy.real@@@/tmp/demo@@@9001@@@0@@@100@@@0\n"
    capture_out = "Ready.\n────────────────────────────────\n> \n"

    def fake_run(cmd, **_kwargs):
        if cmd[:2] == ["tmux", "list-panes"]:
            return MagicMock(returncode=0, stdout=list_panes_out)
        if cmd[:2] == ["tmux", "capture-pane"]:
            return MagicMock(returncode=0, stdout=capture_out)
        return MagicMock(returncode=1, stdout="")

    with (
        patch("routes_sessions.subprocess.run", side_effect=fake_run),
        patch("routes_sessions._resolve_agy_brain_telemetry_pair", return_value=({}, {})),
        patch("routes_sessions._read_browser_leases_telemetry", return_value=({}, {})),
        patch.object(rs.pane_sessions, "resolve_live_pane_session_id", return_value=("agy", cid, "open-file")),
        patch("routes_sessions._get_git_branch", return_value="master"),
    ):
        # Set is_real_subprocess path by patching Path('/proc') or forcing fallback call directly
        res = rs._read_agy_pane_model_by_cid(cid)
    assert res == ("gemini-4-carbon-high", "carbon-high")
