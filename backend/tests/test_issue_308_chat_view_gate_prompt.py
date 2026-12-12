import json
import subprocess
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

import main
import routes_forensics as rf
import routes_sessions as rs

WORKTREE_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_SRC = WORKTREE_ROOT / "frontend" / "src"
GATE_UTILS_JS = FRONTEND_SRC / "gatePromptUtils.js"


@pytest.fixture
def admin_token():
    tok = "test-admin-token-308"
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 1800,
        "user": "admin",
        "role": "admin",
        "prefix": "",
    }
    yield tok
    main.VALID_API_TOKENS.pop(tok, None)


def test_parse_pane_telemetry_extracts_opencode_permission_gate_and_stage2_confirm():
    """#308: Extract exact OpenCode Permission required question, patterns, and Stage 2 Confirm/Cancel."""
    oc_pane = "\n".join(
        [
            "  ┃  #542 [CLOSED] Epic: Upgrade to RAG 5.2",
            "  ┃  Click to expand",
            "",
            "     ▣  Build · DeepSeek V4.1 Flash 1017  23.7K (12%)",
            "",
            "  ┃",
            "  ┃  △ Permission required",
            "  ┃    ← Access external directory ~/aim-agents/aim-auditor/joshua_os",
            "  ┃",
            "  ┃  Patterns",
            "  ┃",
            "  ┃  - ~/aim-agents/aim-auditor/joshua_os/*",
            "  ┃",
            "  ┃   Allow once   Allow always   Reject  ctrl+f fullscreen  ⇆ select  enter confirm",
            "  ┃",
        ]
    )
    tel = rs.parse_pane_telemetry(oc_pane, command="opencode", session_name="aim-joshua")
    assert tel["vessel"] == "opencode"
    assert tel["status"] == "WAITING"
    assert tel["preview"].startswith("GATE: Access external directory")
    gate = tel["gate_info"]
    assert gate is not None
    assert gate["kind"] == "opencode_permission"
    assert gate["question"] == "Access external directory ~/aim-agents/aim-auditor/joshua_os"
    assert any("~/aim-agents/aim-auditor/joshua_os/*" in ln for ln in gate["details"])

    # Stage 2 after selecting Allow always ("Confirm   Cancel")
    oc_stage2 = "\n".join(
        [
            "     ▣  Build · DeepSeek V4.1 Flash 1017",
            "  ┃  Always allow these rules until OpenCode is restarted.",
            "  ┃  - ~/aim-agents/aim-auditor/joshua_os/*",
            "  ┃   Confirm   Cancel   ⇆ select   enter confirm",
        ]
    )
    tel2 = rs.parse_pane_telemetry(oc_stage2, command="opencode", session_name="aim-joshua")
    assert tel2["status"] == "WAITING"
    assert tel2["gate_info"]["kind"] == "opencode_confirm"
    assert "Always allow" in tel2["gate_info"]["question"]


def test_parse_pane_telemetry_extracts_numbered_choice_and_yn_prompts():
    """#308: Extract numbered tool-approval menus and standard [y/n] confirmation questions."""
    numbered_pane = "\n".join(
        [
            "● Bash(git push origin master)",
            "Do you want to proceed with running git push?",
            "❯ 1. Yes, run once",
            "  2. Yes, allow always in this workspace",
            "  3. No, cancel (Esc)",
            "Enter to select · Esc to cancel",
        ]
    )
    tel_num = rs.parse_pane_telemetry(numbered_pane, command="codex", session_name="aim-connect")
    assert tel_num["status"] == "WAITING"
    gate_num = tel_num["gate_info"]
    assert gate_num["kind"] == "numbered_choice"
    assert "Do you want to proceed" in gate_num["question"]
    assert len(gate_num["options"]) == 3
    assert gate_num["options"][0]["key"] == "1"
    assert gate_num["options"][0]["label"] == "Yes, run once"

    yn_pane = "\n".join(
        [
            "[1/5] Preparing to promote 'fix/issue-308' to master...",
            "[CRITICAL INTERVENTION REQUIRED]",
            "Merge branch 'fix/issue-308' to master? (yes/no):",
        ]
    )
    tel_yn = rs.parse_pane_telemetry(yn_pane, command="python3", session_name="aim-joshua")
    assert tel_yn["status"] == "WAITING"
    gate_yn = tel_yn["gate_info"]
    assert gate_yn["kind"] == "yn_prompt"
    assert "Merge branch 'fix/issue-308' to master? (yes/no):" in gate_yn["question"]


def test_parse_pane_telemetry_detects_agy_ask_question_wizard_over_esc_to_cancel():
    """#308 (baseball-mmo repro): Antigravity CLI ask_question wizard must be WAITING, not THINKING."""
    agy_question_pane = "\n".join(
        [
            "────────────────────────────────────────────────────────────",
            "> I opened a few tickets in game",
            "",
            "384.9k in | 3.1k out | 1.2k thinking",
            '● Bash(grep -n -A 75 "function evaluateFielderThrowMeter" /workspace/demo-repo/sim.ts) (ctrl+o to expand)',
            "",
            "? For QA Ticket #3 (Fielding Controls), how should we separate Charging the Throw Meter",
            "from Diving / Jumping?",
            "? For QA Ticket #3 (Throw Meter Impact), how strict should user throwing be once a fielder",
            "gloves the ball?",
            "? For QA Ticket #2 (Batting vs. Fielding Uniform Mismatch), which uniform look should",
            "unify each club across batting, running, pitching, and fielding?",
            "",
            "Question",
            "───────────────────────────────────────────────────────────────────────────────────────────",
            "",
            "Question 1/3: For QA Ticket #3 (Fielding Controls), how should we separate Charging the",
            "Throw Meter from Diving / Jumping?",
            "",
            "> 1. (Recommended) Left-Click Hold = Throw Meter (pre-loadable before catch); Right-Click",
            "or [F] / [Space] = Dive / Jump / Rob HR",
            "  2. Left-Click Hold = Throw Meter; [Space] or [F] only = Dive / Jump (Right-Click selects",
            "cutoff)",
            "  3. [Space] Hold = Throw Meter; Left-Click or [F] = Dive / Jump / Rob HR",
            "  4. Write-in...",
            "",
            "  ↑/↓ Navigate · → Next · enter Select · esc Skip · ctrl+r Review",
            "esc to cancel                                                 auto · Gemini 4 Carbon · high",
        ]
    )

    tel = rs.parse_pane_telemetry(agy_question_pane, command="agy.real", session_name="baseball-mmo")
    assert tel["vessel"] == "agy"
    assert tel["status"] == "WAITING"
    assert tel["preview"].startswith("GATE: Question 1/3:") or tel["preview"].startswith(
        "GATE: For QA Ticket #3 (Fielding Controls)"
    )

    gate = tel["gate_info"]
    assert gate is not None
    assert gate["kind"] == "agy_question"
    assert gate["title"] == "Question 1 of 3"
    assert gate["step_current"] == 1
    assert gate["step_total"] == 3
    assert gate["multi_select"] is False
    assert gate["write_in_active"] is False
    assert gate["can_go_back"] is False
    assert gate["can_go_next"] is True
    assert (
        gate["question"]
        == "For QA Ticket #3 (Fielding Controls), how should we separate Charging the Throw Meter from Diving / Jumping?"
    )
    assert len(gate["options"]) == 4
    assert gate["options"][0] == {
        "key": "1",
        "label": "(Recommended) Left-Click Hold = Throw Meter (pre-loadable before catch); Right-Click or [F] / [Space] = Dive / Jump / Rob HR",
        "selected": True,
        "checked": False,
        "is_write_in": False,
    }
    assert gate["options"][1]["label"].endswith("(Right-Click selects cutoff)")
    assert gate["options"][1]["selected"] is False
    assert gate["options"][3] == {
        "key": "4",
        "label": "Write-in...",
        "selected": False,
        "checked": False,
        "is_write_in": True,
    }


def test_parse_pane_telemetry_handles_agy_single_question_multiselect_writein_and_tool_confirm():
    """#308: Single-question, multi-select [x]/[ ], active Write-in, ToolConfirmationModel, & post-answer reset."""
    multi_pane = "\n".join(
        [
            "Question",
            "────────────────────────────────────────────────────────────",
            "",
            "Question 2/3: Which validation suites should run before promote?",
            "",
            "  1. [x] Backend pytest suite",
            "> 2. [ ] Frontend node:test & oxlint",
            "  3. [ ] Write-in...",
            "",
            "  ↑/↓ Navigate · ← Back · → Next · space Toggle · enter Submit · esc Skip",
            "esc to cancel                                 auto · Gemini 4 Carbon · high",
        ]
    )
    tel_multi = rs.parse_pane_telemetry(multi_pane, command="agy.real", session_name="aim-connect")
    assert tel_multi["status"] == "WAITING"
    g_multi = tel_multi["gate_info"]
    assert g_multi["kind"] == "agy_question"
    assert g_multi["multi_select"] is True
    assert g_multi["can_go_back"] is True
    assert g_multi["can_go_next"] is True
    assert g_multi["options"][0]["checked"] is True
    assert g_multi["options"][0]["label"] == "Backend pytest suite"
    assert g_multi["options"][1]["selected"] is True
    assert g_multi["options"][1]["checked"] is False
    assert g_multi["options"][2]["is_write_in"] is True

    # Active Write-in text box state
    writein_pane = "\n".join(
        [
            "Question",
            "────────────────────────────────────────────────────────────",
            "",
            "Which deployment target should we update first?",
            "",
            "  1. Home PC only",
            "  2. OCI Cloud only",
            "> 3. Write-in...",
            "  Your answer: Both Home PC and OCI in lockstep",
            "",
            "  enter Submit · esc Cancel",
            "esc to cancel                                 auto · Gemini 4 Carbon · high",
        ]
    )
    tel_wi = rs.parse_pane_telemetry(writein_pane, command="agy.real", session_name="aim-connect")
    assert tel_wi["status"] == "WAITING"
    g_wi = tel_wi["gate_info"]
    assert g_wi["kind"] == "agy_question"
    assert g_wi["write_in_active"] is True
    assert g_wi["title"] == "Agent Question"
    assert g_wi["question"] == "Which deployment target should we update first?"

    # Antigravity CLI ToolConfirmationModel
    tool_confirm_pane = "\n".join(
        [
            "● Bash(systemctl --user restart aim-connect.service)",
            "────────────────────────────────────────────────────────────",
            "Run this command?",
            "> 1. Allow once",
            "  2. Allow always for this workspace",
            "  3. Reject",
            "  ↑/↓ Navigate · enter Submit · tab Amend · esc Cancel",
            "esc to cancel                                 auto · Gemini 4 Carbon · high",
        ]
    )
    tel_tc = rs.parse_pane_telemetry(tool_confirm_pane, command="agy.real", session_name="aim-connect")
    assert tel_tc["status"] == "WAITING"
    g_tc = tel_tc["gate_info"]
    assert g_tc["kind"] == "numbered_choice"
    assert g_tc["direct_digit"] is True
    assert "Run this command?" in g_tc["question"]

    # Post-answer regression: once AskQuestionModel closes and the bottom prompt box returns,
    # historical `? ...` lines in scrollback must NOT trap the session in WAITING.
    resumed_thinking_pane = "\n".join(
        [
            "? For QA Ticket #3 (Fielding Controls), how should we separate Charging the Throw Meter?",
            "  → Left-Click Hold = Throw Meter",
            "⠋ Implementing fielding control split...",
            "────────────────────────────────────────────────────────────",
            "> ",
            "────────────────────────────────────────────────────────────",
            "esc to cancel                                 auto · Gemini 4 Carbon · high",
        ]
    )
    tel_resumed = rs.parse_pane_telemetry(
        resumed_thinking_pane, command="agy.real", session_name="baseball-mmo"
    )
    assert tel_resumed["status"] == "THINKING"
    assert tel_resumed["gate_info"] is None


def test_api_sessions_fresh_param_bypasses_snapshot_and_pane_cache(admin_token):
    """#308: GET /api/sessions?fresh=1 forces immediate tmux re-capture for 1/3 -> 2/3 transitions."""
    captures = [
        "\n".join(
            [
                "Question",
                "────────────────────────────────────────────────────────────",
                "Question 1/2: First question?",
                "> 1. Option A",
                "  2. Option B",
                "  ↑/↓ Navigate · → Next · enter Select · esc Skip",
                "esc to cancel",
            ]
        ),
        "\n".join(
            [
                "Question",
                "────────────────────────────────────────────────────────────",
                "Question 2/2: Second question?",
                "> 1. Option C",
                "  2. Option D",
                "  ↑/↓ Navigate · ← Back · enter Select · esc Skip",
                "esc to cancel",
            ]
        ),
    ]
    call_idx = {"capture": 0}

    def fake_run(cmd, *args, **kwargs):
        res = MagicMock()
        res.returncode = 0
        if cmd[:2] == ["tmux", "ls"]:
            res.stdout = "baseball-mmo\n"
        elif cmd[:2] == ["tmux", "list-panes"]:
            res.stdout = "baseball-mmo@@@0@@@main@@@0@@@agy.real@@@/workspace/demo-repo@@@1938@@@1@@@1700000001@@@0\n"
        elif cmd[:2] == ["tmux", "capture-pane"]:
            idx = min(call_idx["capture"], len(captures) - 1)
            res.stdout = captures[idx]
            call_idx["capture"] += 1
        else:
            res.stdout = ""
        return res

    fake_run.__module__ = "subprocess"
    rs._FLEET_SNAPSHOT_CACHE.update({"ts": 0.0, "sessions_key": (), "fleet": [], "panes": []})
    rs._PANE_TELEMETRY_CACHE.clear()

    client = TestClient(main.app)
    with patch("routes_sessions.subprocess.run", fake_run), patch(
        "routes_sessions._read_browser_leases_telemetry", return_value=({}, {})
    ):
        r1 = client.get("/api/sessions", headers={"x-api-token": admin_token})
        assert r1.status_code == 200
        assert r1.json()["fleet"][0]["gate_info"]["step_current"] == 1

        # Immediate unforced call hits 2.0s snapshot cache
        r_cached = client.get("/api/sessions", headers={"x-api-token": admin_token})
        assert r_cached.json()["fleet"][0]["gate_info"]["step_current"] == 1

        # Explicit ?fresh=1 after gate button click bypasses both snapshot & pane win_activity caches
        r_fresh = client.get("/api/sessions?fresh=1", headers={"x-api-token": admin_token})
        assert r_fresh.status_code == 200
        assert r_fresh.json()["fleet"][0]["gate_info"]["step_current"] == 2
        assert r_fresh.json()["fleet"][0]["gate_info"]["question"] == "Second question?"


def test_format_concise_tool_pill_summarizes_ask_question_cleanly():
    """#308: ask_question tool pills in CHAT VIEW show question count + lead question, not raw JSON."""
    pill = rf._format_concise_tool_pill(
        {
            "name": "ask_question",
            "args": json.dumps(
                {
                    "questions": json.dumps(
                        [
                            {"question": "How should we separate Charging the Throw Meter?", "options": ["A", "B"]},
                            {"question": "How strict should user throwing be?", "options": ["A", "B"]},
                            {"question": "Which uniform look should unify each club?", "options": ["A", "B"]},
                        ]
                    )
                }
            ),
        }
    )
    assert pill.startswith("ask_question(3 questions: How should we separate Charging the Throw Meter?")
    assert "{\"" not in pill


def test_api_sessions_exposes_gate_info_in_fleet_payload(admin_token):
    """#308: GET /api/sessions passes gate_info through on WAITING fleet items."""
    oc_capture = "\n".join(
        [
            "     ▣  Build · DeepSeek V4.1 Flash",
            "  ┃  △ Permission required",
            "  ┃    ← Execute bash: ./aim promote",
            "  ┃   Allow once   Allow always   Reject  ⇆ select  enter confirm",
        ]
    )

    def fake_run(cmd, *args, **kwargs):
        res = MagicMock()
        res.returncode = 0
        if cmd[:2] == ["tmux", "ls"]:
            res.stdout = "aim-joshua\n"
        elif cmd[:2] == ["tmux", "list-panes"]:
            res.stdout = "aim-joshua@@@0@@@main@@@0@@@opencode@@@/workspace/aim-joshua@@@1331@@@1@@@1700000001\n"
        elif cmd[:2] == ["tmux", "capture-pane"]:
            res.stdout = oc_capture
        else:
            res.stdout = ""
        return res

    client = TestClient(main.app)
    with patch("routes_sessions.subprocess.run", side_effect=fake_run), patch(
        "routes_sessions._read_browser_leases_telemetry", return_value=({}, {})
    ):
        resp = client.get("/api/sessions", headers={"x-api-token": admin_token})
    assert resp.status_code == 200
    fleet = resp.json()["fleet"]
    assert len(fleet) == 1
    assert fleet[0]["status"] == "WAITING"
    assert fleet[0]["gate_info"]["kind"] == "opencode_permission"
    assert fleet[0]["gate_info"]["question"] == "Execute bash: ./aim promote"


def test_frontend_gate_prompt_utils_and_live_transcript_wiring():
    """#308: Node ESM unit tests for gatePromptUtils.js + LiveTranscriptStage JSX check."""
    assert GATE_UTILS_JS.is_file()

    proc = subprocess.run(
        ["node", "--test", str(FRONTEND_SRC / "gatePromptUtils.test.js")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Node test failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"

    stage_jsx = (FRONTEND_SRC / "components" / "LiveTranscriptStage.jsx").read_text(encoding="utf-8")
    assert "resolveGateBannerModel" in stage_jsx
    assert "chat-gate-question" in stage_jsx
    assert "chat-gate-option-btn" in stage_jsx
