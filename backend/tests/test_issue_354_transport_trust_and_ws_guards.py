import os
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import main
import routes_auth


WORKTREE_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _clean_auth_state():
    saved_attempts = dict(main.auth_attempts)
    main.auth_attempts.clear()
    yield
    main.auth_attempts.clear()
    main.auth_attempts.update(saved_attempts)


def test_spoofed_x_forwarded_proto_from_untrusted_peer_is_rejected(monkeypatch):
    """#354: Untrusted LAN/WAN peers cannot bypass enforce_https by spoofing X-Forwarded-Proto: https."""
    monkeypatch.setattr(main, "ALLOW_HTTP", False)
    monkeypatch.delenv("AIM_TRUSTED_PROXIES", raising=False)
    monkeypatch.delenv("AIM_TAILSCALE_MODE", raising=False)

    attacker = TestClient(main.app, client=("203.0.113.55", 51000))
    resp = attacker.get(
        "/api/sessions",
        headers={
            "X-Forwarded-Proto": "https",
            "CF-Connecting-IP": "127.0.0.1",
            "X-Forwarded-For": "127.0.0.1",
        },
    )
    assert resp.status_code == 403
    assert "HTTPS required" in resp.json()["detail"]

    # Configured AIM_TRUSTED_PROXIES CIDR honors X-Forwarded-Proto: https
    monkeypatch.setenv("AIM_TRUSTED_PROXIES", "172.18.0.0/16")
    proxy_client = TestClient(main.app, client=("172.18.0.5", 51000))
    assert proxy_client.get("/api/sessions", headers={"X-Forwarded-Proto": "https"}).status_code == 401
    assert proxy_client.get("/api/sessions", headers={"X-Forwarded-Proto": "http"}).status_code == 403


def test_cloudflare_loopback_lockout_buckets_by_cf_connecting_ip(monkeypatch):
    """#354: Failed logins through cloudflared (127.0.0.1 + CF-Connecting-IP) lock out only that remote IP, never 127.0.0.1."""
    loopback_client = TestClient(main.app, client=("127.0.0.1", 52000))

    for _ in range(main.MAX_AUTH_ATTEMPTS):
        res = loopback_client.post(
            "/api/auth",
            headers={"CF-Connecting-IP": "198.51.100.99", "X-Forwarded-Proto": "https"},
            json={"token": "000000", "password": "wrong", "passphrase": "wrong"},
        )
        assert res.status_code == 401

    # Remote attacker IP is now locked out (429)
    locked = loopback_client.post(
        "/api/auth",
        headers={"CF-Connecting-IP": "198.51.100.99", "X-Forwarded-Proto": "https"},
        json={"token": "000000", "password": "wrong", "passphrase": "wrong"},
    )
    assert locked.status_code == 429

    # Direct local Operator (127.0.0.1) and a different remote user (198.51.100.100) are NOT locked out!
    local_res = loopback_client.post(
        "/api/auth",
        json={"token": "000000", "password": "wrong", "passphrase": "wrong"},
    )
    assert local_res.status_code == 401

    other_remote = loopback_client.post(
        "/api/auth",
        headers={"CF-Connecting-IP": "198.51.100.100", "X-Forwarded-Proto": "https"},
        json={"token": "000000", "password": "wrong", "passphrase": "wrong"},
    )
    assert other_remote.status_code == 401


def test_ws_and_ws_browser_enforce_https_origin_and_allowed_ips(monkeypatch):
    """#354: Both /ws and /ws/browser enforce TLS (ALLOW_HTTP=false), Origin allowlist, and ALLOWED_IPS."""
    monkeypatch.setattr(main, "ALLOW_HTTP", False)
    monkeypatch.delenv("AIM_TRUSTED_PROXIES", raising=False)

    # 1. Plaintext ws:// from untrusted WAN peer (even with spoofed X-Forwarded-Proto: https) rejected
    wan_client = TestClient(main.app, client=("203.0.113.88", 53000))
    for path in ("/ws", "/ws/browser"):
        with pytest.raises(WebSocketDisconnect) as exc:
            with wan_client.websocket_connect(path, headers={"X-Forwarded-Proto": "https"}) as ws:
                ws.receive_text()
        assert exc.value.code == 1008

    # 2. Cross-site Origin rejected on both /ws and /ws/browser (CSWSH defense)
    local_client = TestClient(main.app, client=("127.0.0.1", 53001))
    for path in ("/ws", "/ws/browser"):
        with pytest.raises(WebSocketDisconnect) as exc:
            with local_client.websocket_connect(
                path,
                headers={"Host": "aim.example.com", "Origin": "https://evil-attacker.example"},
            ) as ws:
                ws.receive_text()
        assert exc.value.code == 1008

    # 3. ALLOWED_IPS enforced on /ws/browser using resolved CF-Connecting-IP
    monkeypatch.setattr(main, "ALLOWED_IPS", "127.0.0.1,10.0.0.5")
    with pytest.raises(WebSocketDisconnect) as exc:
        with local_client.websocket_connect(
            "/ws/browser",
            headers={"CF-Connecting-IP": "198.51.100.200", "X-Forwarded-Proto": "https"},
        ) as ws:
            ws.receive_text()
    assert exc.value.code == 1008


def test_wsl_keepalive_ps1_and_sh_align_on_aim_connect_wsl_boot_onstart(tmp_path):
    """#354: install-wsl-keepalive.ps1 defaults to AIM-Connect-WSL-Boot (-AtStartup / ONSTART) and wsl-keepalive.sh cleans legacy AIM-WSL-Keepalive."""
    ps1_text = (WORKTREE_ROOT / "scripts" / "windows" / "install-wsl-keepalive.ps1").read_text(encoding="utf-8")
    assert '"AIM-Connect-WSL-Boot"' in ps1_text
    assert "-AtStartup" in ps1_text or "ONSTART" in ps1_text
    assert "AIM-WSL-Keepalive" in ps1_text  # Legacy cleanup preserved
    assert "onstart-task.installed" in ps1_text

    # Verify wsl-keepalive.sh off deletes both AIM-Connect-WSL-Boot and legacy AIM-WSL-Keepalive
    win_home = tmp_path / "win_home"
    (win_home / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup").mkdir(parents=True)
    schtasks_log = tmp_path / "schtasks.log"
    schtasks_bin = tmp_path / "schtasks.exe"
    schtasks_bin.write_text(
        f'#!/bin/bash\necho "$*" >> "{schtasks_log}"\nexit 0\n',
        encoding="utf-8",
    )
    schtasks_bin.chmod(0o755)

    env = {
        **os.environ,
        "AIM_WIN_HOME": str(win_home),
        "AIM_SKIP_WIN_EXEC": "1",
        "AIM_SCHTASKS_BIN": str(schtasks_bin),
        "AIM_KEEPALIVE_PROC_NAME": "aim_wsl_keepalive_sleep_test354",
    }
    res = subprocess.run(
        ["bash", str(WORKTREE_ROOT / "scripts" / "wsl-keepalive.sh"), "off"],
        cwd=str(WORKTREE_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert res.returncode == 0, res.stderr
    logged = schtasks_log.read_text(encoding="utf-8")
    assert "/Delete /TN AIM-Connect-WSL-Boot" in logged
    assert "/Delete /TN AIM-WSL-Keepalive" in logged
