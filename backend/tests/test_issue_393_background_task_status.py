from unittest.mock import patch

import main  # noqa: F401
import routes_sessions


def test_responded_prompt_with_running_background_task_is_idle_not_thinking():
    """#393: A background tray task (`● [HH:MM:SS] ... running`) after an agent reply must not set THINKING."""
    border = "─" * 100
    pane_text = (
        "● RunWorkflow(Running Batch-generate 14 photo-grounded clean-room cel-shaded...) (ctrl+o to expand)\n\n"
        "  I harvested 60 unique photos across all 6 years (2021–2026) and launched a 2-wide batch workflow.\n"
        "  Waiting for the batch workflow to finish so I can visually inspect all 18.\n\n"
        "  🔊 I scraped all six years from twenty twenty one through twenty twenty six and kicked off a batch workflow.\n"
        f"{border}\n"
        ">\n"
        f"{border}\n"
        "  ● [21:50:06] Batch-generate 14 photo-grounded clean-room cel-shaded cover art scenes (2... running\n"
        f"{border}\n"
        "? for shortcuts                                       auto · Gemini Neon · high · 1 task(s) · /tasks\n"
    )

    res = routes_sessions.parse_pane_telemetry(
        pane_text, command="agy.real", session_name="baseball-mmo"
    )
    assert res["status"] == "IDLE"
    assert res["thinking_activity"] is None
    assert res["background_task_count"] == 1
    assert res["background_tasks"] == [
        {
            "started_at": "21:50:06",
            "label": "Batch-generate 14 photo-grounded clean-room cel-shaded cover art scenes (2...",
        }
    ]
    assert res["spoken_summary"].startswith("I scraped all six years")


def test_foreground_spinner_with_background_task_stays_thinking_and_preserves_bg_tasks():
    """#393: Foreground Braille spinner remains THINKING while still exposing running background tray tasks."""
    border = "─" * 80
    pane_text = (
        "  ● Read(specs/cover.md) (ctrl+o to expand)\n"
        "  ⢿   2/4 steps · Auditing contact sheet · 14.2s (esc to cancel)\n"
        f"{border}\n"
        ">\n"
        f"{border}\n"
        "  ● [21:50:06] Batch-generate 14 cover scenes running\n"
        "  ● [06:00:00] cron (daily at 06:00) running\n"
        f"{border}\n"
        "? for shortcuts                                       auto · Gemini Neon · high · 2 task(s) · /tasks\n"
    )

    res = routes_sessions.parse_pane_telemetry(
        pane_text, command="agy.real", session_name="baseball-mmo"
    )
    assert res["status"] == "THINKING"
    assert res["thinking_activity"] is not None
    assert res["background_task_count"] == 1
    assert res["background_tasks"] == [
        {"started_at": "21:50:06", "label": "Batch-generate 14 cover scenes"}
    ]


def test_collect_fleet_telemetry_aggregates_background_tasks_without_forcing_thinking():
    """#393: collect_fleet_telemetry aggregates background_tasks across panes while keeping status IDLE."""
    border = "─" * 80
    pane_text = (
        "  Done generating batch manifest.\n"
        "  🔊 Batch manifest is ready while the render task runs.\n"
        f"{border}\n"
        ">\n"
        f"{border}\n"
        "  ● [21:50:06] Batch-generate 14 cover scenes running\n"
        f"{border}\n"
        "? for shortcuts                                       auto · Gemini Neon · high · 1 task(s) · /tasks\n"
    )

    def fake_run(cmd, *args, **kwargs):
        class Proc:
            returncode = 0
            stdout = ""

        p = Proc()
        if cmd[:2] == ["tmux", "list-panes"]:
            p.stdout = "baseball-mmo@@@0@@@main@@@0@@@agy.real@@@/tmp/baseball-mmo@@@1234@@@1@@@1700000000@@@0\n"
        elif cmd[:2] == ["tmux", "capture-pane"]:
            p.stdout = pane_text
        return p

    with (
        patch("routes_sessions.subprocess.run", side_effect=fake_run),
        patch("routes_sessions._get_git_branch", return_value="main"),
        patch("routes_sessions._read_browser_leases_telemetry", return_value=({}, {})),
        patch("routes_sessions._resolve_agy_brain_tokens_by_workspace", return_value=({}, {})),
    ):
        fleet, _ = routes_sessions.collect_fleet_telemetry(["baseball-mmo"])

    assert len(fleet) == 1
    item = fleet[0]
    assert item["status"] == "IDLE"
    assert item["thinking_activity"] is None
    assert item["background_task_count"] == 1
    assert item["background_tasks"] == [
        {"started_at": "21:50:06", "label": "Batch-generate 14 cover scenes"}
    ]
