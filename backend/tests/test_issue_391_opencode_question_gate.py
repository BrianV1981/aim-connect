"""#391: OpenCode CLI `question` tool wizard must surface as WAITING gate_info + CHAT VIEW choices."""

from __future__ import annotations

import main  # noqa: F401  (import order: main wires routes_sessions; avoids circular import)
import routes_sessions as rs


def _opencode_question_capture() -> str:
    return "\n".join(
        [
            "     → Asked 2 questions",
            "",
            "     ▣  Build · DeepSeek V4.1 Flash 1214",
            "",
            "  ┃",
            "  ┃   Integration surface   Live sign-in   Confirm",
            "  ┃",
            "  ┃  Can you sign in to Grok Bot on Windows 11 now and create a routine with a Webhook trigger",
            "  ┃  so we can test live?",
            "  ┃",
            "  ┃  1. Signing in now",
            "  ┃     You will sign in on the open Windows Grok Bot app and create a test Bot + webhook",
            "  ┃     routine; then provide the webhook URL and key so I can wire up and run the E2E test.",
            "  ┃  2. Build + mock test first",
            "  ┃     Implement and cover with TDD + local mock HTTP server tests now; live Windows/WSL test",
            "  ┃     happens later once you're signed in and have the webhook URL/key.",
            "  ┃  3. Install only for now",
            "  ┃     Stop here after installation; no code changes yet.",
            "  ┃  4. Type your own answer",
            "  ┃",
            "  ┃  ⇆ tab  ↑↓ select  enter confirm  esc dismiss",
            "  ┃",
        ]
    )


def test_parse_pane_telemetry_extracts_opencode_question_waiting_gate():
    tel = rs.parse_pane_telemetry(
        _opencode_question_capture(), command="opencode", session_name="aim-mailbox"
    )
    assert tel["vessel"] == "opencode"
    assert tel["status"] == "WAITING"
    assert tel["preview"].startswith("GATE: Can you sign in to Grok Bot")

    gate = tel["gate_info"]
    assert gate is not None
    assert gate["kind"] == "opencode_question"
    assert gate["confirm_step"] is False
    assert gate["multi_select"] is False
    assert gate["tabs"] == ["Integration surface", "Live sign-in", "Confirm"]
    assert (
        gate["question"]
        == "Can you sign in to Grok Bot on Windows 11 now and create a routine with a Webhook trigger so we can test live?"
    )
    assert len(gate["options"]) == 4
    assert gate["options"][0]["key"] == "1"
    assert gate["options"][0]["label"] == "Signing in now"
    assert "You will sign in on the open Windows Grok Bot app" in gate["options"][0]["description"]
    assert gate["options"][0]["is_write_in"] is False
    assert gate["options"][1]["label"] == "Build + mock test first"
    assert "Implement and cover with TDD" in gate["options"][1]["description"]
    assert gate["options"][2] == {
        "key": "3",
        "label": "Install only for now",
        "description": "Stop here after installation; no code changes yet.",
        "selected": False,
        "checked": False,
        "is_write_in": False,
    }
    assert gate["options"][3]["is_write_in"] is True
    assert gate["options"][3]["label"] == "Type your own answer"


def test_parse_pane_telemetry_handles_joined_opencode_question_modal_rows():
    joined_modal = (
        "  ┃"
        "  ┃  Feature   Confirm"
        "  ┃"
        "  ┃  Which path should we take?"
        "  ┃"
        "  ┃  1. Fast path"
        "  ┃     Use the cached path."
        "  ┃  2. Type your own answer"
        "  ┃  ⇆ tab  ↑↓ select  enter confirm  esc dismiss"
        "  ┃"
    )
    capture = "\n".join(
        [
            "     ▣  Build · DeepSeek V4.1 Flash 1214",
            joined_modal,
        ]
    )
    tel = rs.parse_pane_telemetry(capture, command="opencode", session_name="probe")
    assert tel["status"] == "WAITING"
    gate = tel["gate_info"]
    assert gate["kind"] == "opencode_question"
    assert gate["question"] == "Which path should we take?"
    assert [o["label"] for o in gate["options"]] == ["Fast path", "Type your own answer"]
    assert gate["options"][0]["description"] == "Use the cached path."
    assert gate["options"][1]["is_write_in"] is True


def test_parse_pane_telemetry_handles_opencode_question_multiselect_and_review_tab():
    multi_capture = "\n".join(
        [
            "  ┃",
            "  ┃  Checks   Confirm",
            "  ┃",
            "  ┃  Which checks should run? (select all that apply)",
            "  ┃",
            "  ┃  1. [x] Backend pytest",
            "  ┃     Run the Python suite.",
            "  ┃  2. [ ] Frontend tests",
            "  ┃     Run node:test.",
            "  ┃  ⇆ tab  ↑↓ select  enter confirm  esc dismiss",
            "  ┃",
        ]
    )
    tel = rs.parse_pane_telemetry(multi_capture, command="opencode", session_name="probe")
    assert tel["status"] == "WAITING"
    gate = tel["gate_info"]
    assert gate["kind"] == "opencode_question"
    assert gate["multi_select"] is True
    assert gate["question"] == "Which checks should run? (select all that apply)"
    assert gate["options"][0]["label"] == "Backend pytest"
    assert gate["options"][0]["checked"] is True
    assert gate["options"][1]["label"] == "Frontend tests"
    assert gate["options"][1]["checked"] is False

    review_capture = "\n".join(
        [
            "  ┃",
            "  ┃  Checks   Confirm",
            "  ┃",
            "  ┃  Review",
            "  ┃  Checks: Backend pytest",
            "  ┃",
            "  ┃  ⇆ tab  enter submit  esc dismiss",
            "  ┃",
        ]
    )
    tel_review = rs.parse_pane_telemetry(review_capture, command="opencode", session_name="probe")
    assert tel_review["status"] == "WAITING"
    gate_review = tel_review["gate_info"]
    assert gate_review["kind"] == "opencode_question"
    assert gate_review["confirm_step"] is True
    assert gate_review["question"] == "Review your answers and submit."
    assert any("Checks: Backend pytest" in d for d in gate_review["details"])
