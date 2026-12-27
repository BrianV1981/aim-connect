"""#386: OpenCode /aim-handoff pasted into the composer must confirm/retry submit."""

from __future__ import annotations

import asyncio
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

import main
import ws_handler

TRANSLATED = 'Use the "aim-handoff" skill via the skill tool and follow its instructions.'


@pytest.fixture
def admin_token():
    tok = "test-admin-token-386"
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 1800,
        "user": "admin",
        "role": "admin",
        "prefix": "",
    }
    yield tok
    main.VALID_API_TOKENS.pop(tok, None)


@pytest.mark.parametrize(
    "pane_text,expected",
    [
        ("  ┃  /aim-handoff\n", True),
        ("  │ /aim-handoff   \n", True),
        ("  ║  > /aim-handoff\n", True),
        ("  ┃  /aim-handoff [Pasted ~256 lines]\n", True),
        ("  ┃  /aim-handoff█\n", True),
        ("> /aim-handoff \n", True),
        ("  ┃  /aim-handoff-extra\n", False),
        ("  ┃  \n  ╹▀▀▀▀▀▀\n", False),
        ("  - previous note mentioned /aim-handoff\n", False),
    ],
)
def test_pane_still_holds_slash_command_handles_opencode_composer(pane_text, expected):
    assert ws_handler.pane_still_holds_slash_command(pane_text, "/aim-handoff") is expected


def test_pane_still_holds_prompt_detects_wrapped_translated_skill_prompt():
    pane = (
        "  ┃  Use the \"aim-handoff\" skill via the skill tool and follow\n"
        "  ┃  its instructions.\n"
        "  21.8K (2%) · ctrl+p commands\n"
    )
    assert ws_handler.pane_still_holds_prompt(pane, TRANSLATED) is True
    assert ws_handler.pane_still_holds_prompt("  ┃  \n  21.8K (2%) · ctrl+p commands\n", TRANSLATED) is False


class _FakeProc:
    def __init__(self, stdout=b""):
        self.returncode = 0
        self._stdout = stdout

    async def communicate(self, input=None):
        return (self._stdout, b"")

    async def wait(self):
        return 0


def _run_ws_paste(pane_capture: str, text: str, *, translated: str | None = None):
    spawned_cmds = []
    pasted_inputs = []

    async def fake_exec(*cmd, **kwargs):
        spawned_cmds.append(list(cmd))
        if cmd[:2] == ("tmux", "capture-pane"):
            return _FakeProc(stdout=pane_capture.encode("utf-8"))
        proc = _FakeProc()
        orig_comm = proc.communicate

        async def comm(input=None):
            if input is not None:
                pasted_inputs.append(input.decode("utf-8"))
            return await orig_comm(input=input)

        proc.communicate = comm
        return proc

    async def fake_sleep(_sec):
        return None

    translate_side_effect = (
        (lambda *a, **k: translated) if translated is not None else (lambda t, **k: t)
    )
    with (
        patch("ws_handler.asyncio.create_subprocess_exec", side_effect=fake_exec),
        patch("ws_handler.asyncio.sleep", side_effect=fake_sleep),
        patch("ws_handler.ainspect_tmux_pane_context", new=AsyncMock(return_value=("opencode", "/tmp", time.time()))),
        patch("ws_handler.translate_opencode_skill_slash", side_effect=translate_side_effect),
    ):
        ok = asyncio.run(
            ws_handler.execute_bracketed_paste(
                "aim-js",
                text,
                submit_enter=True,
                settle_s=0.25,
            )
        )
    return ok, spawned_cmds, pasted_inputs


def test_execute_bracketed_paste_retries_for_opencode_native_slash_prompt():
    pane = "  ┃\n  ┃  /aim-handoff [Pasted ~256 lines]\n  ╹▀▀▀▀\n"
    ok, cmds, _ = _run_ws_paste(pane, "/aim-handoff", translated=None)
    assert ok is True
    enter_calls = [c for c in cmds if c[:2] == ["tmux", "send-keys"] and c[-1] == "Enter"]
    assert len(enter_calls) == 2


def test_execute_bracketed_paste_retries_for_opencode_translated_prompt():
    pane = (
        "  ┃  Use the \"aim-handoff\" skill via the skill tool and follow\n"
        "  ┃  its instructions.\n"
    )
    ok, cmds, pasted = _run_ws_paste(pane, "/aim-handoff", translated=TRANSLATED)
    assert ok is True
    assert pasted == [TRANSLATED]
    enter_calls = [c for c in cmds if c[:2] == ["tmux", "send-keys"] and c[-1] == "Enter"]
    assert len(enter_calls) == 2


def _post_session_command(admin_token, *, body, pane_capture, translate_side_effect=None):
    calls = []
    sleeps = []

    def fake_run(cmd, *args, **kwargs):
        calls.append(cmd)
        m = MagicMock()
        m.returncode = 0
        m.stderr = ""
        if cmd[:2] == ["tmux", "capture-pane"]:
            m.stdout = pane_capture
        else:
            m.stdout = ""
        return m

    client = TestClient(main.app)
    if translate_side_effect is None:
        translate_side_effect = lambda text, **k: text
    with (
        patch("routes_sessions.subprocess.run", side_effect=fake_run),
        patch("routes_sessions.time.sleep", side_effect=lambda s: sleeps.append(s)),
        patch("opencode_skills.translate_opencode_skill_slash", side_effect=translate_side_effect),
    ):
        resp = client.post(
            "/api/sessions/aim-js/command",
            headers={"x-api-token": admin_token},
            json=body,
        )
    return resp, calls


def test_send_session_command_retries_opencode_native_slash_after_first_enter(admin_token):
    pane = "  ┃  /aim-handoff\n"
    resp, calls = _post_session_command(
        admin_token,
        body={"command": "/aim-handoff", "vessel": "opencode"},
        pane_capture=pane,
        translate_side_effect=lambda text, **k: text,
    )
    assert resp.status_code == 200
    enter_calls = [c for c in calls if c[:2] == ["tmux", "send-keys"] and c[-1] == "Enter"]
    assert len(enter_calls) == 2


def test_send_session_command_retries_opencode_translated_prompt(admin_token):
    pane = (
        "  ┃  Use the \"aim-handoff\" skill via the skill tool and follow\n"
        "  ┃  its instructions.\n"
    )
    resp, calls = _post_session_command(
        admin_token,
        body={"command": "/aim-handoff", "vessel": "opencode"},
        pane_capture=pane,
        translate_side_effect=lambda text, **k: TRANSLATED,
    )
    assert resp.status_code == 200
    enter_calls = [c for c in calls if c[:2] == ["tmux", "send-keys"] and c[-1] == "Enter"]
    assert len(enter_calls) == 2


def test_send_session_command_agy_cleared_prompt_keeps_single_enter(admin_token):
    resp, calls = _post_session_command(
        admin_token,
        body={"command": "/aim-handoff", "vessel": "agy"},
        pane_capture="Antigravity CLI\n> \n",
    )
    assert resp.status_code == 200
    enter_calls = [c for c in calls if c[:2] == ["tmux", "send-keys"] and c[-1] == "Enter"]
    assert len(enter_calls) == 1
