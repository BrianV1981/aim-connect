import os
import subprocess
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import main
import routes_webauthn


WORKTREE_ROOT = Path(__file__).resolve().parents[2]


def test_tailscale_ip_classifier_and_middleware_mode(monkeypatch):
    """#338: AIM_TAILSCALE_MODE=true permits Tailscale CGNAT/ULA IPs over WireGuard while rejecting plain LAN/WAN HTTP."""
    assert main.is_tailscale_client_ip("100.64.0.1") is True
    assert main.is_tailscale_client_ip("100.101.202.55") is True
    assert main.is_tailscale_client_ip("100.127.255.254") is True
    assert main.is_tailscale_client_ip("fd7a:115c:a1e0::1234") is True

    # Non-Tailscale IPs must NOT match CGNAT 100.64.0.0/10
    assert main.is_tailscale_client_ip("100.63.255.255") is False
    assert main.is_tailscale_client_ip("100.128.0.1") is False
    assert main.is_tailscale_client_ip("192.168.1.25") is False
    assert main.is_tailscale_client_ip("172.18.0.1") is False
    assert main.is_tailscale_client_ip("203.0.113.10") is False

    monkeypatch.setattr(main, "ALLOW_HTTP", False)
    monkeypatch.setenv("AIM_TAILSCALE_MODE", "true")

    # Tailscale client passes enforce_https -> reaches auth check (401, not 403 HTTPS required)
    ts_client = TestClient(main.app, client=("100.90.14.22", 52000))
    assert ts_client.get("/api/sessions").status_code == 401

    # Untrusted LAN HTTP client is STILL rejected with 403 HTTPS required!
    lan_client = TestClient(main.app, client=("192.168.1.44", 52000))
    blocked = lan_client.get("/api/sessions")
    assert blocked.status_code == 403
    assert "HTTPS required" in blocked.json()["detail"]


def test_webauthn_register_and_auth_origin_respects_x_forwarded_proto(monkeypatch):
    """#338: Passkey registration & verification behind `tailscale serve` (X-Forwarded-Proto: https) resolve https:// origin."""
    monkeypatch.delenv("WEBAUTHN_RP_ID", raising=False)
    monkeypatch.setattr(routes_webauthn, "WEBAUTHN_RP_ID", "")
    monkeypatch.setattr(main, "WEBAUTHN_RP_ID", "")
    client = TestClient(main.app)
    tok = "tok_ts_webauthn_338"
    main.VALID_API_TOKENS[tok] = {
        "expires": 9999999999,
        "user": "admin",
        "role": "admin",
        "prefix": "",
    }
    captured = {}

    def fake_verify_reg(user_key, resp_dict, rp_id, origin):
        captured["rp_id"] = rp_id
        captured["origin"] = origin
        return True

    try:
        with patch.object(routes_webauthn.webauthn_mgr, "verify_registration", side_effect=fake_verify_reg):
            res = client.post(
                "/api/webauthn/register/verify",
                headers={
                    "x-api-token": tok,
                    "host": "workstation.tail1234.ts.net",
                    "x-forwarded-proto": "https",
                },
                json={"response": {"id": "cred-1"}},
            )
            assert res.status_code == 200
            assert captured["rp_id"] == "workstation.tail1234.ts.net"
            assert captured["origin"] == "https://workstation.tail1234.ts.net"
    finally:
        main.VALID_API_TOKENS.pop(tok, None)


def test_tailscale_serve_helper_and_honest_docker_tooling(tmp_path):
    """#338: scripts/tailscale-serve.sh works hermetically; Dockerfile installs developer tooling; README states Docker vs host boundary."""
    ts_script = WORKTREE_ROOT / "scripts" / "tailscale-serve.sh"
    assert ts_script.is_file()
    assert ts_script.stat().st_mode & 0o111

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_ts = fake_bin / "tailscale"
    fake_ts.write_text(
        "#!/usr/bin/env bash\n"
        "if [ \"$1\" = \"ip\" ]; then echo '100.88.77.66'; exit 0; fi\n"
        "if [ \"$1\" = \"status\" ]; then echo 'workstation.tail99.ts.net'; exit 0; fi\n"
        "if [ \"$1\" = \"serve\" ]; then echo \"SERVE_ARGS:$*\"; exit 0; fi\n",
        encoding="utf-8",
    )
    fake_ts.chmod(0o755)

    env = os.environ.copy()
    env["PATH"] = f"{fake_bin}:{env.get('PATH', '')}"
    proc = subprocess.run(
        ["bash", str(ts_script), "status"],
        cwd=str(WORKTREE_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=8,
    )
    assert proc.returncode == 0, proc.stderr
    assert "100.88.77.66" in proc.stdout

    dockerfile = (WORKTREE_ROOT / "Dockerfile").read_text(encoding="utf-8")
    for tool in ("git", "ripgrep", "jq", "openssh-client", "/usr/local/bin/node", "npm"):
        assert tool in dockerfile, f"Dockerfile missing expected developer runtime tool: {tool}"

    compose = (WORKTREE_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "aim-tools-data:/app/.local" in compose

    readme = (WORKTREE_ROOT / "README.md").read_text(encoding="utf-8")
    assert "AIM_TAILSCALE_MODE=true" in readme
    assert "scripts/tailscale-serve.sh" in readme
    assert "isolated container" in readme.lower() or "inside the container" in readme.lower()
