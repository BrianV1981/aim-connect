"""Comprehensive TDD & live-isolation verification for #322:
- Phase 1: Supervised systemd --user units (aim-connect, aim-mcp, aim-cloudflared, aim-connect-boot),
  startup.sh / restart_server.sh routing with automatic tmux fallback, and daemon exclusion.
- Phase 2: Safe-Boot default (auto_restore_on_boot: false), GET /api/tmux/resurrect/snapshot,
  POST /api/tmux/resurrect/restore-selected (preserving #313 exact conversation IDs without mutating last),
  Home Safe Boot Recovery Card, and SelectiveRestoreModal.
- Phase 3: Pre-login WSL2 ONSTART Scheduled Task option in wsl-keepalive.sh with graceful non-elevated
  fallback, 100% reversible off, and docs/HEADLESS_BOOT_AND_RECOVERY.md.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import stat
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

import main
import pane_sessions as ps
import tmux_workspace_manager as twm

WORKTREE_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = WORKTREE_ROOT / "scripts"
SYSTEMD_DIR = SCRIPTS_DIR / "systemd"
STARTUP_SH = WORKTREE_ROOT / "startup.sh"
RESTART_SH = WORKTREE_ROOT / "backend" / "restart_server.sh"
BOOT_RESTORE_SH = SCRIPTS_DIR / "boot-restore.sh"
INSTALL_HEADLESS_SH = SCRIPTS_DIR / "install-headless-boot.sh"
WSL_KEEPALIVE_SH = SCRIPTS_DIR / "wsl-keepalive.sh"
RECOVERY_DOC = WORKTREE_ROOT / "docs" / "HEADLESS_BOOT_AND_RECOVERY.md"
TMUX_WS_UTILS_JS = WORKTREE_ROOT / "frontend" / "src" / "tmuxWorkspaceUtils.js"

AGY_EXACT_ID = "11111111-2222-4333-8444-555555555555"
OC_EXACT_ID = "ses_exact_322"


def _write_exe(path: Path, body: str) -> Path:
    path.write_text(f"#!/bin/bash\n{body}\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def _free_tcp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture
def admin_token():
    tok = "test-admin-token-322"
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 1800,
        "user": "admin",
        "role": "admin",
        "prefix": "",
    }
    yield tok
    main.VALID_API_TOKENS.pop(tok, None)


@pytest.fixture
def tenant_token():
    tok = "test-tenant-token-322"
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 1800,
        "user": "tenant@example.org",
        "role": "user",
        "prefix": "agent-tenant",
    }
    yield tok
    main.VALID_API_TOKENS.pop(tok, None)


@pytest.fixture
def iso_env(tmp_path, monkeypatch):
    monkeypatch.setenv("AIM_TMUX_SETTINGS_FILE", str(tmp_path / "tmux_settings.json"))
    monkeypatch.setenv("AIM_DASHBOARD_CONFIG_FILE", str(tmp_path / "dash.json"))
    monkeypatch.setenv("AIM_TMUX_CONF", str(tmp_path / ".tmux.conf"))
    monkeypatch.setenv("AIM_PANE_SESSIONS_FILE", str(tmp_path / "pane_sessions.json"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    return tmp_path


# ---------------------------------------------------------------------------
# Phase 1: Supervised systemd unit templates, installer, startup/restart routing
# ---------------------------------------------------------------------------


def test_systemd_unit_templates_and_reversible_installer(tmp_path):
    for unit_name in (
        "aim-connect.service",
        "aim-mcp.service",
        "aim-cloudflared.service",
        "aim-connect-boot.service",
    ):
        assert (SYSTEMD_DIR / unit_name).is_file(), f"Missing template {unit_name}"

    connect_unit = (SYSTEMD_DIR / "aim-connect.service").read_text(encoding="utf-8")
    assert "ExecStart=/bin/bash __REPO_ROOT__/startup.sh --foreground" in connect_unit
    assert "Restart=always" in connect_unit
    assert "RestartSec=2" in connect_unit
    assert "OOMPolicy=continue" in connect_unit

    mcp_unit = (SYSTEMD_DIR / "aim-mcp.service").read_text(encoding="utf-8")
    assert "ConditionPathExists=__AIM_MCP_DIR__/start_mcp.sh" in mcp_unit
    assert "Restart=always" in mcp_unit

    cf_unit = (SYSTEMD_DIR / "aim-cloudflared.service").read_text(encoding="utf-8")
    assert "ConditionPathExists=__CLOUDFLARED_CONFIG__" in cf_unit
    assert "Restart=always" in cf_unit

    fake_home = tmp_path / "home"
    fake_home.mkdir()
    tmux_conf = fake_home / ".tmux.conf"
    env = {
        **os.environ,
        "HOME": str(fake_home),
        "XDG_CONFIG_HOME": str(fake_home / ".config"),
        "AIM_TMUX_CONF": str(tmux_conf),
        "AIM_SKIP_SYSTEMCTL": "1",
    }

    install_res = subprocess.run(
        ["bash", str(INSTALL_HEADLESS_SH), "--install", "--configure-tmux"],
        cwd=str(WORKTREE_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert install_res.returncode == 0, install_res.stderr

    user_units = fake_home / ".config" / "systemd" / "user"
    for unit_name in (
        "aim-connect.service",
        "aim-mcp.service",
        "aim-cloudflared.service",
        "aim-connect-boot.service",
    ):
        rendered = user_units / unit_name
        assert rendered.is_file()
        assert "__REPO_ROOT__" not in rendered.read_text(encoding="utf-8")

    # Supervised mode omits ~cloudflared from @resurrect-processes so resurrect never duplicates tunnels
    conf_txt = tmux_conf.read_text(encoding="utf-8")
    assert "~cloudflared" not in conf_txt
    assert "~node ~python3" in conf_txt

    # --uninstall removes all 4 units cleanly
    uninstall_res = subprocess.run(
        ["bash", str(INSTALL_HEADLESS_SH), "--uninstall"],
        cwd=str(WORKTREE_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert uninstall_res.returncode == 0, uninstall_res.stderr
    for unit_name in (
        "aim-connect.service",
        "aim-mcp.service",
        "aim-cloudflared.service",
        "aim-connect-boot.service",
    ):
        assert not (user_units / unit_name).exists()


def test_startup_and_restart_route_via_systemd_when_installed_and_fallback_to_tmux(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls_log = tmp_path / "calls.log"
    calls_log.write_text("", encoding="utf-8")

    _write_exe(
        bin_dir / "systemctl",
        f"""
echo "systemctl $*" >> "{calls_log}"
if [ "$2" = "is-active" ]; then
    exit 1
fi
if [ "$2" = "show" ]; then
    echo "0"
    exit 0
fi
exit 0
""",
    )
    _write_exe(bin_dir / "lsof", "exit 1")
    _write_exe(bin_dir / "pgrep", "exit 1")
    _write_exe(
        bin_dir / "tmux",
        f"""
echo "tmux $*" >> "{calls_log}"
if [ "$1" = "has-session" ]; then
    exit 1
fi
exit 0
""",
    )

    fake_home = tmp_path / "home"
    user_units = fake_home / ".config" / "systemd" / "user"
    user_units.mkdir(parents=True)
    mcp_dir = fake_home / "aim-mcp"
    mcp_dir.mkdir()
    _write_exe(mcp_dir / "start_mcp.sh", "exit 0")
    cf_cfg = fake_home / "cloudflared.yml"
    cf_cfg.write_text("tunnel: demo\n", encoding="utf-8")

    base_env = {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
        "HOME": str(fake_home),
        "XDG_CONFIG_HOME": str(fake_home / ".config"),
        "AIM_MCP_DIR": str(mcp_dir),
        "CLOUDFLARED_CONFIG": str(cf_cfg),
        "AIM_PORT": "18999",
    }

    # 1. Fallback mode (no aim-connect.service installed) -> uses tmux aim-connect-workspace
    fallback_res = subprocess.run(
        ["bash", str(STARTUP_SH)],
        cwd=str(WORKTREE_ROOT),
        env=base_env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert fallback_res.returncode == 0, fallback_res.stderr
    fallback_calls = calls_log.read_text(encoding="utf-8")
    assert "tmux new-session -d -s aim-connect-workspace" in fallback_calls
    assert "systemctl --user start" not in fallback_calls

    # 2. Supervised mode (units installed + systemctl active) -> routes startup.sh & restart_server.sh via systemctl --user
    calls_log.write_text("", encoding="utf-8")
    for unit_name in ("aim-connect.service", "aim-mcp.service", "aim-cloudflared.service"):
        (user_units / unit_name).write_text("[Unit]\n", encoding="utf-8")

    sup_env = {**base_env, "AIM_FAKE_SYSTEMCTL_ACTIVE": "1"}
    sup_startup = subprocess.run(
        ["bash", str(STARTUP_SH)],
        cwd=str(WORKTREE_ROOT),
        env=sup_env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert sup_startup.returncode == 0, sup_startup.stderr
    sup_calls = calls_log.read_text(encoding="utf-8").splitlines()
    assert "systemctl --user start aim-connect.service" in sup_calls
    assert "systemctl --user start aim-mcp.service" in sup_calls
    assert "systemctl --user start aim-cloudflared.service" in sup_calls
    assert not any("aim-connect-workspace" in c for c in sup_calls)

    calls_log.write_text("", encoding="utf-8")
    sup_restart = subprocess.run(
        ["bash", str(RESTART_SH)],
        cwd=str(WORKTREE_ROOT),
        env=sup_env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert sup_restart.returncode == 0, sup_restart.stderr
    restart_calls = calls_log.read_text(encoding="utf-8").splitlines()
    assert "systemctl --user restart aim-connect.service" in restart_calls
    assert not any("aim-cloudflared.service" in c for c in restart_calls)
    assert not any("aim-mcp.service" in c for c in restart_calls)


def test_live_systemd_supervision_survives_tmux_kill_server_and_auto_restarts_uvicorn(tmp_path):
    """Acceptance Criteria #1 & #2: Real systemd --user supervision on an isolated port + isolated tmux -L socket."""
    if not shutil.which("systemctl") or not shutil.which("systemd-run"):
        pytest.skip("systemd user manager not available in this container")
    probe = subprocess.run(["systemctl", "--user", "show-environment"], capture_output=True, text=True)
    if probe.returncode != 0:
        pytest.skip("systemd --user bus inactive in this environment")

    port = _free_tcp_port()
    unit_name = f"aim-connect-test322-{os.getpid()}"
    auth_dir = tmp_path / "auth_state"
    auth_dir.mkdir(mode=0o700)
    tmux_sock = f"aim322_{os.getpid()}"
    active_venv = Path(sys.prefix)
    python_bin_dir = active_venv / "bin"

    try:
        start_cmd = [
            "systemd-run",
            "--user",
            "--unit",
            unit_name,
            "-p",
            "Restart=always",
            "-p",
            "RestartSec=1",
            "-p",
            "OOMPolicy=continue",
            f"--setenv=PATH={python_bin_dir}:/usr/local/bin:/usr/bin:/bin",
            f"--setenv=AIM_VENV_DIR={active_venv}",
            "--setenv=AIM_HOST=127.0.0.1",
            f"--setenv=AIM_PORT={port}",
            f"--setenv=AIM_AUTH_DIR={auth_dir}",
            "--setenv=AIM_CONNECT_TEST=1",
            "/bin/bash",
            str(STARTUP_SH),
            "--foreground",
        ]
        res = subprocess.run(start_cmd, capture_output=True, text=True, timeout=10)
        assert res.returncode == 0, res.stderr

        health_url = f"http://127.0.0.1:{port}/api/health"
        pid_1 = 0
        for _ in range(40):
            try:
                with urllib.request.urlopen(health_url, timeout=1.0) as resp:
                    if resp.status == 200:
                        mp = subprocess.run(
                            ["systemctl", "--user", "show", "-p", "MainPID", "--value", f"{unit_name}.service"],
                            capture_output=True,
                            text=True,
                        )
                        pid_1 = int(mp.stdout.strip() or "0")
                        if pid_1 > 0:
                            break
            except Exception:
                pass
            time.sleep(0.2)
        assert pid_1 > 0, "Supervised foreground Uvicorn did not become healthy"

        # Acceptance Criterion #1: Spin up & kill an entire tmux server; supervised Uvicorn stays online on same PID
        subprocess.run(["tmux", "-L", tmux_sock, "-f", "/dev/null", "new-session", "-d", "-s", "work-a"], check=True)
        subprocess.run(["tmux", "-L", tmux_sock, "kill-server"], check=True)
        with urllib.request.urlopen(health_url, timeout=2.0) as resp:
            assert resp.status == 200
        mp_after_tmux_kill = int(
            subprocess.run(
                ["systemctl", "--user", "show", "-p", "MainPID", "--value", f"{unit_name}.service"],
                capture_output=True,
                text=True,
            ).stdout.strip()
            or "0"
        )
        assert mp_after_tmux_kill == pid_1

        # Acceptance Criterion #2: Kill Uvicorn PID; systemd Restart=always brings up a new PID within ~2-3s
        os.kill(pid_1, signal.SIGKILL)
        pid_2 = 0
        for _ in range(35):
            time.sleep(0.2)
            try:
                with urllib.request.urlopen(health_url, timeout=1.0) as resp:
                    if resp.status == 200:
                        cand = int(
                            subprocess.run(
                                ["systemctl", "--user", "show", "-p", "MainPID", "--value", f"{unit_name}.service"],
                                capture_output=True,
                                text=True,
                            ).stdout.strip()
                            or "0"
                        )
                        if cand > 0 and cand != pid_1:
                            pid_2 = cand
                            break
            except Exception:
                pass
        assert pid_2 > 0 and pid_2 != pid_1, "systemd did not auto-restart Uvicorn after SIGKILL"
    finally:
        subprocess.run(["tmux", "-L", tmux_sock, "kill-server"], capture_output=True)
        subprocess.run(["systemctl", "--user", "stop", f"{unit_name}.service"], capture_output=True)
        subprocess.run(["systemctl", "--user", "reset-failed", f"{unit_name}.service"], capture_output=True)


# ---------------------------------------------------------------------------
# Phase 2: Safe-Boot default, snapshot inspection, selective restore + #313 IDs
# ---------------------------------------------------------------------------


def test_safe_boot_defaults_auto_restore_on_boot_to_false(iso_env, tmp_path):
    cfg = twm.load_tmux_settings()
    assert cfg["auto_restore_on_boot"] is False

    # boot-restore.sh with no ~/.aim_tmux_settings.json file defaults to Safe Mode (skips restore.sh)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls_log = tmp_path / "boot_calls.log"
    calls_log.write_text("", encoding="utf-8")
    _write_exe(bin_dir / "tmux", f'echo "tmux $*" >> "{calls_log}"\nexit 1')
    restore_sh = _write_exe(tmp_path / "restore.sh", f'echo "restore" >> "{calls_log}"')
    startup_sh = _write_exe(tmp_path / "startup.sh", f'echo "startup" >> "{calls_log}"')
    last_snap = tmp_path / "last"
    last_snap.write_text("pane\taim-alpha\t0\n", encoding="utf-8")

    env = {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
        "AIM_RESURRECT_RESTORE_SCRIPT": str(restore_sh),
        "AIM_RESURRECT_LAST_FILE": str(last_snap),
        "AIM_TMUX_SETTINGS_FILE": str(tmp_path / "nonexistent_settings.json"),
        "AIM_STARTUP_SCRIPT": str(startup_sh),
    }
    res = subprocess.run(["bash", str(BOOT_RESTORE_SH)], cwd=str(WORKTREE_ROOT), env=env, capture_output=True, text=True, timeout=10)
    assert res.returncode == 0, res.stderr
    assert "Safe Boot active" in res.stdout
    calls = calls_log.read_text(encoding="utf-8")
    assert "restore" not in calls
    assert "startup" in calls


def test_snapshot_and_selective_restore_endpoints_exclude_daemons_and_preserve_exact_ids(
    iso_env, tmp_path, monkeypatch, admin_token, tenant_token
):
    rdir = tmp_path / "resurrect_scripts"
    rdir.mkdir()
    (rdir / "save.sh").write_text("#!/bin/bash\n", encoding="utf-8")
    restore_sh = _write_exe(rdir / "restore.sh", "exit 0")

    user_units = iso_env / ".config" / "systemd" / "user"
    user_units.mkdir(parents=True)
    (user_units / "aim-connect.service").write_text("[Unit]\n", encoding="utf-8")

    sample_last = (
        "pane\taim-alpha\t0\t1\t:*\t0\thost\t:/tmp/aim-alpha\t1\tagy.real\t:agy.real -c\n"
        "pane\taim-culprit\t0\t1\t:*\t0\thost\t:/tmp/aim-culprit\t1\topencode\t:opencode -c\n"
        "pane\taim-connect-workspace\t0\t0\t:-\t0\thost\t:/tmp/connect/backend\t1\tpython3\t:python3 uvicorn main:app --port 8000\n"
        "pane\taim-connect-workspace\t1\t0\t:\t0\thost\t:/tmp/mcp\t1\tpython3\t:./start_mcp.sh\n"
        "pane\taim-connect-workspace\t2\t0\t:\t0\thost\t:/tmp/connect\t1\tcloudflared\t:cloudflared tunnel run\n"
        "window\taim-alpha\t0\t:agy\t1\t:*\tc8de,89x38,0,0,1\t:\n"
        "window\taim-culprit\t0\t:oc\t1\t:*\t5eff,39x26,0,0,2\t:\n"
        "window\taim-connect-workspace\t0\t:servers\t0\t:-\tad42,191x40,0,0,3\toff\n"
        "state\taim-culprit\taim-alpha\n"
    )
    last_file = tmp_path / "last"
    last_file.write_text(sample_last, encoding="utf-8")

    ps.write_manifest(
        {
            "version": 1,
            "captured_at": 100.0,
            "panes": {
                "aim-alpha:0.0": {"harness": "agy", "cwd": "/tmp/aim-alpha", "session_id": AGY_EXACT_ID, "source": "open-file"},
                "aim-culprit:0.0": {"harness": "opencode", "cwd": "/tmp/aim-culprit", "session_id": OC_EXACT_ID, "source": "store-recent"},
            },
        }
    )

    monkeypatch.setenv("AIM_TMUX_RESURRECT_DIR", str(rdir))
    monkeypatch.setenv("AIM_TMUX_RESURRECT_LAST", str(last_file))

    client = TestClient(main.app)

    # Tenant rejected with 403
    assert client.get("/api/tmux/resurrect/snapshot", headers={"x-api-token": tenant_token}).status_code == 403
    assert (
        client.post(
            "/api/tmux/resurrect/restore-selected",
            json={"sessions": ["aim-alpha"]},
            headers={"x-api-token": tenant_token},
        ).status_code
        == 403
    )

    with patch("tmux_workspace_manager.get_active_tmux_hierarchy", return_value={}):
        snap_resp = client.get("/api/tmux/resurrect/snapshot", headers={"x-api-token": admin_token})
    assert snap_resp.status_code == 200
    snap = snap_resp.json()
    assert snap["supervised_systemd"] is True
    assert snap["saved_session_count"] == 2
    assert snap["exact_pane_count"] == 2
    assert [s["session_name"] for s in snap["sessions"]] == ["aim-alpha", "aim-culprit"]
    assert snap["sessions"][0]["agents"] == ["agy"]
    assert snap["sessions"][0]["panes"][0]["session_id"] == AGY_EXACT_ID

    # Selective restore of ONLY aim-alpha (skipping aim-culprit & excluding supervised daemons)
    captured_staged_tsv = {}

    def _capture_popen(cmd, *args, **kwargs):
        shell_str = cmd[2]
        # Extract stage_dir from `@resurrect-dir <stage_dir>` before background rm -rf
        for tok in shell_str.split():
            cleaned = tok.strip("'\"")
            if "aim_resurrect_stage_" in cleaned and Path(cleaned, "last").is_file():
                captured_staged_tsv["last"] = Path(cleaned, "last").read_text(encoding="utf-8")
                shutil.rmtree(cleaned, ignore_errors=True)
                break
        return MagicMock()

    with (
        patch("tmux_workspace_manager.subprocess.run", return_value=MagicMock(returncode=1)),
        patch("tmux_workspace_manager.subprocess.Popen", side_effect=_capture_popen),
    ):
        sel_resp = client.post(
            "/api/tmux/resurrect/restore-selected",
            json={"sessions": ["aim-alpha"]},
            headers={"x-api-token": admin_token},
        )
    assert sel_resp.status_code == 200
    sel_body = sel_resp.json()
    assert sel_body["status"] == "restoring"
    assert sel_body["bootstrapped_daemon"] is True
    assert sel_body["restored_sessions"] == ["aim-alpha"]
    assert sel_body["exact_pane_count"] == 1
    assert sel_body["agent_pane_count"] == 1

    staged = captured_staged_tsv["last"]
    assert "pane\taim-alpha\t" in staged
    assert "window\taim-alpha\t" in staged
    assert "aim-culprit" not in staged
    assert "aim-connect-workspace" not in staged
    assert "cloudflared" not in staged
    assert "state\taim-culprit" not in staged

    # Real snapshot file on disk must remain 100% untouched so aim-culprit can still be inspected later
    assert last_file.read_text(encoding="utf-8") == sample_last


def test_live_isolated_tmux_selective_restore_preserves_313_exact_conversation_and_skips_daemons(tmp_path):
    """Acceptance Criteria #3 & #4: Live isolated `tmux -L` selective restore with real tmux-resurrect."""
    real_restore = Path.home() / ".tmux" / "plugins" / "tmux-resurrect" / "scripts" / "restore.sh"
    if not real_restore.is_file() or not shutil.which("tmux"):
        pytest.skip("tmux-resurrect not installed in test environment")

    sock = f"aim322_sel_{os.getpid()}"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    launched_log = tmp_path / "launched_agents.log"
    launched_log.write_text("", encoding="utf-8")

    for agent_name in ("agy", "opencode", "cloudflared"):
        _write_exe(
            fake_bin / agent_name,
            f'echo "{agent_name} $*" >> "{launched_log}"\nexec sleep 30',
        )

    repo_good = tmp_path / "repo-good"
    repo_bad = tmp_path / "repo-bad"
    repo_good.mkdir()
    repo_bad.mkdir()

    manifest_file = tmp_path / "pane_sessions.json"
    manifest_file.write_text(
        json.dumps(
            {
                "version": 1,
                "captured_at": time.time(),
                "panes": {
                    "aim-good:0.0": {
                        "harness": "agy",
                        "cwd": str(repo_good),
                        "session_id": AGY_EXACT_ID,
                        "source": "open-file",
                    },
                    "aim-culprit:0.0": {
                        "harness": "opencode",
                        "cwd": str(repo_bad),
                        "session_id": OC_EXACT_ID,
                        "source": "open-file",
                    },
                },
            }
        ),
        encoding="utf-8",
    )

    raw_snapshot = (
        f"pane\taim-good\t0\t1\t:*\t0\ttitle\t:{repo_good}\t1\tagy\t:agy -c\n"
        f"pane\taim-culprit\t0\t1\t:*\t0\ttitle\t:{repo_bad}\t1\topencode\t:opencode -c\n"
        f"pane\taim-connect-workspace\t0\t1\t:*\t0\ttitle\t:{repo_good}\t1\tcloudflared\t:cloudflared tunnel run\n"
        "window\taim-good\t0\t:agy\t1\t:*\tc8de,80x24,0,0,1\t:\n"
        "window\taim-culprit\t0\t:opencode\t1\t:*\t5eff,80x24,0,0,2\t:\n"
        "window\taim-connect-workspace\t0\t:cloudflared\t1\t:*\tbbe4,80x24,0,0,3\t:\n"
    )
    filtered_tsv, kept = twm.filter_resurrect_snapshot_text(
        raw_snapshot,
        selected_sessions={"aim-good"},
        exclude_daemons=True,
    )
    assert kept == ["aim-good"]

    stage_dir = tmp_path / "resurrect_stage"
    stage_dir.mkdir()
    (stage_dir / "last").write_text(filtered_tsv, encoding="utf-8")

    iso_settings = tmp_path / "tmux_settings.json"
    iso_settings.write_text(json.dumps({"skip_permissions": False}), encoding="utf-8")
    resume_py = WORKTREE_ROOT / "scripts" / "aim_pane_resume.py"
    tmux_conf = tmp_path / "tmux.conf"
    rule_env = f"AIM_PANE_SESSIONS_FILE={manifest_file} AIM_TMUX_SETTINGS_FILE={iso_settings} PATH={fake_bin}:$PATH"
    tmux_conf.write_text(
        f"set -g @resurrect-dir '{stage_dir}'\n"
        f"set -g @resurrect-processes '\"~agy->{rule_env} python3 {resume_py} agy\" "
        f"\"~opencode->{rule_env} python3 {resume_py} opencode\" ~node ~python3'\n",
        encoding="utf-8",
    )

    env = {
        **os.environ,
        "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
        "AIM_PANE_SESSIONS_FILE": str(manifest_file),
        "AIM_TMUX_SETTINGS_FILE": str(iso_settings),
    }

    try:
        subprocess.run(
            ["tmux", "-L", sock, "-f", str(tmux_conf), "new-session", "-d", "-s", "aim_restore_tmp"],
            env=env,
            check=True,
            timeout=10,
        )
        subprocess.run(
            ["tmux", "-L", sock, "run-shell", str(real_restore)],
            env=env,
            check=True,
            timeout=15,
        )
        subprocess.run(["tmux", "-L", sock, "kill-session", "-t", "aim_restore_tmp"], env=env, capture_output=True)

        # Wait up to 4s for aim_pane_resume.py to exec fake agy
        launched = ""
        for _ in range(20):
            launched = launched_log.read_text(encoding="utf-8")
            if f"agy --conversation {AGY_EXACT_ID}" in launched:
                break
            time.sleep(0.2)

        ls_out = subprocess.run(
            ["tmux", "-L", sock, "list-sessions", "-F", "#{session_name}"],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.splitlines()

        assert ls_out == ["aim-good"]
        assert f"agy --conversation {AGY_EXACT_ID}" in launched
        assert "opencode" not in launched
        assert "cloudflared" not in launched
    finally:
        subprocess.run(["tmux", "-L", sock, "kill-server"], capture_output=True)


# ---------------------------------------------------------------------------
# Phase 3: WSL2 ONSTART pre-login Scheduled Task, graceful fallback, & docs
# ---------------------------------------------------------------------------


def test_wsl_keepalive_onstart_registration_graceful_fallback_and_full_revert(tmp_path):
    win_home = tmp_path / "win_user"
    startup_dir = win_home / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    startup_dir.mkdir(parents=True)
    wsl_cfg = win_home / ".wslconfig"
    wsl_cfg.write_text("[wsl2]\r\nnetworkingMode=mirrored\r\n", encoding="utf-8")

    schtasks_log = tmp_path / "schtasks.log"
    schtasks_log.write_text("", encoding="utf-8")
    mock_schtasks_fail = _write_exe(tmp_path / "schtasks_denied.sh", f'echo "denied $*" >> "{schtasks_log}"\nexit 1')
    mock_schtasks_ok = _write_exe(tmp_path / "schtasks_ok.sh", f'echo "ok $*" >> "{schtasks_log}"\nexit 0')

    proc_name = f"aim_wsl_keepalive_test322_{os.getpid()}"
    base_env = {
        **os.environ,
        "AIM_WIN_HOME": str(win_home),
        "AIM_SKIP_WIN_EXEC": "1",
        "AIM_WSL_DISTRO": "Ubuntu",
        "AIM_KEEPALIVE_PROC_NAME": proc_name,
    }

    try:
        # 1. Non-elevated fallback: schtasks fails -> exits 0, shell:startup active, windows_onstart_task_installed=False
        res_fallback = subprocess.run(
            ["bash", str(WSL_KEEPALIVE_SH), "on", "--onstart"],
            cwd=str(WORKTREE_ROOT),
            env={**base_env, "AIM_SCHTASKS_BIN": str(mock_schtasks_fail)},
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert res_fallback.returncode == 0, res_fallback.stderr
        assert "requires Administrator elevation" in res_fallback.stdout

        st_fb = json.loads(
            subprocess.run(
                ["bash", str(WSL_KEEPALIVE_SH), "status", "--json"],
                cwd=str(WORKTREE_ROOT),
                env=base_env,
                capture_output=True,
                text=True,
                timeout=10,
            ).stdout
        )
        assert st_fb["wsl_always_on_enabled"] is True
        assert st_fb["windows_startup_installed"] is True
        assert st_fb["windows_onstart_task_installed"] is False

        # 2. Elevated success: schtasks succeeds -> windows_onstart_task_installed=True
        res_ok = subprocess.run(
            ["bash", str(WSL_KEEPALIVE_SH), "on", "--onstart"],
            cwd=str(WORKTREE_ROOT),
            env={**base_env, "AIM_SCHTASKS_BIN": str(mock_schtasks_ok)},
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert res_ok.returncode == 0, res_ok.stderr
        st_ok = json.loads(
            subprocess.run(
                ["bash", str(WSL_KEEPALIVE_SH), "status", "--json"],
                cwd=str(WORKTREE_ROOT),
                env=base_env,
                capture_output=True,
                text=True,
                timeout=10,
            ).stdout
        )
        assert st_ok["windows_onstart_task_installed"] is True
        assert st_ok["windows_onstart_task_name"] == "AIM-Connect-WSL-Boot"
        assert "/SC ONSTART" in schtasks_log.read_text(encoding="utf-8")

        # 3. Full revert (`off`) removes ONSTART task, Startup VBS, handle, and vmIdleTimeout=-1
        res_off = subprocess.run(
            ["bash", str(WSL_KEEPALIVE_SH), "off"],
            cwd=str(WORKTREE_ROOT),
            env={**base_env, "AIM_SCHTASKS_BIN": str(mock_schtasks_ok)},
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert res_off.returncode == 0, res_off.stderr
        assert "/Delete /TN AIM-Connect-WSL-Boot" in schtasks_log.read_text(encoding="utf-8")

        st_off = json.loads(
            subprocess.run(
                ["bash", str(WSL_KEEPALIVE_SH), "status", "--json"],
                cwd=str(WORKTREE_ROOT),
                env=base_env,
                capture_output=True,
                text=True,
                timeout=10,
            ).stdout
        )
        assert st_off["wsl_always_on_enabled"] is False
        assert st_off["windows_startup_installed"] is False
        assert st_off["windows_onstart_task_installed"] is False
        assert st_off["wsl_keepalive_running"] is False
    finally:
        subprocess.run(["pkill", "-f", f"^{proc_name}"], capture_output=True)


def test_frontend_safe_boot_card_logic_and_recovery_docs():
    assert RECOVERY_DOC.is_file()
    doc_txt = RECOVERY_DOC.read_text(encoding="utf-8")
    assert "loginctl enable-linger" in doc_txt
    assert "AIM-Connect-WSL-Boot" in doc_txt
    assert "Tailscale" in doc_txt

    node_script = f"""
import assert from 'node:assert/strict';
import {{
  shouldShowSafeBootRecoveryCard,
  describeResurrectRestoreResult,
}} from {json.dumps(TMUX_WS_UTILS_JS.as_uri())};

// 1. Supervised Safe Boot: 0 tmux sessions, 8 saved sessions -> show card
assert.equal(
  shouldShowSafeBootRecoveryCard({{
    sessions: [],
    fleet: [],
    resurrectStatus: {{ installed: true, saved_session_count: 8 }},
  }}),
  true
);

// 2. Tmux fallback Safe Boot: only aim-connect-workspace service session -> show card
assert.equal(
  shouldShowSafeBootRecoveryCard({{
    sessions: ['aim-connect-workspace'],
    fleet: [{{ session_name: 'aim-connect-workspace', vessel: 'service' }}],
    resurrectStatus: {{ installed: true, saved_session_count: 5 }},
  }}),
  true
);

// 3. Once any user/agent session is live -> hide card
assert.equal(
  shouldShowSafeBootRecoveryCard({{
    sessions: ['aim-connect-workspace', 'aim-joshua'],
    fleet: [{{ session_name: 'aim-joshua', vessel: 'opencode' }}],
    resurrectStatus: {{ installed: true, saved_session_count: 5 }},
  }}),
  false
);

// 4. Selective restore toast message
const msg = describeResurrectRestoreResult({{
  bootstrapped_daemon: true,
  restored_session_count: 3,
  agent_pane_count: 2,
  exact_pane_count: 2,
}});
assert.match(msg, /restoring 3 selected session/);
assert.match(msg, /2\\/2 agent pane/);
console.log('NODE_SAFE_BOOT_OK');
"""
    proc = subprocess.run(["node", "--input-type=module", "-e", node_script], capture_output=True, text=True, timeout=10)
    assert proc.returncode == 0, proc.stderr
    assert "NODE_SAFE_BOOT_OK" in proc.stdout
