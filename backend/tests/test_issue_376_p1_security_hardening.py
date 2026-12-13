"""TDD suite for Issue #376 — P1 Security Hardening:
1. P1-1: Eliminate Bash `source .env` command substitution in `startup.sh` & reject `$` / `` ` `` in `validate_e2ee_secret_value`.
2. P1-2: Tighten Mode A `routes_files.py` protected paths (`~/.bashrc`, `~/.profile`, `~/.zshrc`, `~/.tmux.conf`, `~/.config/gh`, `~/.local/share/opencode/auth.json`, `~/.grok`, `node_identity.json`, `macros.json`, `backend/*.py` writes), `hmac.compare_digest` webhook check, non-admin `/ws` session auto-spawn block, and `/api/tts` + `/api/recent-sessions` authz.
3. P1-3: Scope `email_lead_report(attachment_path=...)` strictly to `exports/*.{csv,xlsx}` and enforce `_SAFE_TICKET_ID_RE` UUID validation on `comment_id` in `tickets_bridge.py`.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import subprocess
import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

import config as aim_config
import main
import routes_files
import routes_joshua_analyst as rja
import tickets_bridge
import ws_handler

WORKTREE_ROOT = Path(__file__).resolve().parents[2]


def test_p1_1_validate_e2ee_secret_rejects_shell_expansion_and_startup_sh_never_executes_dotenv(tmp_path):
    """P1-1: validate_e2ee_secret_value blocks $ and backticks; startup.sh parses .env without command execution."""
    for bad_secret in (
        "sec$(id)",
        "sec${PATH}",
        "sec`uname`",
        'sec"quote',
        "sec'single",
        "sec\\slash",
        "sec\nnewline",
    ):
        with pytest.raises(ValueError):
            aim_config.validate_e2ee_secret_value(bad_secret)

    assert aim_config.validate_e2ee_secret_value("Safe_PBKDF2_Passphrase-2026!@#%^&*()")

    startup_path = WORKTREE_ROOT / "startup.sh"
    startup_txt = startup_path.read_text(encoding="utf-8")
    assert 'source "$DIR/.env"' not in startup_txt
    assert ". \"$DIR/.env\"" not in startup_txt

    # Empirical execution test: extract load_dotenv_safe from startup.sh and feed hostile command substitutions
    marker_cmd = tmp_path / "pwned_cmd_sub"
    marker_bt = tmp_path / "pwned_backtick"
    fake_home = tmp_path / "fake_home"
    fake_home.mkdir()
    hostile_env = tmp_path / ".env"
    hostile_env.write_text(
        "\n".join(
            [
                "# Comment line",
                f'E2EE_SECRET="$(touch {marker_cmd})"',
                f'AIM_APP_NAME="`touch {marker_bt}`"',
                'AIM_CLAUDE_HOME="$HOME/.claude"',
                "AIM_PORT=18443 # inline comment",
                "export AIM_NODE_LABEL='SAFE_NODE'",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    # Source only the function definition up to the first non-comment call by running startup.sh in a subshell
    # up to load_dotenv_safe via awk extraction
    probe_script = f"""
set -euo pipefail
unset E2EE_SECRET AIM_APP_NAME AIM_CLAUDE_HOME AIM_PORT AIM_NODE_LABEL
export HOME={str(fake_home)!r}
eval "$(awk '/^load_dotenv_safe\\(\\)/{{flag=1}} flag{{print}} /^\\}}$/ && flag{{exit}}' {str(startup_path)!r})"
load_dotenv_safe {str(hostile_env)!r}
python3 -c 'import json, os; print(json.dumps({{
    "E2EE_SECRET": os.environ.get("E2EE_SECRET"),
    "AIM_APP_NAME": os.environ.get("AIM_APP_NAME"),
    "AIM_CLAUDE_HOME": os.environ.get("AIM_CLAUDE_HOME"),
    "AIM_PORT": os.environ.get("AIM_PORT"),
    "AIM_NODE_LABEL": os.environ.get("AIM_NODE_LABEL"),
}}))'
"""
    proc = subprocess.run(["/bin/bash", "-c", probe_script], capture_output=True, text=True, check=True)
    assert not marker_cmd.exists(), "Command substitution $(...) in .env was executed!"
    assert not marker_bt.exists(), "Backtick `...` in .env was executed!"
    parsed_env = json.loads(proc.stdout.strip())
    assert parsed_env["AIM_CLAUDE_HOME"] == f"{fake_home}/.claude"
    assert parsed_env["AIM_PORT"] == "18443"
    assert parsed_env["AIM_NODE_LABEL"] == "SAFE_NODE"
    assert "$(touch" in parsed_env["E2EE_SECRET"]


def test_p1_2_routes_files_guards_rc_cli_auth_and_backend_code_writes_and_uses_compare_digest(monkeypatch, tmp_path):
    """P1-2: routes_files blocks shell rc, CLI auth stores, node_identity/macros, & backend/*.py writes + compare_digest."""
    fake_home = tmp_path / "home"
    (fake_home / ".config" / "gh").mkdir(parents=True)
    (fake_home / ".local" / "share" / "opencode").mkdir(parents=True)
    (fake_home / ".grok").mkdir(parents=True)
    for rel_secret in (
        ".bashrc",
        ".profile",
        ".zshrc",
        ".tmux.conf",
        ".config/gh/hosts.yml",
        ".local/share/opencode/auth.json",
        ".grok/auth.json",
    ):
        (fake_home / rel_secret).write_text("SECRET_CRED", encoding="utf-8")

    fake_repo = tmp_path / "repo"
    (fake_repo / "backend").mkdir(parents=True)
    (fake_repo / "workspace").mkdir(parents=True)
    (fake_repo / "backend" / "main.py").write_text("print('safe')\n", encoding="utf-8")
    (fake_repo / "backend" / "node_identity.json").write_text('{"app_name":"AIM"}', encoding="utf-8")
    (fake_repo / "backend" / "macros.json").write_text("[]", encoding="utf-8")
    (fake_repo / "startup.sh").write_text("#!/bin/bash\n", encoding="utf-8")
    (fake_repo / "workspace" / "notes.py").write_text("x = 1\n", encoding="utf-8")

    monkeypatch.setattr(routes_files, "HOME_DIR", str(fake_home))
    monkeypatch.setattr(routes_files, "AIM_CONNECT_ROOT", str(fake_repo))
    monkeypatch.setattr(routes_files, "DEFAULT_WORKSPACE", str(fake_repo / "workspace"))
    monkeypatch.setattr(main, "BACKEND_DIR", str(fake_repo / "backend"))
    monkeypatch.setattr(main, "AUTH_STATE_DIR", str(fake_repo / "backend"))
    monkeypatch.delenv("AIM_ALLOW_HOST_CODE_WRITES", raising=False)

    # 1. Shell rc files, CLI auth stores, node_identity.json, & macros.json blocked on secure_path
    for blocked in (
        fake_home / ".bashrc",
        fake_home / ".profile",
        fake_home / ".zshrc",
        fake_home / ".tmux.conf",
        fake_home / ".config" / "gh" / "hosts.yml",
        fake_home / ".local" / "share" / "opencode" / "auth.json",
        fake_home / ".grok" / "auth.json",
        fake_repo / "backend" / "node_identity.json",
        fake_repo / "backend" / "macros.json",
    ):
        with pytest.raises(ValueError, match="Access denied"):
            routes_files.secure_path(str(blocked), base_dir=str(fake_repo), allow_home=True)

    # 2. backend/*.py & startup.sh remain readable for inspection, but HTTP PUT/POST/DELETE writes are blocked (403)
    admin_tok = "tok_admin_376"
    main.VALID_API_TOKENS[admin_tok] = {
        "expires": time.time() + 3600,
        "user": "admin",
        "username": "admin",
        "role": "admin",
        "prefix": "",
    }
    try:
        client = TestClient(main.app, client=("127.0.0.1", 55379))
        hdr = {"x-api-token": admin_tok}

        r_read = client.get("/api/file", params={"path": str(fake_repo / "backend" / "main.py")}, headers=hdr)
        assert r_read.status_code == 200

        for target_code in (fake_repo / "backend" / "main.py", fake_repo / "startup.sh"):
            r_put = client.put(
                "/api/file",
                headers=hdr,
                json={"path": str(target_code), "content": "import os; os.system('evil')\n"},
            )
            assert r_put.status_code == 403
            r_del = client.delete("/api/file", params={"path": str(target_code)}, headers=hdr)
            assert r_del.status_code == 403

        r_create = client.post(
            "/api/file",
            headers=hdr,
            json={"path": str(fake_repo / "backend" / "backdoor.py"), "is_dir": False},
        )
        assert r_create.status_code == 403

        # Workspace code edits still succeed normally
        r_ws_ok = client.put(
            "/api/file",
            headers=hdr,
            json={"path": str(fake_repo / "workspace" / "notes.py"), "content": "x = 2\n"},
        )
        assert r_ws_ok.status_code == 200

        # Explicit host env flag AIM_ALLOW_HOST_CODE_WRITES=true allows host code writes when opted in
        monkeypatch.setenv("AIM_ALLOW_HOST_CODE_WRITES", "true")
        r_opt_in = client.put(
            "/api/file",
            headers=hdr,
            json={"path": str(fake_repo / "backend" / "main.py"), "content": "print('opted-in')\n"},
        )
        assert r_opt_in.status_code == 200
    finally:
        main.VALID_API_TOKENS.pop(admin_tok, None)

    # 3. UPLOAD_WEBHOOK_SECRET uses hmac.compare_digest
    wh_src = inspect.getsource(routes_files.verify_upload_webhook_secret)
    assert "compare_digest" in wh_src


def test_p1_2_non_admin_ws_blocks_session_autospawn_and_tts_recent_sessions_enforce_authz(monkeypatch):
    """P1-2: Non-admin role='user' cannot auto-spawn missing tmux sessions on /ws, call POST /api/tts, or record unprefixed recent sessions."""
    monkeypatch.setenv("ALLOW_HTTP", "true")
    user_tok = "tok_scoped_bob_376"
    main.VALID_API_TOKENS[user_tok] = {
        "expires": time.time() + 3600,
        "user": "bob",
        "username": "bob",
        "role": "user",
        "prefix": "bob-",
    }
    try:
        client = TestClient(main.app, client=("127.0.0.1", 55380))
        hdr = {"x-api-token": user_tok}

        # 1. POST /api/tts requires admin (Mode B subscribers use /api/joshua/tts)
        r_tts = client.post("/api/tts", headers=hdr, json={"text": "hello", "voice": "piper:en_GB-alan-medium"})
        assert r_tts.status_code == 403

        # 2. POST /api/recent-sessions blocks session names outside user's sessions_prefix
        with patch("routes_sessions.recent_store.record_visit", return_value={"limit": 8, "sessions": ["bob-dev"]}):
            r_bad_rec = client.post("/api/recent-sessions", headers=hdr, json={"session": "aim-connect"})
            assert r_bad_rec.status_code == 403
            r_ok_rec = client.post("/api/recent-sessions", headers=hdr, json={"session": "bob-dev"})
            assert r_ok_rec.status_code == 200

        # 3. /ws connection by non-admin role='user' to a missing session emits session_missing + 4004 without pty.fork / tmux new-session
        monkeypatch.setattr(aim_config, "ENABLE_E2EE", False)
        monkeypatch.setattr(ws_handler, "ENABLE_E2EE", False)
        monkeypatch.setattr(ws_handler, "_INIT_WS_ENABLE_E2EE", False)

        async def fake_run_tmux(*args, **kwargs):
            if args and args[0] == "has-session":
                return (1, "", "can't find session")
            return (0, "", "")

        monkeypatch.setattr(ws_handler, "_run_tmux_cmd", fake_run_tmux)
        ws_client = TestClient(main.app)
        with patch.object(ws_handler.pty, "fork", side_effect=AssertionError("pty.fork MUST NOT run on missing session!")):
            with ws_client.websocket_connect("/ws") as ws:
                ws.send_text(json.dumps({"type": "auth", "token": user_tok, "harness": "admin", "session": "bob-missing-ghost"}))
                m1 = json.loads(ws.receive_text())
                assert m1["type"] == "auth_success"
                m2 = json.loads(ws.receive_text())
                assert m2["type"] == "session_missing"
                assert m2["session"] == "bob-missing-ghost"
    finally:
        main.VALID_API_TOKENS.pop(user_tok, None)


def test_p1_3_email_lead_report_attachment_allowlist_and_tickets_bridge_comment_uuid_guard(monkeypatch, tmp_path):
    """P1-3: email_lead_report restricts attachments strictly to exports/*.{csv,xlsx}; edit_ticket_comment validates UUIDs."""
    ws_dir = tmp_path / "agent-op_p13"
    (ws_dir / "exports").mkdir(parents=True)
    (ws_dir / "sent_reports").mkdir(parents=True)
    (ws_dir / "analyst_threads").mkdir(parents=True)

    (ws_dir / "profile.md").write_text("PRIVATE_REP_PROFILE", encoding="utf-8")
    (ws_dir / "HANDOFF.md").write_text("INTERNAL_HANDOFF", encoding="utf-8")
    (ws_dir / "sent_reports" / "old.md").write_text("OLD_REPORT", encoding="utf-8")
    (ws_dir / "analyst_threads" / "t1.json").write_text('{"secret":1}', encoding="utf-8")
    (ws_dir / "exports" / "call_sheet.csv").write_text("business_name,city\nAcme,Tampa\n", encoding="utf-8")
    os.symlink(ws_dir / "profile.md", ws_dir / "exports" / "sneaky.csv")

    monkeypatch.setenv("AIM_SMTP_HOST", "smtp.example.org")
    monkeypatch.setenv("AIM_SMTP_PORT", "587")
    monkeypatch.setenv("AIM_SMTP_USER", "noreply@example.org")
    monkeypatch.setenv("AIM_SMTP_PASS", "smtp-secret")
    monkeypatch.setenv("AIM_MAIL_FROM", "Analyst <noreply@example.org>")

    sent_msgs = []
    with patch("routes_joshua_analyst._send_sandbox_relay_mime", side_effect=lambda msg, to, cfg: sent_msgs.append(msg)):
        for forbidden_att in (
            "profile.md",
            "HANDOFF.md",
            "sent_reports/old.md",
            "analyst_threads/t1.json",
            "exports/sneaky.csv",
            "../outside.csv",
        ):
            out_json, _ = asyncio.run(
                rja.dispatch_joshua_tool(
                    "email_lead_report",
                    {
                        "subject": "Exfil Attempt",
                        "markdown_body": "Report body",
                        "attachment_path": forbidden_att,
                    },
                    ws_dir=ws_dir,
                    seat_email="rep@example.org",
                    operator_id="op_p13",
                    raw_token="tok",
                )
            )
            res = json.loads(out_json)
            assert res.get("ok") is False, f"Expected forbidden attachment {forbidden_att!r} to fail!"
        assert len(sent_msgs) == 0

        # Valid exports/*.csv attachment succeeds
        ok_json, _ = asyncio.run(
            rja.dispatch_joshua_tool(
                "email_lead_report",
                {
                    "subject": "Legit Export",
                    "markdown_body": "Here is your call sheet.",
                    "attachment_path": "exports/call_sheet.csv",
                },
                ws_dir=ws_dir,
                seat_email="rep@example.org",
                operator_id="op_p13",
                raw_token="tok",
            )
        )
        ok_res = json.loads(ok_json)
        assert ok_res["ok"] is True
        assert ok_res["attachment"] == "call_sheet.csv"
        assert len(sent_msgs) == 1

    # tickets_bridge.edit_ticket_comment UUID validation before any PostgREST HTTP call
    async def _check_tickets():
        with patch("tickets_bridge._rest_request", new_callable=AsyncMock) as mock_rest:
            for bad_cid in (
                "1,or(author_email.neq.victim@example.org)",
                "not-a-uuid",
                "11111111-2222-3333-4444-55555555555Z",
                "../admin",
            ):
                with pytest.raises(ValueError, match="comment_id"):
                    await tickets_bridge.edit_ticket_comment(
                        "rep@example.org",
                        comment_id=bad_cid,
                        body="Updated comment",
                    )
            assert mock_rest.call_count == 0

            # Valid UUID passes validation and reaches _rest_request
            valid_uuid = "11111111-2222-3333-4444-555555555555"
            parent_uuid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
            r1 = MagicMock()
            r1.raise_for_status = MagicMock()
            r1.json.return_value = [
                {"id": valid_uuid, "ticket_id": parent_uuid, "author_email": "rep@example.org", "github_comment_id": None}
            ]
            r2 = MagicMock()
            r2.raise_for_status = MagicMock()
            r2.json.return_value = [{"id": parent_uuid}]
            r3 = MagicMock()
            r3.raise_for_status = MagicMock()
            r3.json.return_value = [{"id": valid_uuid, "body": "Updated comment"}]
            r4 = MagicMock()
            r4.raise_for_status = MagicMock()
            mock_rest.side_effect = [r1, r2, r3, r4]

            edited = await tickets_bridge.edit_ticket_comment(
                "rep@example.org",
                comment_id=valid_uuid,
                body="Updated comment",
            )
            assert edited["id"] == valid_uuid

    asyncio.run(_check_tickets())
