import base64
import hashlib
import hmac
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import main
import routes_agents
import routes_sessions
import ws_handler


TEST_SECRET = "aim-connect-347-sandbox-secret-not-prod"
TEST_WID = "op_347_sandbox_seat_0001"


def _mint_jwt(email: str, secret: str = TEST_SECRET) -> str:
    payload = {"p": "ai-analyst", "e": email, "exp": int(time.time()) + 3600}
    body = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii").rstrip("=")
    sig = base64.urlsafe_b64encode(hmac.new(secret.encode("utf-8"), body.encode("utf-8"), hashlib.sha256).digest()).decode("ascii").rstrip("=")
    return f"{body}.{sig}"


def test_mode_a_ws_rejects_gateway_jwt_with_4003(monkeypatch):
    """#347: When AIM_ENABLE_HOSTED_MODULES=false (Mode A), /ws must reject gateway JWTs with code 4003."""
    monkeypatch.setenv("AIM_GATEWAY_SIGNING_SECRET", TEST_SECRET)
    monkeypatch.setenv("AIM_ENABLE_HOSTED_MODULES", "false")

    tok = _mint_jwt("alice@example.org")
    client = TestClient(main.app, client=("127.0.0.1", 54700))
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/ws") as ws:
            ws.send_text(json.dumps({"type": "auth", "token": tok, "harness": "opencode"}))
            ws.receive_text()
    assert exc.value.code == 4003


def test_admin_cli_harness_enforces_server_side_email_allowlist(monkeypatch, tmp_path):
    """#347: 'harness': 'admin-cli' must fail closed unless JWT email is in AIM_ADMIN_CLI_EMAILS."""
    monkeypatch.setenv("AIM_ENABLE_HOSTED_MODULES", "true")
    monkeypatch.setenv("AIM_ENABLE_PUBLIC_TUI_WS", "true")
    monkeypatch.setenv("AIM_GATEWAY_SIGNING_SECRET", TEST_SECRET)
    monkeypatch.setenv("AIM_ADMIN_CLI_EMAILS", "operator@example.org")
    monkeypatch.setattr(ws_handler, "AGENT_WORKSPACES_DIR", str(tmp_path))
    monkeypatch.setattr(ws_handler, "resolve_workspace_id_for_email", lambda _e: TEST_WID)
    (tmp_path / f"agent-{TEST_WID}").mkdir(parents=True)

    payload = {"p": "web-session", "e": "subscriber@example.org", "exp": int(time.time()) + 3600}
    body = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii").rstrip("=")
    sig = base64.urlsafe_b64encode(hmac.new(TEST_SECRET.encode("utf-8"), body.encode("utf-8"), hashlib.sha256).digest()).decode("ascii").rstrip("=")
    unlisted_tok = f"{body}.{sig}"
    client = TestClient(main.app, client=("127.0.0.1", 54701))
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/ws") as ws:
            ws.send_text(json.dumps({"type": "auth", "token": unlisted_tok, "harness": "admin-cli"}))
            ws.receive_text()
    assert exc.value.code == 4003


def test_build_sandbox_bwrap_argv_eliminates_shell_tmp_bind_and_host_local_auth_leak(tmp_path):
    """#347: bwrap argv uses '--', '--tmpfs /tmp', '--ro-bind' on CLI/trustedFolders, hides host ~/.local/share/opencode, and keeps API keys out of argv."""
    fake_home = tmp_path / "home"
    (fake_home / ".local" / "bin").mkdir(parents=True)
    (fake_home / ".local" / "share" / "opencode").mkdir(parents=True)
    (fake_home / ".local" / "share" / "opencode" / "auth.json").write_text('{"host":"secret"}', encoding="utf-8")
    (fake_home / ".gemini" / "antigravity-cli" / "bin").mkdir(parents=True)
    (fake_home / ".gemini" / "trustedFolders.json").write_text("[]", encoding="utf-8")
    (fake_home / ".grok" / "bin").mkdir(parents=True)

    seat_dir = tmp_path / "seat"
    (seat_dir / "shared_database").mkdir(parents=True)
    (seat_dir / "brain" / ".system_generated" / "logs").mkdir(parents=True)
    (seat_dir / "brain" / ".system_generated" / "crashes").mkdir(parents=True)
    (seat_dir / "brain" / ".system_generated" / "implicit").mkdir(parents=True)
    (seat_dir / "conversations").mkdir(parents=True)
    (seat_dir / "grok_data").mkdir(parents=True)
    (seat_dir / "opencode_data").mkdir(parents=True)

    metachar_key = "sk-test'; touch /tmp/pwned; $(id)"
    argv = ws_handler.build_public_sandbox_bwrap_argv(
        harness="grok",
        home_dir=str(fake_home),
        workspace_dir=str(seat_dir),
        shared_data_dir=str(seat_dir / "shared_database"),
        agent_brain_dir=str(seat_dir / "brain"),
        agent_conv_dir=str(seat_dir / "conversations"),
        smtp_setenv_args=["--setenv", "AIM_EMAIL_RELAY_URL", "http://127.0.0.1:8000/api/sandbox/email-relay"],
        api_key=metachar_key,
        gemini_model="grok-4.6; evil",
        grok_thinking="high; evil",
    )
    assert isinstance(argv, list)
    assert argv[0] == "bwrap"
    joined = " ".join(argv)
    # 1. Sandbox /tmp is isolated --tmpfs /tmp (never --bind /tmp /tmp)
    assert "--tmpfs /tmp" in joined
    assert "--bind /tmp /tmp" not in joined
    # 2. Full ~/.local is NEVER mounted (protects ~/.local/share/opencode/auth.json)
    for idx, tok in enumerate(argv[:-2]):
        if tok in ("--bind", "--ro-bind", "--ro-bind-try"):
            assert argv[idx + 1] != str(fake_home / ".local"), "Full ~/.local must not be bound into sandbox!"
    # 3. Raw API key with shell metacharacters is NOT in argv (passed via 0600 one-shot file)
    assert metachar_key not in argv
    assert "touch /tmp/pwned" not in joined
    # 4. Invalid reasoning-effort metacharacter input was rejected by allowlist
    assert "--reasoning-effort" not in argv


@pytest.mark.skipif(not (shutil.which("tmux") and shutil.which("bwrap")), reason="tmux/bwrap not installed")
def test_isolated_tmux_socket_bwrap_seat_smoke_test(tmp_path):
    """#347 Pre-Flight Gate: Live smoke test spawning bwrap via `tmux -L <isolated> new-session -- bwrap ...`."""
    sock_name = f"aim_347_{os.getpid()}"
    seat_dir = tmp_path / "live_seat"
    (seat_dir / "shared_database").mkdir(parents=True)
    brain_dir = seat_dir / "brain"
    brain_dir.mkdir(parents=True)
    proof_file = seat_dir / "bwrap_smoke_proof.json"

    # Write one-shot 0600 secret env file just like build_public_sandbox_bwrap_argv
    env_file = ws_handler._write_oneshot_seat_env_file(
        str(brain_dir),
        {"XAI_API_KEY": "smoke_secret_key_not_in_ps"},
    )
    host_tmp_canary = Path(f"/tmp/aim_host_canary_{os.getpid()}")
    host_tmp_canary.write_text("HOST_TMP", encoding="utf-8")

    inner_py = (
        "import json, os; "
        f"open({json.dumps(str(proof_file))}, 'w').write(json.dumps({{"
        "'has_key': os.environ.get('XAI_API_KEY') == 'smoke_secret_key_not_in_ps', "
        f"'host_tmp_visible': os.path.exists({json.dumps(str(host_tmp_canary))}), "
        f"'env_file_unlinked': not os.path.exists({json.dumps(env_file)})"
        "}))"
    )
    bwrap_argv = [
        "bwrap",
        "--ro-bind", "/", "/",
        "--dev", "/dev",
        "--proc", "/proc",
        "--tmpfs", "/tmp",
        "--bind", str(seat_dir), str(seat_dir),
        "--chdir", str(seat_dir),
        "--",
        *ws_handler._wrap_cli_with_oneshot_env(env_file, ["/usr/bin/python3", "-c", inner_py]),
    ]
    try:
        res = subprocess.run(
            ["tmux", "-L", sock_name, "-f", "/dev/null", "new-session", "-d", "-s", "seat_smoke", "--", *bwrap_argv],
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert res.returncode == 0, res.stderr
        for _ in range(40):
            if proof_file.is_file() and proof_file.stat().st_size > 0:
                break
            time.sleep(0.05)
        assert proof_file.is_file(), "bwrap smoke process inside isolated tmux did not write proof file"
        proof = json.loads(proof_file.read_text(encoding="utf-8"))
        assert proof == {
            "has_key": True,
            "host_tmp_visible": False,
            "env_file_unlinked": True,
        }
    finally:
        host_tmp_canary.unlink(missing_ok=True)
        subprocess.run(["tmux", "-L", sock_name, "kill-server"], capture_output=True)
