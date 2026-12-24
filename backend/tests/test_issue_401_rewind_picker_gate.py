"""TDD suite for #401: /rewind & cursor-list picker WAITING gate parsing in Chat View."""

import main
import routes_sessions as rs


def test_parse_pane_telemetry_extracts_agy_rewind_turn_picker_as_cursor_list():
    """#401: AGY /rewind turn/session selection list must parse as cursor_list instead of generic y/n prompt."""
    capture = "\n".join(
        [
            "╭──────────────────────────────────────────────────────────────╮",
            "│ Rewind Conversation                                          │",
            "│                                                              │",
            "│   5m ago  Initial bootstrap prompt                           │",
            "│   3m ago  Earlier archived message (cleared to save space, can't rewind here) │",
            "│ ❯ 1m ago  Fix the rewind popup                               │",
            "│                                                              │",
            "│ ↑/↓ navigate · enter confirm · esc cancel                    │",
            "╰──────────────────────────────────────────────────────────────╯",
        ]
    )
    tel = rs.parse_pane_telemetry(capture, command="agy", session_name="aim-connect")
    assert tel["status"] == "WAITING"
    gate = tel["gate_info"]
    assert gate is not None
    assert gate["kind"] == "cursor_list"
    assert "Rewind" in gate["title"]
    assert gate["selected_index"] == 2
    assert len(gate["options"]) == 3
    assert "Initial bootstrap prompt" in gate["options"][0]["label"]
    assert gate["options"][0]["selected"] is False
    assert gate["options"][1]["disabled"] is True
    assert gate["options"][2]["selected"] is True
    assert "Fix the rewind popup" in gate["options"][2]["label"]


def test_parse_pane_telemetry_extracts_claude_rewind_to_picker():
    """#401: Claude Code /rewind (`Rewind to:`) picker parses selectable turns cleanly."""
    capture = "\n".join(
        [
            "Rewind to:",
            "",
            "❯ Fix the rewind popup",
            "  Keep turn one intact",
            "  Start fresh session",
            "",
            "Enter to continue · Esc to exit",
        ]
    )
    tel = rs.parse_pane_telemetry(capture, command="claude", session_name="aim-connect")
    assert tel["status"] == "WAITING"
    gate = tel["gate_info"]
    assert gate is not None
    assert gate["kind"] == "cursor_list"
    assert gate["selected_index"] == 0
    assert [o["label"] for o in gate["options"]] == [
        "Fix the rewind popup",
        "Keep turn one intact",
        "Start fresh session",
    ]


def test_parse_pane_telemetry_extracts_agy_rewind_step2_confirm_cleanly():
    """#401: AGY /rewind Step 2 confirmation (`y/enter confirm · n/esc cancel`) exposes confirm/cancel instead of generic y/n."""
    capture = "\n".join(
        [
            "╭──────────────────────────────────────────────╮",
            "│ Rewind Conversation (chat only)              │",
            "│ 2 turn(s), 1 file(s) changed                 │",
            "│                                              │",
            "│ y/enter confirm · n/esc cancel               │",
            "╰──────────────────────────────────────────────╯",
        ]
    )
    tel = rs.parse_pane_telemetry(capture, command="agy", session_name="aim-connect")
    assert tel["status"] == "WAITING"
    gate = tel["gate_info"]
    assert gate is not None
    assert gate["kind"] == "opencode_confirm"
    assert "Rewind Conversation" in gate["title"]
    assert "2 turn(s), 1 file(s) changed" in gate["question"]


def test_thinking_spinner_with_esc_to_cancel_never_triggers_cursor_list():
    """#401: Active THINKING output with `esc to cancel` must remain THINKING, not WAITING."""
    capture = "\n".join(
        [
            "● Bash(pytest -q)",
            "  > running tests",
            "⠋ Thinking… (12s · esc to cancel)",
            "────────────────────────────────────────",
            ">",
        ]
    )
    tel = rs.parse_pane_telemetry(capture, command="agy", session_name="aim-connect")
    assert tel["status"] == "THINKING"
    assert tel["gate_info"] is None
