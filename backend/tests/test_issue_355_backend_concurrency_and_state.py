import asyncio
import io
import json
import os
import stat
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

import main
import routes_agents
import routes_files
import routes_forensics
import routes_joshua_analyst
import routes_sessions
import webauthn_manager
import ws_handler


def test_egress_jsonl_binary_byte_offset_handles_multibyte_utf8(tmp_path):
    """#355: Binary byte-offset JSONL reader must never crash or land mid-character after multi-byte UTF-8 (`🔊`)."""
    log_path = tmp_path / "transcript.jsonl"
    line1 = json.dumps({"source": "MODEL", "type": "PLANNER_RESPONSE", "content": "🔊 First spoken summary — café 🚀"}, ensure_ascii=False) + "\n"
    log_path.write_bytes(line1.encode("utf-8"))

    pos1, lines1 = ws_handler.read_jsonl_lines_from_offset(str(log_path), 0)
    assert len(lines1) == 1
    assert "🔊 First spoken summary" in json.loads(lines1[0])["content"]
    # Byte offset must equal exact UTF-8 byte length (NOT character count!)
    assert pos1 == len(line1.encode("utf-8"))
    assert pos1 > len(line1)

    # Append a second line (plus an incomplete trailing fragment without \n)
    line2 = json.dumps({"source": "MODEL", "type": "PLANNER_RESPONSE", "content": "🔊 Second summary clean!"}, ensure_ascii=False) + "\n"
    partial = '{"source": "MODEL", "content": "🔊 half-written'
    with open(log_path, "ab") as f:
        f.write(line2.encode("utf-8"))
        f.write(partial.encode("utf-8"))

    pos2, lines2 = ws_handler.read_jsonl_lines_from_offset(str(log_path), pos1)
    assert len(lines2) == 1
    assert json.loads(lines2[0])["content"] == "🔊 Second summary clean!"
    assert pos2 == pos1 + len(line2.encode("utf-8"))


def test_named_tmux_buffers_prevent_concurrent_paste_races():
    """#355: Concurrent tmux pastes use distinct `-b aim_*` named buffers with `-d` auto-delete."""
    recorded_execs: list[tuple] = []

    async def fake_exec(*args, **kwargs):
        recorded_execs.append(args)
        proc = MagicMock()
        proc.returncode = 0
        proc.communicate = AsyncMock(return_value=(b"", b""))
        proc.wait = AsyncMock(return_value=0)
        return proc

    async def _run_both():
        with patch("ws_handler.asyncio.create_subprocess_exec", side_effect=fake_exec):
            r1, r2 = await asyncio.gather(
                ws_handler.execute_bracketed_paste("sess-a", "hello a", submit_enter=False),
                ws_handler.execute_bracketed_paste("sess-b", "hello b", submit_enter=False),
            )
            assert r1 is True and r2 is True

    asyncio.run(_run_both())
    load_calls = [c for c in recorded_execs if len(c) >= 4 and c[:2] == ("tmux", "load-buffer")]
    paste_calls = [c for c in recorded_execs if len(c) >= 4 and c[:2] == ("tmux", "paste-buffer")]
    assert len(load_calls) == 2
    assert "-b" in load_calls[0] and "-b" in load_calls[1]
    buf_a = load_calls[0][load_calls[0].index("-b") + 1]
    buf_b = load_calls[1][load_calls[1].index("-b") + 1]
    assert buf_a != buf_b
    assert "-d" in paste_calls[0] and "-b" in paste_calls[0]


def test_atomic_0600_json_writes_and_corrupt_webauthn_boot_resilience(monkeypatch, tmp_path):
    """#355: tokens.json & webauthn.json write atomically with 0600 mode, and corrupt webauthn.json boots cleanly."""
    tok_file = tmp_path / "tokens.json"
    monkeypatch.setattr(main, "TOKEN_FILE", str(tok_file))
    main.save_tokens()
    assert tok_file.is_file()
    assert stat.S_IMODE(tok_file.stat().st_mode) == 0o600

    # Corrupt / truncated webauthn.json must NOT raise JSONDecodeError on load_db() / WebAuthnManager()
    corrupt_db = tmp_path / "webauthn.json"
    corrupt_db.write_text("{truncated-json", encoding="utf-8")
    monkeypatch.setattr(webauthn_manager, "WEBAUTHN_DB", str(corrupt_db))
    mgr = webauthn_manager.WebAuthnManager()
    assert mgr.credentials == {}
    mgr.credentials["admin"] = [{"id": "c1", "public_key": "pk1", "sign_count": 0}]
    mgr.save_db()
    assert stat.S_IMODE(corrupt_db.stat().st_mode) == 0o600
    assert json.loads(corrupt_db.read_text(encoding="utf-8"))["admin"][0]["id"] == "c1"


def test_web_recon_pins_resolved_public_ip_against_dns_rebinding(monkeypatch):
    """#355: web_recon must connect directly to the validated public IP rather than re-resolving DNS."""
    calls = []

    def fake_getaddrinfo(host, port, *args, **kwargs):
        calls.append(host)
        # First lookup returns public IP; if a second lookup occurred, attacker DNS rebinds to 127.0.0.1!
        if len(calls) == 1:
            return [(2, 1, 6, "", ("93.184.216.34", port))]
        return [(2, 1, 6, "", ("127.0.0.1", port))]

    monkeypatch.setattr(routes_joshua_analyst.socket, "getaddrinfo", fake_getaddrinfo)

    connected_targets = []

    class FakeResp:
        status = 200

        def getheader(self, name, default=None):
            return default

        def read(self, n=-1):
            return b"<html><body>Phone: (305) 555-0199 info@example.org</body></html>"

    def fake_fetch_pinned(parsed, pinned_ip, port, ua, timeout=12):
        connected_targets.append((parsed.hostname, pinned_ip, port))
        return 200, {}, b"<html><body>Phone: (305) 555-0199 info@example.org</body></html>"

    monkeypatch.setattr(routes_joshua_analyst, "_http_get_pinned_ip", fake_fetch_pinned, raising=False)
    out = routes_joshua_analyst._run_public_web_recon_sync(url="https://example.com/about")
    assert len(calls) == 1
    assert connected_targets == [("example.com", "93.184.216.34", 443)]
    assert "info@example.org" in out["emails"]


def test_forensics_db_in_auth_state_dir_and_secure_path_blocks_secrets(monkeypatch, tmp_path):
    """#355: Forensics FTS DB defaults under AUTH_STATE_DIR (not /tmp), and secure_path blocks .env, AUTH_STATE_DIR & .cloudflared."""
    auth_dir = tmp_path / "auth_state"
    monkeypatch.delenv("AIM_FORENSICS_DB", raising=False)
    monkeypatch.setattr(main, "AUTH_STATE_DIR", str(auth_dir))
    db_path = routes_forensics._get_forensics_db_path()
    assert db_path == str(auth_dir / "aim_connect_forensics_fts.db")
    assert db_path != "/tmp/aim_connect_forensics_fts.db"

    fake_home = tmp_path / "home"
    cf_dir = fake_home / ".cloudflared"
    cf_dir.mkdir(parents=True)
    (cf_dir / "cert.pem").write_text("SECRET", encoding="utf-8")

    fake_repo = tmp_path / "repo"
    (fake_repo / "backend").mkdir(parents=True)
    (fake_repo / ".env").write_text("SECRET=1\n", encoding="utf-8")
    (fake_repo / ".env.example").write_text("# SAFE=1\n", encoding="utf-8")
    (fake_repo / "backend" / "totp.secret").write_text("BASE32", encoding="utf-8")
    (fake_repo / "backend" / "main.py").write_text("# code\n", encoding="utf-8")

    monkeypatch.setattr(routes_files, "HOME_DIR", str(fake_home))
    monkeypatch.setattr(routes_files, "AIM_CONNECT_ROOT", str(fake_repo))
    monkeypatch.setattr(main, "BACKEND_DIR", str(fake_repo / "backend"))

    for forbidden in (
        str(cf_dir / "cert.pem"),
        str(fake_repo / ".env"),
        str(fake_repo / "backend" / "totp.secret"),
        str(auth_dir / "tokens.json"),
    ):
        with pytest.raises(ValueError):
            routes_files.secure_path(forbidden, base_dir=str(fake_repo), allow_home=True)

    # Normal source files and .env.example remain accessible
    assert routes_files.secure_path(str(fake_repo / "backend" / "main.py"), base_dir=str(fake_repo), allow_home=True)
    assert routes_files.secure_path(str(fake_repo / ".env.example"), base_dir=str(fake_repo), allow_home=True)


def test_upload_max_bytes_and_bounded_in_memory_caches(monkeypatch, tmp_path):
    """#355: /api/upload enforces AIM_MAX_UPLOAD_MB (413) and in-memory caches enforce max-size bounds."""
    monkeypatch.setenv("UPLOAD_WEBHOOK_SECRET", "wh_sec_355")
    monkeypatch.setenv("AIM_MAX_UPLOAD_MB", "1")
    monkeypatch.setattr(routes_files, "DEFAULT_WORKSPACE", str(tmp_path))

    client = TestClient(main.app, client=("127.0.0.1", 55500))
    too_big = b"x" * (1024 * 1024 + 2048)
    resp = client.post(
        "/api/upload",
        headers={"aim-connect-webhook-secret": "wh_sec_355"},
        files={"file": ("big.bin", io.BytesIO(too_big), "application/octet-stream")},
    )
    assert resp.status_code == 413

    # Verify auth_attempts cap
    for i in range(main.MAX_AUTH_ATTEMPT_IPS + 50):
        main.record_auth_failure(f"198.51.100.{i}")
    assert len(main.auth_attempts) <= main.MAX_AUTH_ATTEMPT_IPS
