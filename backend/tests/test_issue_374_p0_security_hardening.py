"""TDD suite for Issue #374 — P0 Security Hardening:
1. P0-1: WebAuthn username binding in VALID_API_TOKENS + single-user Stealth Passphrase / allowCredentials gate.
2. P0-2: web_recon RFC 6598 CGNAT (100.64.0.0/10) & IPv6-mapped SSRF closure via ip.is_global.
3. P0-3: Short-lived (300s) single-use file-bound download tickets, Referrer-Policy: no-referrer, & AIM_REQUIRE_JWT_PURPOSE.
4. P0-4: bwrap non-$HOME AGENT_WORKSPACES_DIR --tmpfs masking, 0750 seat dirs, & 0600 seat .env via atomic_write_0600.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import shutil
import stat
import subprocess
import time
import urllib.parse
from pathlib import Path
from unittest.mock import patch

import bcrypt
import pyotp
import pytest
from fastapi.testclient import TestClient

import dashboard_jwt
import main
import routes_agents
import routes_auth
import routes_joshua_analyst as rja
import routes_webauthn
import ws_handler
from tests.conftest import TEST_PASSPHRASE

TEST_GW_SECRET = "a" * 64


def _mint_gw_jwt(
    email: str,
    *,
    purpose: str | None = "ai-analyst",
    secret: str = TEST_GW_SECRET,
    ttl_s: int = 3600,
) -> str:
    payload: dict[str, object] = {
        "e": email,
        "exp": int(time.time() + ttl_s),
    }
    if purpose is not None:
        payload["p"] = purpose
    raw_b64 = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii").rstrip("=")
    mac = hmac.new(secret.encode("utf-8"), raw_b64.encode("utf-8"), hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(mac).decode("ascii").rstrip("=")
    return f"{raw_b64}.{sig_b64}"


def test_p0_1_webauthn_binds_username_prevents_escalation_or_demotion(monkeypatch):
    """P0-1: Multi-user passkeys bind to username (not sessions_prefix), preventing escalation or admin demotion."""
    alice_totp = pyotp.random_base32()
    brian_totp = pyotp.random_base32()
    bob_totp = pyotp.random_base32()
    pw_hash = bcrypt.hashpw(b"StrongPass!1", bcrypt.gensalt()).decode("utf-8")
    alice_pp = bcrypt.hashpw(b"alice-stealth", bcrypt.gensalt()).decode("utf-8")
    brian_pp = bcrypt.hashpw(b"brian-stealth", bcrypt.gensalt()).decode("utf-8")
    bob_pp = bcrypt.hashpw(b"bob-stealth", bcrypt.gensalt()).decode("utf-8")

    multi_users = {
        "admin": {
            "role": "admin",
            "sessions_prefix": "",
            "password_hash": pw_hash,
            "passphrase_hash": bcrypt.hashpw(b"root-stealth", bcrypt.gensalt()).decode("utf-8"),
            "totp_secret": pyotp.random_base32(),
        },
        # Restricted user with EMPTY sessions_prefix — must NEVER register under "admin" or escalate!
        "alice": {
            "role": "user",
            "sessions_prefix": "",
            "password_hash": pw_hash,
            "passphrase_hash": alice_pp,
            "totp_secret": alice_totp,
        },
        # Named admin with EMPTY sessions_prefix — must NEVER register under "admin" and get demoted to "user"!
        "brian": {
            "role": "admin",
            "sessions_prefix": "",
            "password_hash": pw_hash,
            "passphrase_hash": brian_pp,
            "totp_secret": brian_totp,
        },
        # Prefixed user "bob" with sessions_prefix "bob-" — must bind passkey to "bob", NOT "bob-"!
        "bob": {
            "role": "user",
            "sessions_prefix": "bob-",
            "password_hash": pw_hash,
            "passphrase_hash": bob_pp,
            "totp_secret": bob_totp,
        },
    }
    monkeypatch.setattr(main, "users_db", multi_users)
    monkeypatch.setattr(routes_auth, "users_db", multi_users)
    monkeypatch.setattr(routes_webauthn, "users_db", multi_users)

    client = TestClient(main.app, client=("127.0.0.1", 55374))
    minted_tokens: list[str] = []
    try:
        with patch("routes_auth.save_tokens"), patch("routes_webauthn.save_tokens"):
            # Login via /api/auth for alice, brian, and bob
            r_alice = client.post(
                "/api/auth",
                json={"passphrase": "alice-stealth", "password": "StrongPass!1", "token": pyotp.TOTP(alice_totp).now()},
            )
            r_brian = client.post(
                "/api/auth",
                json={"passphrase": "brian-stealth", "password": "StrongPass!1", "token": pyotp.TOTP(brian_totp).now()},
            )
            r_bob = client.post(
                "/api/auth",
                json={"passphrase": "bob-stealth", "password": "StrongPass!1", "token": pyotp.TOTP(bob_totp).now()},
            )
            assert r_alice.status_code == 200
            assert r_brian.status_code == 200
            assert r_bob.status_code == 200

            tok_alice = r_alice.json()["api_token"]
            tok_brian = r_brian.json()["api_token"]
            tok_bob = r_bob.json()["api_token"]
            minted_tokens.extend([tok_alice, tok_brian, tok_bob])

            assert main.VALID_API_TOKENS[tok_alice]["username"] == "alice"
            assert "created_at" in main.VALID_API_TOKENS[tok_alice]
            assert main.VALID_API_TOKENS[tok_brian]["username"] == "brian"
            assert main.VALID_API_TOKENS[tok_bob]["username"] == "bob"

            # Register passkeys — capture exact user_key passed to webauthn_mgr
            registered_keys: list[str] = []

            def fake_gen_reg(user_key: str, rp_id: str):
                registered_keys.append(user_key)
                return {"challenge": "abc", "user": {"name": user_key}}

            with patch.object(routes_webauthn.webauthn_mgr, "generate_registration", side_effect=fake_gen_reg):
                assert client.get("/api/webauthn/register/options", headers={"x-api-token": tok_alice}).status_code == 200
                assert client.get("/api/webauthn/register/options", headers={"x-api-token": tok_brian}).status_code == 200
                assert client.get("/api/webauthn/register/options", headers={"x-api-token": tok_bob}).status_code == 200

            assert registered_keys == ["alice", "brian", "bob"]

            # Authenticate via WebAuthn using Stealth Passphrase (just as AuthScreen.jsx sends)
            with patch.object(routes_webauthn.webauthn_mgr, "verify_authentication", return_value=True):
                # Alice logs in -> stays role="user", NEVER escalated to "admin"
                wa_alice = client.post(
                    "/api/webauthn/authenticate/verify",
                    json={"username": "alice-stealth", "response": {"id": "cred-alice"}},
                )
                assert wa_alice.status_code == 200
                minted_tokens.append(wa_alice.json()["token"])
                assert wa_alice.json()["role"] == "user"
                assert main.VALID_API_TOKENS[wa_alice.json()["token"]]["username"] == "alice"

                # Brian logs in -> stays role="admin", NEVER demoted to "user"
                wa_brian = client.post(
                    "/api/webauthn/authenticate/verify",
                    json={"username": "brian-stealth", "response": {"id": "cred-brian"}},
                )
                assert wa_brian.status_code == 200
                minted_tokens.append(wa_brian.json()["token"])
                assert wa_brian.json()["role"] == "admin"
                assert main.VALID_API_TOKENS[wa_brian.json()["token"]]["username"] == "brian"

                # Bob logs in -> role="user", prefix="bob-"
                wa_bob = client.post(
                    "/api/webauthn/authenticate/verify",
                    json={"username": "bob", "passphrase": "bob-stealth", "response": {"id": "cred-bob"}},
                )
                assert wa_bob.status_code == 200
                minted_tokens.append(wa_bob.json()["token"])
                assert wa_bob.json()["role"] == "user"
                assert main.VALID_API_TOKENS[wa_bob.json()["token"]]["prefix"] == "bob-"

                # Unknown user / wrong passphrase for alice -> 401 (never mints a token)
                bad_multi = client.post(
                    "/api/webauthn/authenticate/verify",
                    json={"username": "alice", "passphrase": "wrong-passphrase", "response": {"id": "cred-alice"}},
                )
                assert bad_multi.status_code == 401
    finally:
        for t in minted_tokens:
            main.VALID_API_TOKENS.pop(t, None)


def test_p0_1_single_user_webauthn_passwordless_by_default_and_optional_passphrase_gate(monkeypatch):
    """P0-1 / #380: Single-user WebAuthn allows passwordless Passkey login by default (with /verify lockout & username binding) and supports opt-in AIM_WEBAUTHN_REQUIRE_PASSPHRASE=true."""
    monkeypatch.setattr(main, "users_db", None)
    monkeypatch.setattr(routes_webauthn, "users_db", None)
    monkeypatch.delenv("AIM_WEBAUTHN_REQUIRE_PASSPHRASE", raising=False)
    client = TestClient(main.app, client=("127.0.0.1", 55375))

    # 1. Default single-user mode (#380): passwordless Passkey options work with "admin", operator handle, or empty username
    with patch.object(
        routes_webauthn.webauthn_mgr,
        "generate_authentication",
        return_value={"challenge": "ch-default", "allowCredentials": [{"id": "cred-1"}]},
    ):
        for handle in ("admin", "Brian", ""):
            res = client.post(
                "/api/webauthn/authenticate/options",
                headers={"CF-Connecting-IP": "198.51.100.87"},
                json={"username": handle},
            )
            assert res.status_code == 200
            assert res.json()["options"]["challenge"] == "ch-default"

    with patch.object(routes_webauthn.webauthn_mgr, "verify_authentication", return_value=True), patch(
        "routes_webauthn.save_tokens"
    ):
        ok_default = client.post(
            "/api/webauthn/authenticate/verify",
            headers={"CF-Connecting-IP": "198.51.100.87"},
            json={"username": "Brian", "response": {"id": "cred-1"}},
        )
        assert ok_default.status_code == 200
        tok = ok_default.json()["token"]
        assert main.VALID_API_TOKENS[tok]["username"] == "admin"
        main.VALID_API_TOKENS.pop(tok, None)

    # Failed /authenticate/verify assertions still increment IP lockout -> 429
    with patch.object(routes_webauthn.webauthn_mgr, "verify_authentication", return_value=False):
        for _ in range(main.MAX_AUTH_ATTEMPTS):
            bad_v = client.post(
                "/api/webauthn/authenticate/verify",
                headers={"CF-Connecting-IP": "198.51.100.86"},
                json={"username": "admin", "response": {"id": "cred-1"}},
            )
            assert bad_v.status_code == 401
        locked_v = client.post(
            "/api/webauthn/authenticate/verify",
            headers={"CF-Connecting-IP": "198.51.100.86"},
            json={"username": "admin", "response": {"id": "cred-1"}},
        )
        assert locked_v.status_code == 429

    # 2. Opt-in AIM_WEBAUTHN_REQUIRE_PASSPHRASE=true enforces Stealth Passphrase pre-gate & lockout
    monkeypatch.setenv("AIM_WEBAUTHN_REQUIRE_PASSPHRASE", "true")
    with patch.object(
        routes_webauthn.webauthn_mgr,
        "generate_authentication",
        return_value={"challenge": "ch1", "allowCredentials": [{"id": "secret-cred-id"}]},
    ) as mock_gen_auth:
        probe = client.post(
            "/api/webauthn/authenticate/options",
            headers={"CF-Connecting-IP": "198.51.100.88"},
            json={"username": "admin"},
        )
        assert probe.status_code == 401
        assert "secret-cred-id" not in probe.text
        assert mock_gen_auth.call_count == 0

        legit_opts = client.post(
            "/api/webauthn/authenticate/options",
            headers={"CF-Connecting-IP": "198.51.100.89"},
            json={"username": TEST_PASSPHRASE},
        )
        assert legit_opts.status_code == 200
        assert legit_opts.json()["options"]["challenge"] == "ch1"

    for _ in range(main.MAX_AUTH_ATTEMPTS):
        r = client.post(
            "/api/webauthn/authenticate/options",
            headers={"CF-Connecting-IP": "198.51.100.90"},
            json={"username": "wrong-stealth-phrase"},
        )
        assert r.status_code == 401
    locked = client.post(
        "/api/webauthn/authenticate/options",
        headers={"CF-Connecting-IP": "198.51.100.90"},
        json={"username": TEST_PASSPHRASE},
    )
    assert locked.status_code == 429

    with patch.object(routes_webauthn.webauthn_mgr, "verify_authentication", return_value=True), patch(
        "routes_webauthn.save_tokens"
    ):
        bypass = client.post(
            "/api/webauthn/authenticate/verify",
            headers={"CF-Connecting-IP": "198.51.100.91"},
            json={"username": "admin", "response": {"id": "cred-1"}},
        )
        assert bypass.status_code == 401

        ok_verify = client.post(
            "/api/webauthn/authenticate/verify",
            headers={"CF-Connecting-IP": "198.51.100.92"},
            json={"username": TEST_PASSPHRASE, "response": {"id": "cred-1"}},
        )
        assert ok_verify.status_code == 200
        main.VALID_API_TOKENS.pop(ok_verify.json()["token"], None)


def test_p0_2_web_recon_blocks_cgnat_tailscale_and_ipv6_mapped_non_global_ips(monkeypatch):
    """P0-2: _resolve_pinned_public_ip blocks RFC 6598 CGNAT / Tailscale (100.64.0.0/10) and IPv6-mapped private/CGNAT IPs."""
    blocked_ips = [
        "100.64.0.1",
        "100.100.100.200",
        "100.127.255.254",
        "::ffff:100.64.12.34",
        "::ffff:127.0.0.1",
        "::ffff:169.254.169.254",
        "10.0.0.8",
        "fc00::1",
    ]
    for bad_ip in blocked_ips:
        monkeypatch.setattr(
            rja.socket,
            "getaddrinfo",
            lambda host, port, *a, _ip=bad_ip, **kw: [(2, 1, 6, "", (_ip, port))],
        )
        with pytest.raises(ValueError, match="Blocked non-public IP"):
            rja._resolve_pinned_public_ip("https://target.example.com/recon")

    allowed_ips = [
        ("93.184.216.34", "93.184.216.34"),
        ("::ffff:93.184.216.34", "93.184.216.34"),
        ("2606:2800:220:1:248:1893:25c8:1946", "2606:2800:220:1:248:1893:25c8:1946"),
    ]
    for raw_ip, expected_pinned in allowed_ips:
        monkeypatch.setattr(
            rja.socket,
            "getaddrinfo",
            lambda host, port, *a, _ip=raw_ip, **kw: [(10 if ":" in _ip else 2, 1, 6, "", (_ip, port))],
        )
        _parsed, pinned, port = rja._resolve_pinned_public_ip("https://example.com/about")
        assert pinned == expected_pinned
        assert port == 443


def test_p0_3_single_use_file_bound_download_tickets_referrer_policy_and_purpose_flag(monkeypatch, tmp_path):
    """P0-3: _export_rows_to_workspace mints 5m single-use file-bound tickets instead of leaking 4h bearer JWTs."""
    monkeypatch.setenv("AIM_ENABLE_HOSTED_MODULES", "true")
    monkeypatch.setenv("AIM_GATEWAY_SIGNING_SECRET", TEST_GW_SECRET)
    monkeypatch.setenv("AIM_PUBLIC_URL", "https://api.example.com")
    monkeypatch.setattr(routes_agents, "AGENT_WORKSPACES_DIR", str(tmp_path))
    monkeypatch.setattr(rja, "AGENT_WORKSPACES_DIR", str(tmp_path))

    seat_email = "rep@example.org"
    master_jwt = _mint_gw_jwt(seat_email, purpose="ai-analyst", ttl_s=14400)
    ws_id = ws_handler.resolve_workspace_id_for_email(seat_email)
    ws_dir = tmp_path / f"agent-{ws_id}"
    (ws_dir / "exports").mkdir(parents=True)
    (ws_dir / "exports" / "other_file.csv").write_text("id,business_name\n9,Other\n", encoding="utf-8")

    meta = rja._export_rows_to_workspace(
        ws_dir=ws_dir,
        operator_id=ws_id,
        raw_token=master_jwt,
        rows=[{"business_name": "Acme Signage", "city": "Tampa"}],
        filename_stem="tampa_leads",
        fmt="csv",
        seat_email=seat_email,
    )

    # 1. Master 4h bearer JWT MUST NOT appear anywhere in download_path or download_url
    assert master_jwt not in meta["download_path"]
    assert master_jwt not in meta["download_url"]

    parsed_dl = urllib.parse.urlsplit(meta["download_path"])
    qs = urllib.parse.parse_qs(parsed_dl.query)
    dl_ticket = qs["token"][0]
    ticket_claims = dashboard_jwt.verify_dashboard_jwt(
        dl_ticket,
        allowed_purposes={"file-download"},
        require_purpose=True,
    )
    assert ticket_claims["p"] == "file-download"
    assert ticket_claims["e"] == seat_email
    assert ticket_claims["fp"] == meta["relative_path"]
    assert ticket_claims.get("jti")
    assert 0 < float(ticket_claims["exp"]) - time.time() <= 305

    client = TestClient(main.app, client=("127.0.0.1", 55376))

    # 2. Download ticket CANNOT be used on analyst API routes or on a sibling export file
    api_attempt = client.get("/api/joshua/slash-commands", params={"token": dl_ticket})
    assert api_attempt.status_code == 401

    wrong_file = client.get(
        f"/download/agent-{ws_id}",
        params={"filepath": "exports/other_file.csv", "token": dl_ticket},
    )
    assert wrong_file.status_code == 403

    # 3. First download of exact bound file succeeds with Referrer-Policy: no-referrer; replay fails 401
    first_dl = client.get(meta["download_path"])
    assert first_dl.status_code == 200
    assert "Acme Signage" in first_dl.text
    assert first_dl.headers.get("referrer-policy") == "no-referrer"

    replay_dl = client.get(meta["download_path"])
    assert replay_dl.status_code == 401

    # 4. Authorization: Bearer <master_jwt> works without ?token= in URL
    bearer_dl = client.get(
        f"/download/agent-{ws_id}",
        params={"filepath": "exports/other_file.csv"},
        headers={"Authorization": f"Bearer {master_jwt}"},
    )
    assert bearer_dl.status_code == 200
    assert bearer_dl.headers.get("referrer-policy") == "no-referrer"

    # 5. AIM_REQUIRE_JWT_PURPOSE=true rejects purposeless JWTs while accepting purposeful JWTs
    purposeless_jwt = _mint_gw_jwt(seat_email, purpose=None)
    monkeypatch.setenv("AIM_REQUIRE_JWT_PURPOSE", "true")
    no_p_res = client.get("/api/joshua/slash-commands", headers={"Authorization": f"Bearer {purposeless_jwt}"})
    assert no_p_res.status_code == 401
    ok_p_res = client.get("/api/joshua/slash-commands", headers={"Authorization": f"Bearer {master_jwt}"})
    assert ok_p_res.status_code == 200


def test_p0_4_bwrap_masks_non_home_agent_workspaces_and_enforces_0750_seat_and_0600_env(monkeypatch, tmp_path):
    """P0-4: Non-$HOME AGENT_WORKSPACES_DIR is masked with --tmpfs before binding tenant workspace; seat=0750, .env=0600."""
    fake_home = tmp_path / "operator_home"
    (fake_home / ".grok" / "bin").mkdir(parents=True)
    # Simulate /opt/aim-connect/agent_workspaces deployment outside HOME_DIR
    opt_workspaces = tmp_path / "opt_aim_connect" / "agent_workspaces"
    alice_dir = opt_workspaces / "agent-op_alice"
    victim_dir = opt_workspaces / "agent-op_victim"
    for d in (alice_dir, victim_dir):
        (d / "shared_database").mkdir(parents=True)
        (d / "brain").mkdir(parents=True)
        (d / "conversations").mkdir(parents=True)
        (d / "grok_data").mkdir(parents=True)
        (d / "exports").mkdir(parents=True)
    (alice_dir / "exports" / "mine.csv").write_text("ALICE_OK\n", encoding="utf-8")
    (victim_dir / "exports" / "secret.csv").write_text("VICTIM_TOP_SECRET\n", encoding="utf-8")
    (victim_dir / ".env").write_text("GMAIL_APP_PASSWORD=victim_secret\n", encoding="utf-8")

    monkeypatch.setattr(ws_handler, "AGENT_WORKSPACES_DIR", str(opt_workspaces))
    argv = ws_handler.build_public_sandbox_bwrap_argv(
        harness="grok",
        home_dir=str(fake_home),
        workspace_dir=str(alice_dir),
        shared_data_dir=str(alice_dir / "shared_database"),
        agent_brain_dir=str(alice_dir / "brain"),
        agent_conv_dir=str(alice_dir / "conversations"),
        smtp_setenv_args=[],
    )

    # Verify --tmpfs <opt_workspaces> appears BEFORE --bind <alice_dir> <alice_dir>
    tmpfs_indices = [
        i for i in range(len(argv) - 1) if argv[i] == "--tmpfs" and argv[i + 1] == str(opt_workspaces)
    ]
    bind_indices = [
        i
        for i in range(len(argv) - 2)
        if argv[i] == "--bind" and argv[i + 1] == str(alice_dir) and argv[i + 2] == str(alice_dir)
    ]
    assert tmpfs_indices, f"Expected --tmpfs {opt_workspaces} in bwrap argv"
    assert bind_indices, f"Expected --bind {alice_dir} {alice_dir} in bwrap argv"
    assert tmpfs_indices[0] < bind_indices[0]

    # Live kernel namespace verification when bwrap is installed
    if shutil.which("bwrap"):
        sep_idx = argv.index("--")
        probe_cmd = [
            *argv[: sep_idx + 1],
            "/usr/bin/python3",
            "-c",
            (
                "import json, os; "
                f"print(json.dumps({{'victim_exists': os.path.exists({str(victim_dir)!r}), "
                f"'siblings': sorted(os.listdir({str(opt_workspaces)!r})), "
                f"'mine': open({str(alice_dir / 'exports' / 'mine.csv')!r}).read().strip()}}))"
            ),
        ]
        proc = subprocess.run(probe_cmd, capture_output=True, text=True, timeout=10, check=True)
        res = json.loads(proc.stdout.strip())
        assert res["victim_exists"] is False
        assert res["siblings"] == ["agent-op_alice"]
        assert res["mine"] == "ALICE_OK"

    # Seat provisioning creates 0750 workspace directory (no world permissions)
    monkeypatch.setenv("AIM_ENABLE_HOSTED_MODULES", "true")
    monkeypatch.setenv("AIM_GATEWAY_SIGNING_SECRET", TEST_GW_SECRET)
    monkeypatch.setattr(rja, "AGENT_WORKSPACES_DIR", str(opt_workspaces))
    monkeypatch.setattr(routes_agents, "AGENT_WORKSPACES_DIR", str(opt_workspaces))

    new_jwt = _mint_gw_jwt("newtenant@example.org", purpose="ai-analyst")
    _email, new_wid, new_ws_dir, _tok = rja._resolve_seat_context(token=new_jwt)
    dir_mode = stat.S_IMODE(os.stat(new_ws_dir).st_mode)
    assert dir_mode == 0o750, f"Expected 0750 on new seat dir, got {oct(dir_mode)}"

    # save_integrations writes workspace .env atomically with 0600 mode
    admin_tok = "tok_admin_374"
    main.VALID_API_TOKENS[admin_tok] = {
        "expires": time.time() + 3600,
        "user": "admin",
        "username": "admin",
        "role": "admin",
        "prefix": "",
    }
    try:
        client = TestClient(main.app, client=("127.0.0.1", 55377))
        r_int = client.post(
            f"/api/integrations/agent-{new_wid}",
            headers={"x-api-token": admin_tok},
            json={"gmail_address": "newtenant@example.org", "gmail_app_password": "app-password-1234"},
        )
        assert r_int.status_code == 200
        env_file = new_ws_dir / ".env"
        assert env_file.is_file()
        env_mode = stat.S_IMODE(os.stat(env_file).st_mode)
        assert env_mode == 0o600, f"Expected 0600 on workspace .env, got {oct(env_mode)}"
    finally:
        main.VALID_API_TOKENS.pop(admin_tok, None)
