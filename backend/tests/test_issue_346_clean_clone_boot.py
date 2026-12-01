import importlib
import os
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient


WORKTREE_ROOT = Path(__file__).resolve().parents[2]


def test_requirements_txt_declares_httpx_runtime_dependency():
    """#346: backend/requirements.txt must include httpx so fresh venv & Docker builds never crash on import."""
    reqs = (WORKTREE_ROOT / "backend" / "requirements.txt").read_text(encoding="utf-8")
    lines = [
        ln.strip().lower()
        for ln in reqs.splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    assert any(ln == "httpx" or ln.startswith(("httpx=", "httpx>", "httpx~")) for ln in lines)


def test_mode_a_boot_skips_hosted_router_imports_until_enabled(tmp_path):
    """#346: Mode A (AIM_ENABLE_HOSTED_MODULES=false) must boot cleanly without importing routes_joshua_analyst or routes_api."""
    env = os.environ.copy()
    env["AIM_ENABLE_HOSTED_MODULES"] = "false"
    env["AIM_AUTH_DIR"] = str(tmp_path / "auth")
    env["AIM_CONNECT_TEST"] = "1"
    env.pop("AIM_GATEWAY_SIGNING_SECRET", None)
    env.pop("LEADDEED_DOWNLOAD_SIGNING_SECRET", None)

    code = (
        "import sys, main\n"
        "from fastapi.testclient import TestClient\n"
        "assert 'routes_joshua_analyst' not in sys.modules, 'routes_joshua_analyst imported in Mode A'\n"
        "assert 'routes_api' not in sys.modules, 'routes_api imported in Mode A'\n"
        "client = TestClient(main.app)\n"
        "r = client.get('/api/health')\n"
        "assert r.status_code == 200 and r.json()['hosted_modules_enabled'] is False\n"
        "assert client.get('/api/joshua/bootstrap').status_code == 404\n"
        "assert client.post('/api/joshua/chat').status_code == 404\n"
        "assert client.get('/api/v1/leads').status_code == 404\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(WORKTREE_ROOT / "backend"),
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"Mode A isolated boot failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"


def test_env_example_comments_out_relative_workspace_and_placeholder_signing_secret():
    """#346: .env.example must comment out AIM_WORKSPACE and placeholder AIM_GATEWAY_SIGNING_SECRET."""
    env_example = (WORKTREE_ROOT / ".env.example").read_text(encoding="utf-8")
    active_lines = [
        ln.strip()
        for ln in env_example.splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    assert not any(ln.startswith("AIM_WORKSPACE=") for ln in active_lines)
    assert not any(ln.startswith("AIM_GATEWAY_SIGNING_SECRET=") for ln in active_lines)
    assert "# AIM_WORKSPACE=" in env_example
    assert "# AIM_GATEWAY_SIGNING_SECRET=" in env_example


def test_resolve_workspace_path_anchors_relative_paths_to_repo_root(monkeypatch, tmp_path):
    """#346: Relative AIM_WORKSPACE values resolve against AIM_CONNECT_ROOT even when cwd is backend/."""
    import main

    fake_root = tmp_path / "repo_root"
    fake_backend = fake_root / "backend"
    fake_backend.mkdir(parents=True)
    monkeypatch.chdir(fake_backend)

    assert main.resolve_workspace_path("", str(fake_root)) == str(fake_root / "workspace")
    assert main.resolve_workspace_path("workspace/", str(fake_root)) == str(fake_root / "workspace")
    assert main.resolve_workspace_path("./custom_ws", str(fake_root)) == str(fake_root / "custom_ws")

    abs_target = tmp_path / "external_workspace"
    assert main.resolve_workspace_path(str(abs_target), str(fake_root)) == str(abs_target)


def test_get_gateway_signing_secret_rejects_placeholders_fail_closed(monkeypatch):
    """#346: get_gateway_signing_secret() must reject PLACEHOLDER_GATEWAY_SECRETS everywhere."""
    import pytest
    from fastapi import HTTPException
    import dashboard_jwt
    import sandbox_smtp

    placeholder = "aim_connect_generate-a-64-char-hex-string-here"
    assert sandbox_smtp.get_gateway_signing_secret({"AIM_GATEWAY_SIGNING_SECRET": placeholder}) == ""
    assert sandbox_smtp.get_gateway_signing_secret({"AIM_GATEWAY_SIGNING_SECRET": "changeme"}) == ""
    assert sandbox_smtp.get_gateway_signing_secret({"LEADDEED_DOWNLOAD_SIGNING_SECRET": placeholder}) == ""

    # Placeholder primary must not shadow a valid legacy fallback secret
    real_legacy = "real_legacy_signing_secret_for_346_fallback"
    assert (
        sandbox_smtp.get_gateway_signing_secret(
            {
                "AIM_GATEWAY_SIGNING_SECRET": placeholder,
                "LEADDEED_DOWNLOAD_SIGNING_SECRET": real_legacy,
            }
        )
        == real_legacy
    )

    # dashboard_jwt fails closed when placeholder is set in os.environ
    monkeypatch.setenv("AIM_GATEWAY_SIGNING_SECRET", placeholder)
    monkeypatch.delenv("LEADDEED_DOWNLOAD_SIGNING_SECRET", raising=False)
    with pytest.raises(HTTPException) as exc:
        dashboard_jwt.verify_dashboard_jwt("eyJhbGciOiJIUzI1NiJ9.forged")
    assert exc.value.status_code in (401, 500)


def test_docker_compose_defaults_allow_http_false_and_container_bootstrap_prints(monkeypatch, tmp_path, capsys):
    """#346: docker-compose.yml defaults ALLOW_HTTP=${ALLOW_HTTP:-false}; container AIM_PRINT_BOOTSTRAP_CREDS=1 prints 1st-run creds without TTY."""
    compose = (WORKTREE_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "ALLOW_HTTP=${ALLOW_HTTP:-false}" in compose
    assert "ALLOW_HTTP=${ALLOW_HTTP:-true}" not in compose

    dockerfile = (WORKTREE_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "AIM_PRINT_BOOTSTRAP_CREDS=1" in dockerfile

    import main

    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("AIM_CONNECT_TEST", raising=False)
    monkeypatch.setenv("AIM_PRINT_BOOTSTRAP_CREDS", "1")
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    monkeypatch.setattr(main, "SECRET_FILE", str(tmp_path / "totp.secret"))
    monkeypatch.setattr(main, "PASSWORD_FILE", str(tmp_path / "password.hash"))
    monkeypatch.setattr(main, "PASSPHRASE_FILE", str(tmp_path / "passphrase.hash"))

    main.get_or_create_totp()
    main.get_or_create_password()
    main.get_or_create_passphrase()
    out = capsys.readouterr().out
    assert "TOTP SETUP" in out
    assert "PASSWORD SETUP" in out
    assert "PASSPHRASE SETUP" in out


def test_quickstart_checks_lsof_and_headless_boot_sources_env(tmp_path):
    """#346: quickstart.sh checks lsof & git; install-headless-boot.sh sources .env for AIM_MCP_DIR and CLOUDFLARED_CONFIG."""
    quickstart_txt = (WORKTREE_ROOT / "scripts" / "quickstart.sh").read_text(encoding="utf-8")
    assert "check_cmd lsof" in quickstart_txt
    assert "check_cmd git" in quickstart_txt

    fake_home = tmp_path / "home"
    fake_home.mkdir()
    env_file = tmp_path / ".env"
    env_file.write_text(
        'AIM_MCP_DIR="/opt/custom-aim-mcp"\n'
        'CLOUDFLARED_CONFIG="/etc/cloudflared/custom-tunnel.yml"\n',
        encoding="utf-8",
    )
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(fake_home),
        "XDG_CONFIG_HOME": str(fake_home / ".config"),
        "AIM_TMUX_CONF": str(fake_home / ".tmux.conf"),
        "AIM_ENV_FILE": str(env_file),
        "AIM_SKIP_SYSTEMCTL": "1",
    }
    proc = subprocess.run(
        ["bash", str(WORKTREE_ROOT / "scripts" / "install-headless-boot.sh"), "--install"],
        cwd=str(WORKTREE_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert proc.returncode == 0, proc.stderr
    mcp_unit = (fake_home / ".config" / "systemd" / "user" / "aim-mcp.service").read_text(encoding="utf-8")
    cf_unit = (fake_home / ".config" / "systemd" / "user" / "aim-cloudflared.service").read_text(encoding="utf-8")
    assert "/opt/custom-aim-mcp" in mcp_unit
    assert "/etc/cloudflared/custom-tunnel.yml" in cf_unit
