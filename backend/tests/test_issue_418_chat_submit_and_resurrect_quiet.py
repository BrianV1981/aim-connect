"""TDD suite for #418: @-attachment submit confirmation, copy-mode exit, & quiet resurrect save."""

from __future__ import annotations

import asyncio
import importlib.util
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

import main
import tmux_workspace_manager as twm
import ws_handler

WORKTREE_ROOT = Path(__file__).resolve().parents[2]
RESUME_SCRIPT = WORKTREE_ROOT / "scripts" / "aim_pane_resume.py"


def _load_resume_module():
    spec = importlib.util.spec_from_file_location("aim_pane_resume_418", RESUME_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def admin_token():
    tok = "test-admin-token-418"
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 1800,
        "user": "admin",
        "role": "admin",
        "prefix": "",
    }
    yield tok
    main.VALID_API_TOKENS.pop(tok, None)


def test_prompt_has_at_mention_distinguishes_attachments_from_emails():
    """#418: Matches @/path/img.png and @\"/path/with space.png\" but ignores user@example.com emails."""
    assert ws_handler.prompt_has_at_mention("check this @/tmp/shots/pic1.png") is True
    assert ws_handler.prompt_has_at_mention("@/tmp/shots/pic1.png") is True
    assert ws_handler.prompt_has_at_mention('see @"/tmp/my shot.png"') is True
    assert ws_handler.prompt_has_at_mention("remove user@example.com from sync") is False
    assert ws_handler.prompt_has_at_mention("plain prompt without attachments") is False


def test_pane_still_holds_prompt_detects_agy_at_pill_and_ignores_submitted_history():
    """#418: Recognizes @[basename.png] inside bottom composer box and avoids false positive on submitted turns above."""
    sent = (
        "please inspect these shots "
        "@/tmp/shots/annotated-clipboard-1.png "
        "@/tmp/shots/annotated-clipboard-2.png"
    )
    # After Enter 1 accepted AGY @-mention popup, prompt sits unsubmitted inside bottom horizontal rules
    stuck_pane = (
        "> earlier user message\n"
        "Previous assistant response.\n"
        "────────────────────────────────────────────────────────────\n"
        "> please inspect these shots @/tmp/shots/annotated-clipboard-1.png\n"
        "  @[annotated-clipboard-2.png]█\n"
        "────────────────────────────────────────────────────────────\n"
        "                                    auto · Gemini Neon · high\n"
    )
    assert ws_handler.pane_still_holds_prompt(stuck_pane, sent) is True

    # Attachment-only prompt rewritten purely to @[basename.png]
    att_only_sent = "@/tmp/shots/annotated-clipboard-9.png"
    att_only_stuck = (
        "────────────────────────────────────────────────────────────\n"
        "> @[annotated-clipboard-9.png] \n"
        "────────────────────────────────────────────────────────────\n"
        "                                    auto · Gemini Neon · high\n"
    )
    assert ws_handler.pane_still_holds_prompt(att_only_stuck, att_only_sent) is True

    # After Enter 2 submitted the prompt, prompt appears ABOVE top border while bottom box is empty
    submitted_pane = (
        "> please inspect these shots @/tmp/shots/annotated-clipboard-1.png @[annotated-clipboard-2.png]\n"
        "⠋ Thinking...\n"
        "────────────────────────────────────────────────────────────\n"
        "> \n"
        "────────────────────────────────────────────────────────────\n"
        "                                    auto · Gemini Neon · high\n"
    )
    assert ws_handler.pane_still_holds_prompt(submitted_pane, sent) is False


def test_execute_bracketed_paste_exits_copy_mode_and_retries_enter_for_at_attachments():
    """#418: execute_bracketed_paste runs tmux copy-mode -q first and sends Enter 2 when @-pill stays unsubmitted."""
    spawned_cmds = []

    class _FakeProc:
        def __init__(self, stdout=b""):
            self.returncode = 0
            self._stdout = stdout

        async def communicate(self, input=None):
            return (self._stdout, b"")

        async def wait(self):
            return 0

    stuck_capture = (
        "────────────────────────────────────────────────────────────\n"
        "> fix these @/tmp/shots/a.png @[b.png]█\n"
        "────────────────────────────────────────────────────────────\n"
        "                                    auto · Gemini Neon · high\n"
    ).encode("utf-8")

    async def fake_exec(*cmd, **kwargs):
        spawned_cmds.append(list(cmd))
        if cmd[:2] == ("tmux", "capture-pane"):
            return _FakeProc(stdout=stuck_capture)
        return _FakeProc()

    async def fake_sleep(_sec):
        return None

    with (
        patch("ws_handler.asyncio.create_subprocess_exec", side_effect=fake_exec),
        patch("ws_handler.asyncio.sleep", side_effect=fake_sleep),
    ):
        ok = asyncio.run(
            ws_handler.execute_bracketed_paste(
                "aim-calendar",
                "fix these @/tmp/shots/a.png @/tmp/shots/b.png",
                submit_enter=True,
                settle_s=0.25,
            )
        )

    assert ok is True
    assert spawned_cmds[0] == ["tmux", "copy-mode", "-q", "-t", "aim-calendar"]
    enter_calls = [c for c in spawned_cmds if c[:2] == ["tmux", "send-keys"] and c[-1] == "Enter"]
    assert len(enter_calls) == 2


def test_send_session_command_exits_copy_mode_and_retries_at_attachment(admin_token):
    """#418: POST /api/sessions/{name}/command cancels copy-mode and confirms @-attachment submit."""
    calls = []

    def fake_run(cmd, *args, **kwargs):
        calls.append(cmd)
        m = MagicMock()
        m.returncode = 0
        m.stderr = ""
        if cmd[:2] == ["tmux", "capture-pane"]:
            m.stdout = (
                "────────────────────────────────────────────────────────────\n"
                "> check @[shot.png]\n"
                "────────────────────────────────────────────────────────────\n"
            )
        else:
            m.stdout = ""
        return m

    client = TestClient(main.app)
    with (
        patch("routes_sessions.subprocess.run", side_effect=fake_run),
        patch("routes_sessions.time.sleep", return_value=None),
    ):
        resp = client.post(
            "/api/sessions/aim-calendar/command",
            headers={"x-api-token": admin_token},
            json={"command": "check @/tmp/shot.png"},
        )

    assert resp.status_code == 200
    assert calls[0] == ["tmux", "copy-mode", "-q", "-t", "aim-calendar"]
    enter_calls = [c for c in calls if c[:2] == ["tmux", "send-keys"] and c[-1] == "Enter"]
    assert len(enter_calls) == 2


def test_resurrect_save_uses_direct_quiet_bash_and_capture_hook_is_silent(tmp_path, capsys):
    """#418: save_tmux_workspace never invokes tmux run-shell, and --capture emits zero stdout by default."""
    scripts_dir = tmp_path / ".tmux" / "plugins" / "tmux-resurrect" / "scripts"
    scripts_dir.mkdir(parents=True)
    save_sh = scripts_dir / "save.sh"
    save_sh.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")

    with (
        patch.object(twm, "get_active_tmux_hierarchy", return_value=[{"name": "aim-calendar"}]),
        patch.object(twm, "get_saved_resurrect_session_count", return_value=(1, None)),
        patch.object(twm, "capture_and_store_pane_sessions", return_value={"panes": {}}),
        patch.object(twm.subprocess, "run") as mock_run,
    ):
        twm.save_tmux_workspace(force=True, home_dir=str(tmp_path))

    assert mock_run.call_args[0][0] == ["bash", str(save_sh), "quiet"]
    assert "run-shell" not in mock_run.call_args[0][0]

    resume_mod = _load_resume_module()
    with patch.object(resume_mod.twm, "capture_and_store_pane_sessions", return_value={"panes": {}}):
        assert resume_mod.main(["--capture"]) == 0
    captured = capsys.readouterr()
    assert captured.out == ""

    with patch.object(resume_mod.twm, "capture_and_store_pane_sessions", return_value={"panes": {}}):
        assert resume_mod.main(["--capture", "--verbose"]) == 0
    captured_verbose = capsys.readouterr()
    assert "[aim-restore] captured" in captured_verbose.out
