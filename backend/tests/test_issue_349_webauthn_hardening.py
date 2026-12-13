import base64
import json
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

import main
import routes_webauthn
from tests.conftest import TEST_PASSPHRASE
from webauthn_manager import WebAuthnManager


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _build_client_data(challenge_b64: str, origin: str = "https://aim.example.com", ceremony: str = "webauthn.get") -> str:
    payload = {"type": ceremony, "challenge": challenge_b64, "origin": origin}
    return _b64url(json.dumps(payload).encode("utf-8"))


def test_webauthn_rejects_cross_origin_assertion_and_honors_peer_servers(monkeypatch, tmp_path):
    """#349: _resolve_origin must reject cross-origin assertions while honoring node_identity.json peer_servers (#344)."""
    monkeypatch.setenv("AIM_WEBAUTHN_ORIGINS", "https://aim.example.com")
    monkeypatch.setenv("WEBAUTHN_RP_ID", "example.com")
    monkeypatch.setattr(main, "AUTH_STATE_DIR", str(tmp_path))
    (tmp_path / "node_identity.json").write_text(
        json.dumps(
            {
                "app_name": "A.I.M. Connect",
                "peer_servers": [
                    {"label": "OCI", "url": "https://api.example.com", "color": "#00B8FF"}
                ],
            }
        ),
        encoding="utf-8",
    )

    client = TestClient(main.app, client=("127.0.0.1", 54000))

    # 1. Cross-origin phishing attempt (Origin: https://evil.attacker.org) -> 403 before verification
    bad_res = client.post(
        "/api/webauthn/authenticate/verify",
        headers={
            "Host": "aim.example.com",
            "Origin": "https://evil.attacker.org",
            "X-Forwarded-Proto": "https",
        },
        json={"username": "admin", "response": {"id": "cred-1"}},
    )
    assert bad_res.status_code == 403

    # 2. Configured primary origin and peer_servers origin both pass origin validation
    with patch.object(routes_webauthn.webauthn_mgr, "verify_authentication", return_value=True), patch(
        "routes_webauthn.save_tokens"
    ):
        ok_primary = client.post(
            "/api/webauthn/authenticate/verify",
            headers={
                "Host": "aim.example.com",
                "Origin": "https://aim.example.com",
                "X-Forwarded-Proto": "https",
            },
            json={"username": "admin", "passphrase": TEST_PASSPHRASE, "response": {"id": "cred-1"}},
        )
        assert ok_primary.status_code == 200

        ok_peer = client.post(
            "/api/webauthn/authenticate/verify",
            headers={
                "Host": "api.example.com",
                "Origin": "https://api.example.com",
                "X-Forwarded-Proto": "https",
            },
            json={"username": "admin", "passphrase": TEST_PASSPHRASE, "response": {"id": "cred-1"}},
        )
        assert ok_peer.status_code == 200


def test_webauthn_challenges_are_one_time_ttl_bounded_and_multi_tab_safe(tmp_path):
    """#349: Challenges are keyed per ceremony nonce, expire after 60s, and atomically pop() on first attempt."""
    mgr = WebAuthnManager()
    mgr.credentials = {
        "admin": [
            {
                "id": base64.b64encode(b"cred-raw-1").decode("ascii"),
                "public_key": base64.b64encode(b"pubkey-raw-1").decode("ascii"),
                "sign_count": 0,
            }
        ]
    }
    cred_id_b64url = _b64url(b"cred-raw-1")

    with patch("webauthn_manager.WEBAUTHN_DB", str(tmp_path / "webauthn.json")):
        # Multi-tab concurrent options must NOT overwrite each other
        opts_tab1 = mgr.generate_authentication("admin", rp_id="aim.example.com")
        opts_tab2 = mgr.generate_authentication("admin", rp_id="aim.example.com")
        assert opts_tab1["challenge"] != opts_tab2["challenge"]

        fake_verified = MagicMock()
        fake_verified.new_sign_count = 0

        resp_tab1 = {
            "id": cred_id_b64url,
            "rawId": cred_id_b64url,
            "type": "public-key",
            "response": {
                "clientDataJSON": _build_client_data(opts_tab1["challenge"]),
            },
        }
        with patch("webauthn_manager.verify_authentication_response", return_value=fake_verified):
            # Tab 1 succeeds even though Tab 2 requested options afterward!
            assert mgr.verify_authentication("admin", resp_tab1, rp_id="aim.example.com", origin="https://aim.example.com") is True
            # Replay of Tab 1's exact assertion MUST fail immediately (challenge already popped!)
            assert mgr.verify_authentication("admin", resp_tab1, rp_id="aim.example.com", origin="https://aim.example.com") is False

        # Failed verification on Tab 2 ALSO burns Tab 2's challenge on first attempt
        resp_tab2 = {
            "id": cred_id_b64url,
            "rawId": cred_id_b64url,
            "type": "public-key",
            "response": {
                "clientDataJSON": _build_client_data(opts_tab2["challenge"]),
            },
        }
        with patch("webauthn_manager.verify_authentication_response", side_effect=ValueError("bad sig")):
            assert mgr.verify_authentication("admin", resp_tab2, rp_id="aim.example.com", origin="https://aim.example.com") is False
        with patch("webauthn_manager.verify_authentication_response", return_value=fake_verified):
            assert mgr.verify_authentication("admin", resp_tab2, rp_id="aim.example.com", origin="https://aim.example.com") is False

        # 60s TTL expiration check
        with patch("webauthn_manager.time.time", return_value=1000.0):
            opts_ttl = mgr.generate_authentication("admin", rp_id="aim.example.com")
        resp_ttl = {
            "id": cred_id_b64url,
            "rawId": cred_id_b64url,
            "type": "public-key",
            "response": {
                "clientDataJSON": _build_client_data(opts_ttl["challenge"]),
            },
        }
        with patch("webauthn_manager.time.time", return_value=1061.0), patch(
            "webauthn_manager.verify_authentication_response", return_value=fake_verified
        ):
            assert mgr.verify_authentication("admin", resp_ttl, rp_id="aim.example.com", origin="https://aim.example.com") is False


def test_webauthn_enforces_allowed_ips_rate_limiting_and_max_tokens(monkeypatch):
    """#349: /api/webauthn/authenticate/* shares ALLOWED_IPS, auth_attempts lockout, and MAX_TOKENS eviction."""
    client = TestClient(main.app, client=("127.0.0.1", 54001))

    # 1. ALLOWED_IPS blocks unauthorized CF-Connecting-IP
    monkeypatch.setattr(main, "ALLOWED_IPS", "10.9.8.7")
    blocked = client.post(
        "/api/webauthn/authenticate/options",
        headers={"CF-Connecting-IP": "198.51.100.50", "X-Forwarded-Proto": "https"},
        json={"username": "admin"},
    )
    assert blocked.status_code == 403
    monkeypatch.setattr(main, "ALLOWED_IPS", "")

    # 2. Repeated failed assertions trigger 429 lockout for that IP
    with patch.object(routes_webauthn.webauthn_mgr, "verify_authentication", return_value=False):
        for _ in range(main.MAX_AUTH_ATTEMPTS):
            r = client.post(
                "/api/webauthn/authenticate/verify",
                headers={"CF-Connecting-IP": "198.51.100.51", "X-Forwarded-Proto": "https"},
                json={"username": "admin", "response": {"id": "bad"}},
            )
            assert r.status_code == 401
        locked = client.post(
            "/api/webauthn/authenticate/verify",
            headers={"CF-Connecting-IP": "198.51.100.51", "X-Forwarded-Proto": "https"},
            json={"username": "admin", "response": {"id": "bad"}},
        )
        assert locked.status_code == 429

    # 3. MAX_TOKENS eviction parity on successful Passkey auth
    monkeypatch.setattr(routes_webauthn, "MAX_TOKENS", 2, raising=False)
    monkeypatch.setattr(main, "MAX_TOKENS", 2)
    saved_tokens = dict(main.VALID_API_TOKENS)
    main.VALID_API_TOKENS.clear()
    try:
        main.VALID_API_TOKENS["tok_old"] = {"expires": 100.0, "user": "admin", "role": "admin", "prefix": ""}
        main.VALID_API_TOKENS["tok_newer"] = {"expires": 200.0, "user": "admin", "role": "admin", "prefix": ""}
        with patch.object(routes_webauthn.webauthn_mgr, "verify_authentication", return_value=True), patch(
            "routes_webauthn.save_tokens"
        ):
            ok = client.post(
                "/api/webauthn/authenticate/verify",
                headers={"X-Forwarded-Proto": "https"},
                json={"username": "admin", "passphrase": TEST_PASSPHRASE, "response": {"id": "cred-1"}},
            )
            assert ok.status_code == 200
            assert len(main.VALID_API_TOKENS) <= 2
            assert "tok_old" not in main.VALID_API_TOKENS
    finally:
        main.VALID_API_TOKENS.clear()
        main.VALID_API_TOKENS.update(saved_tokens)
