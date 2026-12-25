"""TDD regression tests for Issue #409:
Prevent false CLAUDE harness classification on shells or scrollback prose mentioning Claude Code.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch


def test_shell_pane_with_claude_prose_in_scrollback_is_never_claude():
    import routes_sessions as rs

    book_scrollback = "\n".join(
        [
            "Chapter 9: Comparing AI Tools in the Field",
            "Many contractors start by testing Claude Code or claude-sonnet-4-6 for quick drafts,",
            "and later migrate to Gemini or OpenCode workflows.",
            "kingb@host:~/book$ ls -la",
            "total 16",
            "kingb@host:~/book$ ",
        ]
    )

    # 1. With pane_pid + no active agent child in /proc -> must be "shell"
    with (
        patch.object(rs.pane_sessions, "_read_argv", return_value=["-bash"]),
        patch.object(rs.pane_sessions, "_agent_process", return_value=(None, None)),
    ):
        res_live = rs.parse_pane_telemetry(
            book_scrollback,
            command="bash",
            session_name="demo-ai-book",
            pane_pid=42424,
        )
    assert res_live["vessel"] == "shell"

    # 2. Even without pane_pid, prose mentioning Claude Code above a bash prompt must NOT hijack to claude
    res_no_pid = rs.parse_pane_telemetry(
        book_scrollback,
        command="bash",
        session_name="demo-ai-book",
    )
    assert res_no_pid["vessel"] == "shell"


def test_agy_pane_with_claude_prose_and_agy_footer_stays_agy():
    import routes_sessions as rs

    agy_scrollback = "\n".join(
        [
            "Compared Claude Code (claude-opus-4-5) vs Gemini Neon for Chapter 9.",
            "────────────────────────",
            "> ",
            "────────────────────────",
            "? for shortcuts                                      auto · Gemini Neon · high",
        ]
    )
    # Even if command temporarily shows bash/node without pane_pid, AGY footer wins over prose
    res = rs.parse_pane_telemetry(agy_scrollback, command="", session_name="demo-ai-book")
    assert res["vessel"] == "agy"


def test_real_claude_code_chrome_still_detects_claude():
    import routes_sessions as rs

    # Startup banner
    banner = rs.parse_pane_telemetry("✻ Welcome to Claude Code!\n> ", command="node", session_name="demo-claude")
    assert banner["vessel"] == "claude"

    # Claude Code footer/tail status bar without command="claude"
    footer_only = rs.parse_pane_telemetry(
        "Working on tests...\n────────────────\n> \n────────────────\nClaude Code · claude-sonnet-4-6 · 42k/200k",
        command="node",
        session_name="demo-claude",
    )
    assert footer_only["vessel"] == "claude"


def test_detect_session_vessel_passes_pane_pid_to_parse_pane_telemetry():
    import routes_forensics as rf
    import routes_sessions as rs

    mock_panes = MagicMock(returncode=0, stdout="1\tbash\t55123\n")
    mock_cap = MagicMock(
        returncode=0,
        stdout="Notes on Claude Code and claude-opus-4-5.\nuser@host:~$ ",
    )

    with (
        patch("routes_forensics.subprocess.run", side_effect=[mock_panes, mock_cap]),
        patch.object(rs.pane_sessions, "_read_argv", return_value=["-bash"]),
        patch.object(rs.pane_sessions, "_agent_process", return_value=(None, None)),
    ):
        detected = rf._detect_session_vessel("demo-ai-book", explicit_vessel="")
    assert detected == "agy"  # _detect_session_vessel returns "agy" default when vessel=="shell" (not a chat harness)
