import os
import stat
import subprocess
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import tmux_workspace_manager as twm

WORKTREE_ROOT = Path(__file__).resolve().parents[2]
BOOT_RESTORE_SH = WORKTREE_ROOT / "scripts" / "boot-restore.sh"


def _write_exe(path: Path, body: str) -> None:
    path.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def test_restore_command_avoids_synchronous_run_shell_and_uses_timeout_and_exit_trap(tmp_path):
    """#364: Restore runner must avoid synchronous `tmux run-shell` deadlock, cap runtime with `timeout`, and install an EXIT trap."""
    restore_sh = tmp_path / "restore.sh"
    restore_sh.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    stage_dir = tmp_path / "aim_resurrect_stage_test"
    stage_dir.mkdir()

    cmd = twm._build_staged_restore_shell_cmd(
        restore_sh,
        stage_dir,
        bootstrap_dead_server=True,
        wait_seconds=1,
        timeout_seconds=15,
    )
    assert "tmux run-shell" not in cmd
    assert "#{socket_path}" in cmd
    assert "timeout -k 5 15" in cmd
    assert "trap " in cmd and " EXIT" in cmd
    assert "display-message" in cmd


def test_hung_restore_script_and_spinner_are_terminated_by_timeout_and_cleaned_up(tmp_path):
    """#364 Live Proof: A hung restore.sh + infinite tmux_spinner.sh child is killed on timeout and stage_dir/@resurrect-dir are cleaned."""
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    tmux_log = tmp_path / "tmux_calls.log"
    tmux_log.write_text("", encoding="utf-8")
    spinner_pid_file = tmp_path / "spinner.pid"

    _write_exe(
        fake_bin / "tmux",
        f'''echo "$*" >> "{tmux_log}"
if [ "$1" = "display-message" ] && [ "$2" = "-p" ]; then
  echo "/tmp/tmux-fake/default"
  exit 0
fi
if [ "$1" = "show-option" ]; then
  echo ""
  exit 0
fi
exit 0
''',
    )

    spinner_sh = tmp_path / "tmux_spinner.sh"
    _write_exe(
        spinner_sh,
        '''while true; do
  tmux display-message " / Restoring..."
  sleep 0.1
done
''',
    )

    hung_restore = tmp_path / "restore.sh"
    _write_exe(
        hung_restore,
        f'''"{spinner_sh}" &
echo "$!" > "{spinner_pid_file}"
sleep 60
''',
    )

    stage_dir = tmp_path / "aim_resurrect_stage_hung"
    stage_dir.mkdir()
    (stage_dir / "last").write_text("pane\tdemo\t0\n", encoding="utf-8")

    cmd = twm._build_staged_restore_shell_cmd(
        hung_restore,
        stage_dir,
        bootstrap_dead_server=False,
        wait_seconds=0,
        timeout_seconds=2,
    )

    t0 = time.monotonic()
    res = subprocess.run(
        ["bash", "-c", cmd],
        env={**os.environ, "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}"},
        capture_output=True,
        text=True,
        timeout=12,
    )
    elapsed = time.monotonic() - t0
    assert res.returncode == 0
    assert elapsed < 8.0, f"Hung restore took too long ({elapsed:.2f}s)"
    assert not stage_dir.exists(), "Temporary stage_dir must be removed by EXIT trap even after timeout"

    assert spinner_pid_file.is_file(), "Fake spinner should have started"
    spid = int(spinner_pid_file.read_text(encoding="utf-8").strip())
    # Give kernel a brief moment to reap the process group
    alive = True
    for _ in range(15):
        try:
            os.kill(spid, 0)
            time.sleep(0.1)
        except ProcessLookupError:
            alive = False
            break
    assert not alive, f"Background tmux_spinner.sh child PID {spid} survived timeout!"

    calls_txt = tmux_log.read_text(encoding="utf-8")
    assert "set-option -gu @resurrect-dir" in calls_txt
    assert "display-message -d " in calls_txt


def test_restore_tmux_workspace_live_server_also_uses_guarded_runner(tmp_path, monkeypatch):
    """#364: Even when tmux is already running with no daemon panes, restore_tmux_workspace must not use bare `tmux run-shell`."""
    rdir = tmp_path / "resurrect"
    rdir.mkdir()
    restore_sh = rdir / "restore.sh"
    _write_exe(restore_sh, "exit 0\n")
    last_file = tmp_path / "last"
    last_file.write_text("pane\taim-alpha\t0\t1\t:*\t0\ttitle\t:/tmp\t1\tbash\t:bash\n", encoding="utf-8")

    monkeypatch.setenv("AIM_TMUX_RESURRECT_DIR", str(rdir))
    monkeypatch.setenv("AIM_TMUX_RESURRECT_LAST", str(last_file))

    popen_cmds: list[list[str]] = []

    def _fake_popen(cmd, *args, **kwargs):
        popen_cmds.append(list(cmd))
        return MagicMock()

    with (
        patch("tmux_workspace_manager.is_supervised_systemd_installed", return_value=False),
        patch("tmux_workspace_manager.subprocess.run", return_value=MagicMock(returncode=0)),
        patch("tmux_workspace_manager.subprocess.Popen", side_effect=_fake_popen),
    ):
        out = twm.restore_tmux_workspace(home_dir=str(tmp_path), wait_seconds=0)

    assert out["status"] == "restoring"
    assert len(popen_cmds) == 1
    assert popen_cmds[0][:2] == ["bash", "-c"]
    assert "tmux run-shell" not in popen_cmds[0][2]
    assert "timeout -k 5" in popen_cmds[0][2]


def test_boot_restore_sh_wraps_restore_with_timeout():
    """#364: boot-restore.sh must also bound restore.sh with timeout so cold boot never hangs."""
    src = BOOT_RESTORE_SH.read_text(encoding="utf-8")
    assert "AIM_RESURRECT_RESTORE_TIMEOUT_S" in src
    assert "timeout -k 5" in src
