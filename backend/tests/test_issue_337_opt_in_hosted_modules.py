import time
from pathlib import Path

from fastapi.testclient import TestClient

import main  # noqa: F401 — import main first per repo contract
from feature_flags import is_hosted_modules_enabled


WORKTREE_ROOT = Path(__file__).resolve().parents[2]


def test_env_example_defaults_hosted_modules_off():
    """#337: .env.example must explicitly set AIM_ENABLE_HOSTED_MODULES=false so fresh clones keep business routes off."""
    env_example = (WORKTREE_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "AIM_ENABLE_HOSTED_MODULES=false" in env_example


def test_is_hosted_modules_enabled_precedence():
    """#337: Unconfigured or placeholder env -> False; real gateway secret -> True unless flag explicitly false."""
    assert is_hosted_modules_enabled({}) is False
    assert is_hosted_modules_enabled({
        "AIM_GATEWAY_SIGNING_SECRET": "aim_connect_generate-a-64-char-hex-string-here",
    }) is False
    assert is_hosted_modules_enabled({
        "AIM_ENABLE_HOSTED_MODULES": "false",
        "AIM_GATEWAY_SIGNING_SECRET": "real_64_char_secret_value_1234567890",
        "LEADDEED_DOWNLOAD_SIGNING_SECRET": "legacy_real_secret_value_1234567890",
    }) is False
    assert is_hosted_modules_enabled({"AIM_ENABLE_HOSTED_MODULES": "true"}) is True
    assert is_hosted_modules_enabled({"AIM_ENABLE_ANALYST_MODULES": "1"}) is True
    assert is_hosted_modules_enabled({
        "AIM_GATEWAY_SIGNING_SECRET": "real_64_char_secret_value_1234567890",
    }) is True
    assert is_hosted_modules_enabled({
        "LEADDEED_DOWNLOAD_SIGNING_SECRET": "legacy_real_secret_value_1234567890",
    }) is True


def test_hosted_routes_return_404_when_disabled_while_personal_cockpit_stays_live(monkeypatch):
    """#337: Disabling hosted modules returns 404 on /api/joshua/*, /api/v1/leads, /api/fleet/sessions/*, and hosted seat routes."""
    monkeypatch.setenv("AIM_ENABLE_HOSTED_MODULES", "false")
    client = TestClient(main.app)

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["hosted_modules_enabled"] is False

    for method, path in (
        ("GET", "/api/v1/leads"),
        ("GET", "/api/joshua/bootstrap"),
        ("POST", "/api/joshua/chat"),
        ("GET", "/api/joshua/ready"),
        ("GET", "/api/fleet/sessions/agent-test"),
        ("GET", "/history/agent-test"),
        ("GET", "/download/agent-test"),
        ("POST", "/api/sandbox/email-relay"),
    ):
        resp = client.request(method, path)
        assert resp.status_code == 404, f"Expected 404 when disabled on {method} {path}, got {resp.status_code}"

    # Personal cockpit Integrations Vault (/api/integrations/*) remains active for admin
    admin_tok = "tok_admin_337"
    main.VALID_API_TOKENS[admin_tok] = {
        "expires": time.time() + 3600,
        "user": "admin",
        "role": "admin",
        "prefix": "",
    }
    try:
        integ = client.get("/api/integrations/aim-connect", headers={"x-api-token": admin_tok})
        assert integ.status_code == 200
    finally:
        main.VALID_API_TOKENS.pop(admin_tok, None)

    # Flipping AIM_ENABLE_HOSTED_MODULES=true immediately enables hosted routes (auth gate 401 instead of 404)
    monkeypatch.setenv("AIM_ENABLE_HOSTED_MODULES", "true")
    health_on = client.get("/api/health")
    assert health_on.json()["hosted_modules_enabled"] is True
    assert client.get("/api/joshua/bootstrap").status_code == 401
