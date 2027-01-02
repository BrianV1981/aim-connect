"""Tmux workspace persistence, Empty-Save Guardrail, Fast Resume (-c), Git Repo discovery, and TMUX & BOOT Settings (#300).

Ported from battle-tested `aim-tmux-dashboard` (`TmuxManager` issues #37, #38, #44, #47, #48, #49)
with persistent web Settings controls for default harness, -c auto-resume, autonomous skip-permissions,
cold-boot auto-restore, WSL keepalive / boot unit status, Empty-Save Guardrail, sidebar bar visibility,
and shared `~/.aim_dashboard.json` Git scan roots.
"""

from __future__ import annotations

import glob
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path

import pane_sessions
from harness_registry import LAUNCHABLE_AGENTS

RESUME_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "aim_pane_resume.py"
SUPERVISED_SYSTEMD_UNITS = (
    "aim-connect.service",
    "aim-mcp.service",
    "aim-cloudflared.service",
    "aim-connect-boot.service",
)

RESURRECT_INSTALL_HINT = (
    "tmux-resurrect is required for workspace SAVE/RESTORE. Install it with: "
    "git clone https://github.com/tmux-plugins/tmux-resurrect ~/.tmux/plugins/tmux-resurrect "
    "&& echo \"run-shell ~/.tmux/plugins/tmux-resurrect/resurrect.tmux\" >> ~/.tmux.conf "
    "&& tmux source-file ~/.tmux.conf"
)

KNOWN_AI_AGENTS = (
    *LAUNCHABLE_AGENTS,
    "gpt",
    "agent",
    "antigravity",
    "claude-code",
)

IDLE_SHELLS = ("bash", "-bash", "zsh", "-zsh", "sh", "-sh", "fish", "-fish")

IGNORED_SCAN_DIRS = {
    "venv",
    ".venv",
    "node_modules",
    "__pycache__",
    "workspace",
    "archive",
    "aim_legacy_archive",
    "joshua_os",
    "aim-agy_os",
    "target",
    "dist",
    "build",
    "agent_workspaces",
}


def sanitize_session_name(name: str) -> str:
    """Sanitize a repository/folder name into a valid AIM-Connect tmux session name."""
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "-", (name or "").strip()).strip("-")
    return (cleaned[:64]) or "project"


def is_ai_cmd(cmd: str | None) -> bool:
    cmd_lower = (cmd or "").lower()
    return any(agent in cmd_lower for agent in KNOWN_AI_AGENTS)


def is_idle_shell(cmd: str | None) -> bool:
    return (cmd or "").strip().lower() in IDLE_SHELLS


def _get_settings_file_path(home_dir: str | None = None) -> Path:
    env_override = os.environ.get("AIM_TMUX_SETTINGS_FILE", "").strip()
    if env_override:
        return Path(env_override)
    auth_dir = os.environ.get("AIM_AUTH_DIR", "").strip()
    if auth_dir and home_dir is None:
        return Path(auth_dir) / "tmux_settings.json"
    base_home = Path(home_dir or os.path.expanduser("~"))
    return base_home / ".aim_tmux_settings.json"


def _get_dash_config_path(home_dir: str | None = None) -> Path:
    env_override = os.environ.get("AIM_DASHBOARD_CONFIG_FILE", "").strip()
    if env_override:
        return Path(env_override)
    auth_dir = os.environ.get("AIM_AUTH_DIR", "").strip()
    if auth_dir and home_dir is None:
        return Path(auth_dir) / "dashboard_config.json"
    base_home = Path(home_dir or os.path.expanduser("~"))
    return base_home / ".aim_dashboard.json"


def _detect_tmux_conf_skip_permissions(home_dir: str | None = None) -> bool:
    base_home = Path(home_dir or os.path.expanduser("~"))
    tmux_conf = Path(os.environ.get("AIM_TMUX_CONF", str(base_home / ".tmux.conf")))
    if tmux_conf.is_file():
        try:
            return "--dangerously-skip-permissions" in tmux_conf.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return False
    return False


def load_tmux_settings(home_dir: str | None = None) -> dict:
    """Load persistent TMUX & BOOT settings merged with ~/.aim_dashboard.json search_paths."""
    settings_path = _get_settings_file_path(home_dir=home_dir)
    dash_path = _get_dash_config_path(home_dir=home_dir)

    defaults = {
        "default_agent": "agy",
        "auto_resume_c": True,
        "skip_permissions": _detect_tmux_conf_skip_permissions(home_dir=home_dir),
        "auto_restore_on_boot": False,
        "empty_save_guardrail": True,
        "show_sidebar_resurrect_bar": True,
        "search_paths": [],
    }

    if settings_path.is_file():
        try:
            raw = json.loads(settings_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                if str(raw.get("default_agent", "")).lower() in (*LAUNCHABLE_AGENTS, "shell"):
                    defaults["default_agent"] = str(raw["default_agent"]).lower()
                for bool_key in (
                    "auto_resume_c",
                    "skip_permissions",
                    "auto_restore_on_boot",
                    "empty_save_guardrail",
                    "show_sidebar_resurrect_bar",
                ):
                    if bool_key in raw:
                        defaults[bool_key] = bool(raw[bool_key])
                if isinstance(raw.get("search_paths"), list):
                    defaults["search_paths"] = [str(p).strip() for p in raw["search_paths"] if str(p).strip()]
        except Exception:
            pass

    if dash_path.is_file():
        try:
            dash_cfg = json.loads(dash_path.read_text(encoding="utf-8"))
            if isinstance(dash_cfg, dict) and isinstance(dash_cfg.get("search_paths"), list):
                merged_paths: list[str] = []
                for item in [*dash_cfg["search_paths"], *defaults["search_paths"]]:
                    cleaned = str(item).strip()
                    if cleaned and cleaned not in merged_paths:
                        merged_paths.append(cleaned)
                defaults["search_paths"] = merged_paths
        except Exception:
            pass

    return defaults


def save_tmux_settings(patch: dict, home_dir: str | None = None, sync_tmux_conf: bool = False) -> dict:
    """Persist TMUX & BOOT settings (0600) and synchronize search_paths with ~/.aim_dashboard.json."""
    current = load_tmux_settings(home_dir=home_dir)

    if "default_agent" in patch and patch["default_agent"] is not None:
        cand = str(patch["default_agent"]).strip().lower()
        if cand not in (*LAUNCHABLE_AGENTS, "shell"):
            raise ValueError(f"Unsupported default_agent: {cand!r}")
        current["default_agent"] = cand

    for bool_key in (
        "auto_resume_c",
        "skip_permissions",
        "auto_restore_on_boot",
        "empty_save_guardrail",
        "show_sidebar_resurrect_bar",
    ):
        if bool_key in patch and patch[bool_key] is not None:
            current[bool_key] = bool(patch[bool_key])

    if "search_paths" in patch and patch["search_paths"] is not None:
        cleaned_paths: list[str] = []
        for raw_p in patch["search_paths"]:
            val = str(raw_p).strip()
            if val and val not in cleaned_paths:
                cleaned_paths.append(val)
        current["search_paths"] = cleaned_paths[:20]

    settings_path = _get_settings_file_path(home_dir=home_dir)
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    settings_path.write_text(json.dumps(current, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(settings_path, 0o600)
    except OSError:
        pass

    dash_path = _get_dash_config_path(home_dir=home_dir)
    dash_data: dict = {}
    if dash_path.is_file():
        try:
            loaded = json.loads(dash_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                dash_data = loaded
        except Exception:
            dash_data = {}
    dash_data["search_paths"] = current["search_paths"]
    dash_path.parent.mkdir(parents=True, exist_ok=True)
    dash_path.write_text(json.dumps(dash_data, indent=2) + "\n", encoding="utf-8")

    if sync_tmux_conf:
        sync_resurrect_processes_in_tmux_conf(
            auto_resume_c=current["auto_resume_c"],
            skip_permissions=current["skip_permissions"],
            home_dir=home_dir,
        )

    return current


def is_supervised_systemd_installed(home_dir: str | None = None) -> bool:
    """Return True when the supervised systemd --user control-plane unit (aim-connect.service) is installed (#322)."""
    xdg_override = os.environ.get("XDG_CONFIG_HOME", "").strip()
    if home_dir is None and not xdg_override and os.environ.get("AIM_CONNECT_TEST") == "1":
        return False
    base_home = Path(home_dir or os.path.expanduser("~"))
    xdg_cfg = Path(xdg_override) if xdg_override else (base_home / ".config")
    return (xdg_cfg / "systemd" / "user" / "aim-connect.service").is_file()


def sync_resurrect_processes_in_tmux_conf(
    auto_resume_c: bool = True,
    skip_permissions: bool = False,
    home_dir: str | None = None,
    supervised_systemd: bool | None = None,
) -> None:
    """Rewrite AIM-owned tmux-resurrect rules in ~/.tmux.conf (#44, #313, #322).

    With auto-resume on, every agent pane is relaunched through scripts/aim_pane_resume.py,
    which resumes the pane's *exact* saved conversation (no ambiguous blanket ``-c``).
    When supervised systemd mode is active (#322), ``~cloudflared`` is omitted so resurrect
    never spawns duplicate tunnels alongside ``aim-cloudflared.service``.
    """
    base_home = Path(home_dir or os.path.expanduser("~"))
    tmux_conf = Path(os.environ.get("AIM_TMUX_CONF", str(base_home / ".tmux.conf")))
    script = str(RESUME_SCRIPT)
    if supervised_systemd is None:
        supervised_systemd = is_supervised_systemd_installed(home_dir=home_dir)

    rules: list[str] = []
    for harness in pane_sessions.RESUMABLE_HARNESSES:
        if auto_resume_c:
            target = f"python3 {script} {harness}"
        else:
            target = harness
        if harness == "agy" and skip_permissions:
            target += " --dangerously-skip-permissions"
        rules.append(f'"~{harness}->{target}"')
    daemon_tail = "~node ~python3" if supervised_systemd else "~node ~python3 ~cloudflared"
    target_line = f"set -g @resurrect-processes '{' '.join(rules)} {daemon_tail}'"
    save_hook_line = f"set -g @resurrect-hook-post-save-all 'python3 {script} --capture'"

    existing_text = tmux_conf.read_text(encoding="utf-8") if tmux_conf.is_file() else ""
    backup = tmux_conf.with_name(tmux_conf.name + ".aim-bak")
    if tmux_conf.is_file() and not backup.exists():
        backup.write_text(existing_text, encoding="utf-8")

    out_lines: list[str] = []
    replaced = False
    has_capture = False
    save_hook_state = "absent"  # absent | ours | foreign

    for line in existing_text.splitlines():
        active = not line.lstrip().startswith("#")
        if active and "@resurrect-capture-pane-contents" in line:
            has_capture = True
        if active and "@resurrect-processes" in line:
            if not replaced:
                out_lines.append(target_line)
                replaced = True
            continue
        if active and "@resurrect-hook-post-save-all" in line:
            if "aim_pane_resume.py" in line:
                if save_hook_state != "ours":
                    out_lines.append(save_hook_line)
                save_hook_state = "ours"
                continue
            save_hook_state = "foreign"
        out_lines.append(line)

    if not has_capture:
        out_lines.append("set -g @resurrect-capture-pane-contents 'on'")
    if not replaced:
        out_lines.append(target_line)
    if save_hook_state == "absent":
        out_lines.append(save_hook_line)

    tmux_conf.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    subprocess.run(["tmux", "source-file", str(tmux_conf)], capture_output=True)


def get_host_boot_and_wsl_status(home_dir: str | None = None) -> dict:
    """Inspect WSL2 idle-timeout, sleep-infinity keepalive, and Linux systemd boot unit status."""
    base_home = Path(home_dir or os.path.expanduser("~"))
    is_wsl = os.path.exists("/proc/sys/fs/binfmt_misc/WSLInterop")
    if not is_wsl and os.path.isfile("/proc/version"):
        try:
            is_wsl = "microsoft" in Path("/proc/version").read_text(encoding="utf-8", errors="ignore").lower()
        except OSError:
            is_wsl = False

    wsl_idle_configured = False
    wsl_cfg_env = os.environ.get("AIM_WSLCONFIG_PATH", "").strip()
    win_home_env = os.environ.get("AIM_WIN_HOME", "").strip()
    if wsl_cfg_env:
        candidate_cfgs = [Path(wsl_cfg_env)]
    elif win_home_env:
        candidate_cfgs = [Path(win_home_env) / ".wslconfig"]
    else:
        candidate_cfgs = [Path(p) for p in glob.glob("/mnt/c/Users/*/.wslconfig")]
    for cfg in candidate_cfgs:
        if cfg.is_file():
            try:
                txt = cfg.read_text(encoding="utf-8", errors="ignore")
                if re.search(r"(?im)^\s*vmIdleTimeout\s*=\s*-1\b", txt):
                    wsl_idle_configured = True
                    break
            except OSError:
                pass

    startup_dir_env = os.environ.get("AIM_WIN_STARTUP_DIR", "").strip()
    if startup_dir_env:
        candidate_vbs = [Path(startup_dir_env) / "aim-wsl-keepalive.vbs"]
    elif win_home_env:
        candidate_vbs = [
            Path(win_home_env) / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "aim-wsl-keepalive.vbs",
            Path(win_home_env) / "AppData" / "Local" / "AIM-Connect" / "wsl-keepalive.vbs",
        ]
    else:
        candidate_vbs = [
            *(Path(p) for p in glob.glob("/mnt/c/Users/*/AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Startup/aim-wsl-keepalive.vbs")),
            *(Path(p) for p in glob.glob("/mnt/c/Users/*/AppData/Local/AIM-Connect/wsl-keepalive.vbs")),
        ]
    windows_startup_installed = any(v.is_file() for v in candidate_vbs)

    keepalive_proc = subprocess.run(
        ["pgrep", "-f", "aim_wsl_keepalive_sleep|sleep infinity"],
        capture_output=True,
        text=True,
    )
    keepalive_running = keepalive_proc.returncode == 0 and bool(keepalive_proc.stdout.strip())

    xdg_cfg = Path(os.environ.get("XDG_CONFIG_HOME", str(base_home / ".config")))
    user_systemd = xdg_cfg / "systemd" / "user"
    boot_unit_file = user_systemd / "aim-connect-boot.service"
    supervised_installed = (user_systemd / "aim-connect.service").is_file()
    unit_installed = boot_unit_file.is_file() or supervised_installed

    localappdata_env = os.environ.get("AIM_WIN_LOCALAPPDATA_DIR", "").strip()
    if localappdata_env:
        candidate_onstart = [Path(localappdata_env) / "onstart-task.installed"]
    elif win_home_env:
        candidate_onstart = [Path(win_home_env) / "AppData" / "Local" / "AIM-Connect" / "onstart-task.installed"]
    else:
        candidate_onstart = [Path(p) for p in glob.glob("/mnt/c/Users/*/AppData/Local/AIM-Connect/onstart-task.installed")]
    windows_onstart_installed = any(p.is_file() for p in candidate_onstart)

    always_on_enabled = bool(
        wsl_idle_configured and (windows_startup_installed or windows_onstart_installed or keepalive_running)
    )

    return {
        "is_wsl": is_wsl,
        "wsl_idle_timeout_configured": wsl_idle_configured,
        "windows_startup_installed": windows_startup_installed,
        "windows_onstart_task_installed": windows_onstart_installed,
        "windows_onstart_task_name": "AIM-Connect-WSL-Boot",
        "wsl_keepalive_running": keepalive_running,
        "wsl_always_on_enabled": always_on_enabled,
        "systemd_boot_unit_installed": unit_installed,
        "systemd_supervised_installed": supervised_installed,
        "cli_enable_cmd": "./scripts/wsl-keepalive.sh on",
        "cli_onstart_cmd": "./scripts/wsl-keepalive.sh on --onstart",
        "cli_disable_cmd": "./scripts/wsl-keepalive.sh off",
    }


def execute_host_boot_control(action: str, repo_root: Path, home_dir: str | None = None) -> dict:
    """Toggle Linux systemd units or reversible WSL2 Always-On / ONSTART keepalive safely (#299, #300, #305, #322)."""
    act = (action or "").strip().lower()
    installer = repo_root / "scripts" / "install-headless-boot.sh"
    keepalive_cli = repo_root / "scripts" / "wsl-keepalive.sh"
    env = os.environ.copy()
    if home_dir:
        env["HOME"] = str(home_dir)

    if act == "install_boot_unit":
        res = subprocess.run(["bash", str(installer), "--install"], cwd=str(repo_root), env=env, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(res.stderr.strip() or "Failed to install boot unit")
    elif act == "uninstall_boot_unit":
        res = subprocess.run(["bash", str(installer), "--uninstall"], cwd=str(repo_root), env=env, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(res.stderr.strip() or "Failed to remove boot unit")
    elif act == "enable_wsl_always_on":
        res = subprocess.run(["bash", str(keepalive_cli), "on"], cwd=str(repo_root), env=env, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(res.stderr.strip() or "Failed to enable WSL2 Always-On mode")
    elif act == "enable_wsl_onstart":
        res = subprocess.run(["bash", str(keepalive_cli), "on", "--onstart"], cwd=str(repo_root), env=env, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(res.stderr.strip() or "Failed to configure WSL2 ONSTART pre-login boot")
    elif act == "disable_wsl_onstart":
        res = subprocess.run(["bash", str(keepalive_cli), "off-onstart"], cwd=str(repo_root), env=env, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(res.stderr.strip() or "Failed to remove WSL2 ONSTART pre-login task")
    elif act == "disable_wsl_always_on":
        res = subprocess.run(["bash", str(keepalive_cli), "off"], cwd=str(repo_root), env=env, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(res.stderr.strip() or "Failed to revert WSL2 Always-On mode")
    elif act == "start_keepalive":
        subprocess.Popen(
            ["bash", "-c", "pgrep -f 'aim_wsl_keepalive_sleep' >/dev/null 2>&1 || exec -a aim_wsl_keepalive_sleep sleep infinity"],
            start_new_session=True,
        )
    elif act == "stop_keepalive":
        subprocess.run(["pkill", "-f", "aim_wsl_keepalive_sleep"], capture_output=True)
    else:
        raise ValueError(f"Unsupported host action: {action!r}")

    return {"status": "ok", "action": act, "host_status": get_host_boot_and_wsl_status(home_dir=home_dir)}


def resolve_agent_binary(cmd_or_hint: str | None = None, home_dir: str | None = None) -> str:
    """Resolve an AI CLI binary name from a pane command, explicit hint, or saved default_agent."""
    if cmd_or_hint:
        hint_lower = cmd_or_hint.strip().lower()
        if hint_lower == "antigravity":
            return "agy"
        for agent in LAUNCHABLE_AGENTS:
            if agent in hint_lower:
                return agent
        for agent in KNOWN_AI_AGENTS:
            if agent in hint_lower:
                return agent

    prefs = load_tmux_settings(home_dir=home_dir)
    pref_agent = prefs.get("default_agent", "agy")
    if pref_agent in LAUNCHABLE_AGENTS:
        return pref_agent

    base_home = home_dir or os.path.expanduser("~")
    for candidate in ("agy", "claude", "grok", "opencode", "codex"):
        if shutil.which(candidate) or os.path.isfile(os.path.join(base_home, ".local", "bin", candidate)):
            return candidate
    return "agy"


def build_agent_launch_command(
    agent: str,
    resume: bool = True,
    skip_permissions: bool | None = None,
    home_dir: str | None = None,
    session_id: str | None = None,
) -> str:
    """Build a shell-safe command to launch or resume an AI agent with harness-correct syntax (#313).

    ``session_id`` resumes that exact conversation; otherwise ``resume`` uses each harness's own
    "most recent" form (``agy -c``, ``codex resume --last``, ``gemini --resume latest``...).
    Harnesses without resume support (aider) launch fresh.
    """
    normalized = (agent or "").strip().lower()
    if normalized in ("", "none", "shell", "bash"):
        return ""
    if normalized not in LAUNCHABLE_AGENTS:
        raise ValueError(f"Unsupported agent CLI: {agent!r}")

    if skip_permissions is None:
        skip_permissions = bool(load_tmux_settings(home_dir=home_dir).get("skip_permissions", False))

    argv = pane_sessions.build_resume_argv(
        normalized,
        session_id=session_id,
        resume=resume,
        skip_permissions=bool(skip_permissions),
    )
    return pane_sessions.argv_to_command(argv)


def get_resurrect_paths(home_dir: str | None = None) -> tuple[Path, Path, Path | None]:
    """Return (save_script, restore_script, last_snapshot_file_or_None)."""
    home = Path(home_dir or os.path.expanduser("~"))
    scripts_dir_env = os.environ.get("AIM_TMUX_RESURRECT_DIR", "").strip()
    scripts_dir = Path(scripts_dir_env) if scripts_dir_env else (home / ".tmux" / "plugins" / "tmux-resurrect" / "scripts")
    save_script = scripts_dir / "save.sh"
    restore_script = scripts_dir / "restore.sh"

    last_env = os.environ.get("AIM_TMUX_RESURRECT_LAST", "").strip()
    if last_env:
        candidates = [Path(last_env)]
    else:
        candidates = [
            home / ".local" / "share" / "tmux" / "resurrect" / "last",
            home / ".tmux" / "resurrect" / "last",
        ]

    resolved_last: Path | None = None
    for candidate in candidates:
        if candidate.exists():
            resolved_last = candidate
            break
    return save_script, restore_script, resolved_last


def is_control_plane_daemon_pane(session_name: str, pane_cmd: str = "", full_cmd: str = "") -> bool:
    """Return True if a saved tmux-resurrect pane is an AIM-Connect control-plane daemon (#322)."""
    s_name = (session_name or "").strip()
    if s_name == "aim_restore_tmp":
        return True
    p_low = (pane_cmd or "").strip().lower()
    f_low = (full_cmd or "").strip().lstrip(":").lower()
    if p_low == "cloudflared" or "cloudflared tunnel" in f_low:
        return True
    if s_name == "aim-connect-workspace":
        if "start_mcp.sh" in f_low:
            return True
        if "uvicorn" in f_low and ("8000" in f_low or "8001" in f_low or "main:app" in f_low or "server:starlette_app" in f_low):
            return True
    return False


def sanitize_resurrect_pane_line(
    line: str,
    manifest_panes: dict | None = None,
) -> str:
    """Repair empty-title column shifts and child-process hijacks on a tmux-resurrect pane TSV line (#414)."""
    if not line.startswith("pane\t"):
        return line
    parts = line.split("\t")
    if len(parts) < 6:
        return line

    # Repair classic tmux-resurrect empty-pane_title shift where IFS=$'\t' collapsed \t\t:
    # pane <sess> <win> <wact> <wflg> <pidx> :<cwd> <pact> <cmd> <pid> :
    if len(parts) >= 10 and parts[6].startswith(":/") and parts[7] in ("0", "1"):
        rebuilt = parts[:6] + [
            "-",
            parts[6],
            parts[7],
            parts[8] if len(parts) > 8 else "bash",
            parts[10] if len(parts) > 10 and parts[10].startswith(":") else ":",
        ]
        parts = rebuilt
    else:
        while len(parts) < 11:
            parts.append(":" if len(parts) == 10 else "")
        if len(parts) > 11:
            parts = parts[:10] + [" ".join(parts[10:])]

    # Never leave pane_title blank (prevents bash IFS=$'\t' from collapsing adjacent tabs on restore).
    if not parts[6].strip():
        parts[6] = "-"

    if isinstance(manifest_panes, dict):
        pane_key = f"{parts[1]}:{parts[2]}.{parts[5]}"
        entry = manifest_panes.get(pane_key)
        if isinstance(entry, dict):
            cwd = str(entry.get("cwd") or "").strip()
            if cwd and (not parts[7].startswith(":/") or parts[7] == ":"):
                parts[7] = f":{cwd}"
            harness = str(entry.get("harness") or "").strip().lower()
            if harness and harness in pane_sessions.RESUMABLE_HARNESSES:
                full_cmd = parts[10][1:] if parts[10].startswith(":") else parts[10]
                full_low = full_cmd.lower()
                if not full_low.strip() or harness not in full_low:
                    parts[9] = harness
                    parts[10] = f":{harness}"

    return "\t".join(parts[:11])


def filter_resurrect_snapshot_text(
    raw_text: str,
    selected_sessions: set[str] | None = None,
    exclude_daemons: bool = False,
    manifest: dict | None = None,
) -> tuple[str, list[str]]:
    """Filter and sanitize a tmux-resurrect TSV snapshot (#322, #414)."""
    lines = (raw_text or "").splitlines()
    manifest_panes = (manifest or {}).get("panes") if isinstance(manifest, dict) else None
    kept_pane_lines: list[str] = []
    kept_sessions: set[str] = set()
    kept_windows: set[tuple[str, str]] = set()

    for line in lines:
        if not line.startswith("pane\t"):
            continue
        repaired = sanitize_resurrect_pane_line(line, manifest_panes=manifest_panes)
        parts = repaired.split("\t")
        if len(parts) < 2 or not parts[1]:
            continue
        sess = parts[1]
        if sess == "aim_restore_tmp":
            continue
        win_num = parts[2] if len(parts) > 2 else "0"
        pane_cmd = parts[9] if len(parts) > 9 else ""
        full_cmd = parts[10] if len(parts) > 10 else ""
        if exclude_daemons and is_control_plane_daemon_pane(sess, pane_cmd, full_cmd):
            continue
        if selected_sessions is not None and sess not in selected_sessions:
            continue
        kept_pane_lines.append(repaired)
        kept_sessions.add(sess)
        kept_windows.add((sess, win_num))

    out_lines: list[str] = list(kept_pane_lines)
    for line in lines:
        if line.startswith("pane\t"):
            continue
        if line.startswith("window\t"):
            parts = line.split("\t")
            if len(parts) >= 3 and (parts[1], parts[2]) in kept_windows:
                out_lines.append(line)
        elif line.startswith("grouped_session\t"):
            parts = line.split("\t")
            if len(parts) >= 3 and parts[1] in kept_sessions and parts[2] in kept_sessions:
                out_lines.append(line)
        elif line.startswith("state\t"):
            parts = line.split("\t")
            if len(parts) >= 3 and parts[1] in kept_sessions:
                last_sess = parts[2] if parts[2] in kept_sessions else parts[1]
                out_lines.append(f"state\t{parts[1]}\t{last_sess}")

    return ("\n".join(out_lines) + ("\n" if out_lines else "")), sorted(kept_sessions, key=lambda s: s.lower())


def get_saved_resurrect_session_count(home_dir: str | None = None) -> tuple[int, float | None]:
    """Count distinct session names in the last tmux-resurrect snapshot (#47, #322)."""
    _, _, last_file = get_resurrect_paths(home_dir=home_dir)
    if last_file is None or not last_file.exists():
        return 0, None
    try:
        exclude_daemons = is_supervised_systemd_installed(home_dir=home_dir)
        raw = last_file.read_text(encoding="utf-8", errors="ignore")
        _, kept = filter_resurrect_snapshot_text(raw, selected_sessions=None, exclude_daemons=exclude_daemons)
        mtime = last_file.stat().st_mtime
        return len(kept), mtime
    except Exception:
        return 0, None


def should_warn_before_save(active_count: int, saved_count: int) -> tuple[bool, str]:
    """Empty-Save Guardrail (#47): prevent overwriting a richer snapshot with an empty/low session state."""
    if active_count <= 1:
        if saved_count > active_count:
            return (
                True,
                f"Only {active_count} active session(s) running, while your last backup has {saved_count} sessions. Overwrite saved workspace state?",
            )
        return (
            True,
            f"Only {active_count} active session(s) running. Are you sure you want to overwrite your saved workspace state?",
        )
    if saved_count >= 2 and active_count * 2 <= saved_count:
        return (
            True,
            f"Only {active_count} active sessions running compared to {saved_count} in your last backup. Overwrite saved workspace state?",
        )
    return False, ""


def get_active_tmux_hierarchy() -> dict[str, dict]:
    """Return active tmux sessions -> windows -> panes hierarchy."""
    fmt = "#{session_name}\t#{window_id}\t#{window_active}\t#{pane_id}\t#{pane_current_command}\t#{pane_active}\t#{pane_current_path}"
    try:
        res = subprocess.run(["tmux", "list-panes", "-a", "-F", fmt], capture_output=True, text=True)
    except FileNotFoundError:
        return {}
    if res.returncode != 0:
        return {}

    sessions: dict[str, dict] = {}
    for line in res.stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) != 7:
            continue
        s_name, w_id, w_active, p_id, p_cmd, p_active, p_path = parts
        if s_name == "aim_restore_tmp":
            continue
        s_entry = sessions.setdefault(s_name, {"windows": {}})
        w_entry = s_entry["windows"].setdefault(
            w_id,
            {"active": w_active == "1", "panes": []},
        )
        w_entry["panes"].append(
            {
                "id": p_id,
                "cmd": p_cmd,
                "active": p_active == "1",
                "path": p_path,
            }
        )
    return sessions


def get_resurrect_status(home_dir: str | None = None) -> dict:
    """Inspect tmux-resurrect installation, snapshot counts, and Empty-Save Guardrail state."""
    save_script, restore_script, _ = get_resurrect_paths(home_dir=home_dir)
    installed = save_script.is_file() and restore_script.is_file()
    active_count = len(get_active_tmux_hierarchy())
    saved_count, last_saved_at = get_saved_resurrect_session_count(home_dir=home_dir)
    prefs = load_tmux_settings(home_dir=home_dir)
    raw_warn, warning_message = should_warn_before_save(active_count, saved_count)
    should_warn = raw_warn and bool(prefs.get("empty_save_guardrail", True))
    return {
        "installed": installed,
        "install_hint": "" if installed else RESURRECT_INSTALL_HINT,
        "active_session_count": active_count,
        "saved_session_count": saved_count,
        "last_saved_at": last_saved_at,
        "should_warn": should_warn,
        "warning_message": warning_message if should_warn else "",
    }


def list_tmux_panes_for_capture() -> list[dict]:
    """Return every live pane as {"key": "session:window.pane", "pane_pid", "cwd"} (#313)."""
    fmt = "#{session_name}\t#{window_index}\t#{pane_index}\t#{pane_pid}\t#{pane_current_path}"
    try:
        res = subprocess.run(["tmux", "list-panes", "-a", "-F", fmt], capture_output=True, text=True, timeout=10)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return []
    if res.returncode != 0:
        return []
    panes: list[dict] = []
    for line in (res.stdout or "").splitlines():
        parts = line.split("\t")
        if len(parts) != 5 or parts[0] == "aim_restore_tmp":
            continue
        s_name, w_idx, p_idx, p_pid, p_path = parts
        try:
            pid = int(p_pid)
        except ValueError:
            continue
        panes.append({"key": f"{s_name}:{w_idx}.{p_idx}", "pane_pid": pid, "cwd": p_path})
    return panes


def capture_and_store_pane_sessions(home_dir: str | None = None) -> dict:
    """Resolve each agent pane's exact session ID and persist the 0600 manifest (#313)."""
    panes = list_tmux_panes_for_capture()
    if not panes:
        return pane_sessions.read_manifest(home=home_dir)
    manifest = pane_sessions.capture_pane_sessions(panes, home=home_dir)
    pane_sessions.write_manifest(manifest, home=home_dir)
    return manifest


def save_tmux_workspace(force: bool = False, home_dir: str | None = None, timeout_seconds: int = 60) -> dict:
    """Capture exact pane sessions, run tmux-resurrect save.sh, and verify the snapshot (#47, #313)."""
    save_script, _, _ = get_resurrect_paths(home_dir=home_dir)
    if not save_script.is_file():
        raise FileNotFoundError(RESURRECT_INSTALL_HINT)

    active_count = len(get_active_tmux_hierarchy())
    saved_count, last_saved_at = get_saved_resurrect_session_count(home_dir=home_dir)
    prefs = load_tmux_settings(home_dir=home_dir)
    raw_warn, warning_message = should_warn_before_save(active_count, saved_count)
    guard_enabled = bool(prefs.get("empty_save_guardrail", True))

    if raw_warn and guard_enabled and not force:
        return {
            "status": "confirm_required",
            "should_warn": True,
            "warning_message": warning_message,
            "active_session_count": active_count,
            "saved_session_count": saved_count,
            "last_saved_at": last_saved_at,
        }

    manifest = capture_and_store_pane_sessions(home_dir=home_dir)
    summary = pane_sessions.summarize_manifest(manifest)

    try:
        # Run save.sh directly in quiet mode outside `tmux run-shell` so hook/script stdout
        # can never force the active tmux pane into [0/0] view-mode (copy-mode) (#418).
        subprocess.run(
            ["bash", str(save_script), "quiet"],
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired:
        pass

    _, _, last_after = get_resurrect_paths(home_dir=home_dir)
    new_mtime = None
    if last_after is not None and last_after.exists():
        # #414: Sanitize saved snapshot immediately against empty pane_title & MCP child hijacks.
        try:
            snap_target = last_after.resolve()
            raw_saved = snap_target.read_text(encoding="utf-8", errors="ignore")
            repaired_saved, _ = filter_resurrect_snapshot_text(
                raw_saved,
                selected_sessions=None,
                exclude_daemons=False,
                manifest=manifest,
            )
            if repaired_saved and repaired_saved != raw_saved:
                snap_target.write_text(repaired_saved, encoding="utf-8")
        except OSError:
            pass
        new_mtime = last_after.stat().st_mtime
    verified = new_mtime is not None and (last_saved_at is None or new_mtime > last_saved_at)
    new_saved_count, _ = get_saved_resurrect_session_count(home_dir=home_dir)

    return {
        "status": "saved" if verified else "save_unverified",
        "should_warn": False,
        "warning_message": "" if verified else "tmux-resurrect ran but no new snapshot was written.",
        "active_session_count": active_count,
        "saved_session_count": new_saved_count if verified else saved_count,
        "last_saved_at": new_mtime if verified else last_saved_at,
        **summary,
    }


def get_resurrect_snapshot(home_dir: str | None = None) -> dict:
    """Inspect saved tmux-resurrect sessions + #313 exact pane manifest for Safe-Boot selective restore (#322)."""
    save_script, restore_script, last_file = get_resurrect_paths(home_dir=home_dir)
    installed = save_script.is_file() and restore_script.is_file()
    supervised = is_supervised_systemd_installed(home_dir=home_dir)
    active_hierarchy = get_active_tmux_hierarchy()
    manifest = pane_sessions.read_manifest(home=home_dir)
    manifest_panes = (manifest or {}).get("panes") or {}

    if last_file is None or not last_file.exists():
        return {
            "installed": installed,
            "install_hint": "" if installed else RESURRECT_INSTALL_HINT,
            "has_snapshot": False,
            "last_saved_at": None,
            "supervised_systemd": supervised,
            "active_session_count": len(active_hierarchy),
            "saved_session_count": 0,
            "agent_pane_count": 0,
            "exact_pane_count": 0,
            "sessions": [],
        }

    raw_text = last_file.read_text(encoding="utf-8", errors="ignore")
    last_saved_at = last_file.stat().st_mtime
    by_session: dict[str, dict] = {}
    total_agent_panes = 0
    total_exact_panes = 0

    for line in raw_text.splitlines():
        if not line.startswith("pane\t"):
            continue
        parts = line.split("\t")
        if len(parts) < 2 or not parts[1] or parts[1] == "aim_restore_tmp":
            continue
        sess_name = parts[1]
        win_str = parts[2] if len(parts) > 2 else "0"
        pane_str = parts[5] if len(parts) > 5 else "0"
        raw_dir = (parts[7] if len(parts) > 7 else "").lstrip(":")
        pane_cmd = parts[9] if len(parts) > 9 else ""
        full_cmd = (parts[10] if len(parts) > 10 else "").lstrip(":")

        if supervised and is_control_plane_daemon_pane(sess_name, pane_cmd, full_cmd):
            continue

        win_idx = int(win_str) if win_str.isdigit() else 0
        pane_idx = int(pane_str) if pane_str.isdigit() else 0
        pane_key = f"{sess_name}:{win_idx}.{pane_idx}"

        m_entry = manifest_panes.get(pane_key) if isinstance(manifest_panes.get(pane_key), dict) else {}
        harness = m_entry.get("harness")
        if not harness:
            argv_guess = shlex.split(full_cmd) if full_cmd else ([pane_cmd] if pane_cmd else [])
            harness = pane_sessions.detect_harness(argv_guess) or pane_sessions.detect_harness([pane_cmd])
        session_id = m_entry.get("session_id") if m_entry else None
        is_exact = bool(harness and session_id)
        if harness:
            total_agent_panes += 1
            if is_exact:
                total_exact_panes += 1

        bucket = by_session.setdefault(
            sess_name,
            {
                "session_name": sess_name,
                "active": sess_name in active_hierarchy,
                "windows": set(),
                "cwd": raw_dir,
                "agents": [],
                "agent_pane_count": 0,
                "exact_pane_count": 0,
                "panes": [],
            },
        )
        bucket["windows"].add(win_idx)
        if not bucket["cwd"] and raw_dir:
            bucket["cwd"] = raw_dir
        if harness:
            bucket["agent_pane_count"] += 1
            if is_exact:
                bucket["exact_pane_count"] += 1
            if harness not in bucket["agents"]:
                bucket["agents"].append(harness)
        bucket["panes"].append(
            {
                "key": pane_key,
                "window_index": win_idx,
                "pane_index": pane_idx,
                "cwd": raw_dir,
                "command": pane_cmd,
                "harness": harness,
                "session_id": session_id,
                "exact": is_exact,
            }
        )

    sessions_out: list[dict] = []
    for sess_name in sorted(by_session.keys(), key=lambda s: s.lower()):
        b = by_session[sess_name]
        sessions_out.append(
            {
                "session_name": sess_name,
                "active": b["active"],
                "window_count": len(b["windows"]),
                "pane_count": len(b["panes"]),
                "cwd": b["cwd"],
                "agents": b["agents"],
                "agent_pane_count": b["agent_pane_count"],
                "exact_pane_count": b["exact_pane_count"],
                "panes": b["panes"],
            }
        )

    return {
        "installed": installed,
        "install_hint": "" if installed else RESURRECT_INSTALL_HINT,
        "has_snapshot": len(sessions_out) > 0,
        "last_saved_at": last_saved_at,
        "supervised_systemd": supervised,
        "active_session_count": len(active_hierarchy),
        "saved_session_count": len(sessions_out),
        "agent_pane_count": total_agent_panes,
        "exact_pane_count": total_exact_panes,
        "sessions": sessions_out,
    }


def _stage_filtered_snapshot_dir(last_file: Path, filtered_tsv: str) -> Path:
    """Write a temporary 0700 @resurrect-dir containing a filtered 'last' file and symlinked pane_contents archive."""
    stage_dir = Path(tempfile.mkdtemp(prefix="aim_resurrect_stage_"))
    os.chmod(stage_dir, 0o700)
    staged_last = stage_dir / "last"
    staged_last.write_text(filtered_tsv, encoding="utf-8")
    os.chmod(staged_last, 0o600)

    for cand_parent in (last_file.resolve().parent, last_file.parent):
        archive = cand_parent / "pane_contents.tar.gz"
        if archive.is_file():
            target_link = stage_dir / "pane_contents.tar.gz"
            if not target_link.exists():
                os.symlink(str(archive), str(target_link))
            break
    return stage_dir


def _should_isolate_tmux_server_cgroup() -> bool:
    """Return True when launching the first tmux server under supervised systemd so it lives outside aim-connect.service (#362)."""
    if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("AIM_CONNECT_TEST") == "1":
        return os.environ.get("AIM_TEST_FORCE_SYSTEMD_RUN") == "1"
    if not is_supervised_systemd_installed():
        return False
    if not shutil.which("systemd-run"):
        return False
    try:
        probe = subprocess.run(["tmux", "has-session"], capture_output=True, timeout=2)
        if probe.returncode == 0:
            # A tmux server is already running; new-session is just an IPC call to it.
            return False
    except Exception:
        pass
    try:
        sd_probe = subprocess.run(
            ["systemctl", "--user", "show-environment"],
            capture_output=True,
            timeout=2,
        )
        return sd_probe.returncode == 0
    except Exception:
        return False


def wrap_tmux_command_for_isolated_cgroup(
    tmux_argv: list[str],
    *,
    use_systemd_scope: bool | None = None,
    systemd_run_bin: str | None = ...,  # type: ignore[assignment]
) -> list[str]:
    """Wrap a tmux bootstrap command in `systemd-run --user --scope` with OOMPolicy=continue so tmux lives outside aim-connect.service and survives child OOM kills (#362, #425)."""
    if not tmux_argv:
        return []
    should_wrap = _should_isolate_tmux_server_cgroup() if use_systemd_scope is None else bool(use_systemd_scope)
    if not should_wrap:
        return list(tmux_argv)
    resolved_bin = shutil.which("systemd-run") if systemd_run_bin is ... else systemd_run_bin
    if not resolved_bin:
        return list(tmux_argv)
    return [resolved_bin, "--user", "--scope", "--quiet", "--collect", "-p", "OOMPolicy=continue", "--", *tmux_argv]


DEFAULT_RESTORE_TIMEOUT_S = 45


def _resolve_restore_timeout_seconds(override: int | None = None) -> int:
    if override is not None:
        return max(1, int(override))
    raw = (os.environ.get("AIM_RESURRECT_RESTORE_TIMEOUT_S") or "").strip()
    if raw.isdigit():
        return max(1, int(raw))
    return DEFAULT_RESTORE_TIMEOUT_S


def _build_staged_restore_shell_cmd(
    restore_script: Path,
    stage_dir: Path | None,
    bootstrap_dead_server: bool,
    wait_seconds: int,
    timeout_seconds: int | None = None,
) -> str:
    """Build a deadlock-free, timeout-guarded restore script with unconditional EXIT cleanup (#322, #364)."""
    q_restore = shlex.quote(str(restore_script))
    q_stage = shlex.quote(str(stage_dir)) if stage_dir is not None else ""
    wait_s = max(0, int(wait_seconds))
    timeout_s = _resolve_restore_timeout_seconds(timeout_seconds)

    lines: list[str] = []
    if bootstrap_dead_server:
        boot_argv = wrap_tmux_command_for_isolated_cgroup(["tmux", "new-session", "-d", "-s", "aim_restore_tmp"])
        lines.append(" ".join(shlex.quote(tok) for tok in boot_argv))
        lines.append("tmux set-option -g mouse on 2>/dev/null || true")

    if stage_dir is not None:
        lines.append('prev_res_dir="$(tmux show-option -gqv @resurrect-dir 2>/dev/null || true)"')

    cleanup_body: list[str] = []
    if stage_dir is not None:
        cleanup_body.append(
            'if [ -n "$prev_res_dir" ]; then tmux set-option -g @resurrect-dir "$prev_res_dir" 2>/dev/null || true; '
            "else tmux set-option -gu @resurrect-dir 2>/dev/null || true; fi"
        )
        cleanup_body.append(f"rm -rf {q_stage}")
    if bootstrap_dead_server:
        cleanup_body.append("tmux kill-session -t aim_restore_tmp 2>/dev/null || true")
    if cleanup_body:
        lines.append("cleanup_restore() { " + "; ".join(cleanup_body) + "; }")
        lines.append("trap cleanup_restore EXIT")

    if stage_dir is not None:
        lines.append(f"tmux set-option -g @resurrect-dir {q_stage}")

    # Run restore.sh directly outside synchronous `tmux run-shell` under a process-group `timeout`
    # so stalled `tmux send-keys` cannot deadlock the tmux server or orphan `tmux_spinner.sh` (#364).
    lines.append('sock="$(tmux display-message -p "#{socket_path}" 2>/dev/null || true)"')
    lines.append('if [ -n "$sock" ]; then export TMUX="${sock},0,0"; fi')
    lines.append(
        f'rc=0; if command -v timeout >/dev/null 2>&1; then timeout -k 5 {timeout_s} bash {q_restore} || rc=$?; '
        f'else bash {q_restore} || rc=$?; fi'
    )
    lines.append(
        f'if [ "$rc" -ne 0 ]; then tmux display-message -d 1500 '
        f'"Tmux restore finished (timed out after {timeout_s}s)." 2>/dev/null || true; fi'
    )
    if bootstrap_dead_server and wait_s > 0:
        lines.append(f"sleep {wait_s}")

    return "\n".join(lines)


def restore_tmux_workspace(home_dir: str | None = None, wait_seconds: int = 5) -> dict:
    """Trigger tmux-resurrect restore.sh with cold-boot dead-daemon bootstrap and timeout guard (#37, #313, #322, #364)."""
    _, restore_script, last_file = get_resurrect_paths(home_dir=home_dir)
    if not restore_script.is_file():
        raise FileNotFoundError(RESURRECT_INSTALL_HINT)
    summary = pane_sessions.summarize_manifest(pane_sessions.read_manifest(home=home_dir))

    saved_count, last_saved_at = get_saved_resurrect_session_count(home_dir=home_dir)
    server_check = subprocess.run(["tmux", "has-session"], capture_output=True)
    bootstrapped = server_check.returncode != 0

    supervised = is_supervised_systemd_installed(home_dir=home_dir)
    manifest = pane_sessions.read_manifest(home=home_dir)
    raw_text = last_file.read_text(encoding="utf-8", errors="ignore") if (last_file and last_file.is_file()) else ""
    stage_dir: Path | None = None
    if raw_text and last_file is not None:
        filtered_tsv, _ = filter_resurrect_snapshot_text(
            raw_text,
            selected_sessions=None,
            exclude_daemons=supervised,
            manifest=manifest,
        )
        if filtered_tsv and filtered_tsv != raw_text:
            stage_dir = _stage_filtered_snapshot_dir(last_file, filtered_tsv)

    cmd = _build_staged_restore_shell_cmd(restore_script, stage_dir, bootstrapped, wait_seconds)
    subprocess.Popen(["bash", "-c", cmd])

    return {
        "status": "restoring",
        "bootstrapped_daemon": bootstrapped,
        "saved_session_count": saved_count,
        "last_saved_at": last_saved_at,
        **summary,
    }


def restore_selected_tmux_sessions(
    sessions: list[str],
    home_dir: str | None = None,
    wait_seconds: int = 5,
) -> dict:
    """Restore only the checked subset of saved tmux sessions while preserving #313 exact pane IDs (#322)."""
    _, restore_script, last_file = get_resurrect_paths(home_dir=home_dir)
    if not restore_script.is_file():
        raise FileNotFoundError(RESURRECT_INSTALL_HINT)
    if last_file is None or not last_file.is_file():
        raise FileNotFoundError("No saved tmux-resurrect snapshot found.")

    cleaned: list[str] = []
    for raw_name in sessions or []:
        cand = str(raw_name or "").strip()
        if cand and re.match(r"^[a-zA-Z0-9_.-]{1,64}$", cand) and cand not in cleaned:
            cleaned.append(cand)
    if not cleaned:
        raise ValueError("Select at least one saved session to restore.")

    supervised = is_supervised_systemd_installed(home_dir=home_dir)
    manifest = pane_sessions.read_manifest(home=home_dir)
    raw_text = last_file.read_text(encoding="utf-8", errors="ignore")
    filtered_tsv, kept_sessions = filter_resurrect_snapshot_text(
        raw_text,
        selected_sessions=set(cleaned),
        exclude_daemons=supervised,
        manifest=manifest,
    )
    if not kept_sessions:
        raise ValueError("None of the requested sessions exist in the saved snapshot.")

    manifest_panes = (manifest or {}).get("panes") or {}
    kept_set = set(kept_sessions)
    selected_manifest_panes = {
        k: v
        for k, v in manifest_panes.items()
        if isinstance(k, str) and ":" in k and k.split(":", 1)[0] in kept_set
    }
    summary = pane_sessions.summarize_manifest({"panes": selected_manifest_panes})

    server_check = subprocess.run(["tmux", "has-session"], capture_output=True)
    bootstrapped = server_check.returncode != 0
    stage_dir = _stage_filtered_snapshot_dir(last_file, filtered_tsv)
    cmd = _build_staged_restore_shell_cmd(restore_script, stage_dir, bootstrapped, wait_seconds)
    subprocess.Popen(["bash", "-c", cmd])

    return {
        "status": "restoring",
        "bootstrapped_daemon": bootstrapped,
        "restored_sessions": kept_sessions,
        "restored_session_count": len(kept_sessions),
        "last_saved_at": last_file.stat().st_mtime,
        **summary,
    }


def fast_resume_session_agent(
    session_name: str,
    requested_agent: str | None = None,
    home_dir: str | None = None,
) -> dict:
    """Resume localized AI agent (-c) in session's active pane or a new persistent shell window (#38, #49)."""
    hierarchy = get_active_tmux_hierarchy()
    if session_name not in hierarchy:
        raise LookupError(f"Tmux session {session_name!r} not found.")

    target_pane = None
    windows = hierarchy[session_name]["windows"]
    for w_data in windows.values():
        if w_data.get("active"):
            for p_data in w_data.get("panes", []):
                if p_data.get("active"):
                    target_pane = p_data
                    break
        if target_pane:
            break

    if target_pane is None:
        for w_data in windows.values():
            panes = w_data.get("panes", [])
            if panes:
                target_pane = panes[0]
                break

    if target_pane is None or not target_pane.get("path"):
        raise RuntimeError(f"Could not resolve active pane working directory for {session_name!r}.")

    pane_id = target_pane["id"]
    pane_cmd = target_pane.get("cmd") or ""
    pane_path = target_pane["path"]
    prefs = load_tmux_settings(home_dir=home_dir)
    hint = requested_agent or (pane_cmd if is_ai_cmd(pane_cmd) else None)
    agent_bin = resolve_agent_binary(hint, home_dir=home_dir)
    resume_flag = bool(prefs.get("auto_resume_c", True))
    skip_perms = bool(prefs.get("skip_permissions", False))
    resume_cmd = build_agent_launch_command(
        agent_bin,
        resume=resume_flag,
        skip_permissions=skip_perms,
        home_dir=home_dir,
    )

    if pane_id and is_idle_shell(pane_cmd):
        subprocess.run(
            ["tmux", "send-keys", "-t", pane_id, resume_cmd, "Enter"],
            check=True,
            capture_output=True,
            text=True,
        )
        mode = "reused-pane"
    else:
        shell_cmd = f"bash -ic '{resume_cmd}; exec bash'"
        subprocess.run(
            [
                "tmux",
                "new-window",
                "-t",
                session_name,
                "-c",
                pane_path,
                "-n",
                f"{agent_bin}-resume",
                shell_cmd,
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        mode = "new-window"

    return {
        "status": "resumed",
        "session": session_name,
        "agent": agent_bin,
        "command": resume_cmd,
        "mode": mode,
        "cwd": pane_path,
    }


def discover_git_repos(
    search_roots: list[Path] | None = None,
    home_dir: str | None = None,
    max_depth: int = 2,
) -> list[dict]:
    """Discover local Git repositories up to max_depth and annotate active tmux status (#48)."""
    base_home = Path(home_dir or os.path.expanduser("~"))

    if search_roots is not None:
        roots = [Path(r).expanduser() for r in search_roots]
    else:
        env_roots = os.environ.get("AIM_PROJECT_SEARCH_PATHS", "").strip()
        if env_roots:
            roots = [Path(p).expanduser() for p in env_roots.split(os.pathsep) if p.strip()]
        else:
            roots = [base_home]
            prefs = load_tmux_settings(home_dir=home_dir)
            for item in prefs.get("search_paths", []):
                expanded = Path(str(item)).expanduser()
                if expanded.is_dir() and expanded not in roots:
                    roots.append(expanded)

    seen_paths: set[str] = set()
    discovered: list[dict] = []

    def _scan(current: Path, depth: int) -> None:
        if depth > max_depth:
            return
        try:
            entries = list(os.scandir(current))
        except OSError:
            return

        for entry in entries:
            try:
                if not entry.is_dir(follow_symlinks=False):
                    continue
            except OSError:
                continue

            dname = entry.name
            if dname.startswith(".") or dname in IGNORED_SCAN_DIRS:
                continue
            lower_name = dname.lower()
            if ".bak" in lower_name or "-backup" in lower_name or "_backup" in lower_name:
                continue

            entry_path = Path(entry.path)
            if (
                (entry_path / ".git").exists()
                or (entry_path / "config" / "vessel.json").is_file()
                or ((entry_path / "VESSEL.md").is_file() and (entry_path / "profile.md").is_file())
            ):
                resolved = str(entry_path.resolve())
                if resolved not in seen_paths:
                    seen_paths.add(resolved)
                    discovered.append(
                        {
                            "name": dname,
                            "session_name": sanitize_session_name(dname),
                            "path": str(entry_path),
                            "resolved_path": resolved,
                        }
                    )
                continue

            if depth < max_depth:
                _scan(entry_path, depth + 1)

    for root in roots:
        if root.is_dir():
            _scan(root, 1)

    hierarchy = get_active_tmux_hierarchy()
    sessions_by_path: dict[str, list[str]] = {}
    for s_name, s_data in hierarchy.items():
        if s_name == "aim-connect-workspace" or s_name.startswith("agent-"):
            continue
        for w_data in s_data.get("windows", {}).values():
            for p_data in w_data.get("panes", []):
                p_path = p_data.get("path")
                if p_path:
                    sessions_by_path.setdefault(p_path, [])
                    if s_name not in sessions_by_path[p_path]:
                        sessions_by_path[p_path].append(s_name)
                    try:
                        resolved_p = str(Path(p_path).resolve())
                        sessions_by_path.setdefault(resolved_p, [])
                        if s_name not in sessions_by_path[resolved_p]:
                            sessions_by_path[resolved_p].append(s_name)
                    except OSError:
                        pass

    home_prefix = str(base_home)
    items: list[dict] = []
    for repo in discovered:
        r_name = repo["name"]
        s_name = repo["session_name"]
        r_path = repo["path"]
        resolved_path = repo["resolved_path"]

        canonical_session = None
        if r_name in hierarchy:
            canonical_session = r_name
        elif s_name in hierarchy:
            canonical_session = s_name

        # Non-canonical sessions sharing the repo cwd remain attachable aliases without
        # hijacking canonical session_name or active status (#388).
        aliases: list[str] = []
        for candidate in (*sessions_by_path.get(r_path, ()), *sessions_by_path.get(resolved_path, ())):
            if candidate != canonical_session and candidate not in aliases:
                aliases.append(candidate)

        short_path = (
            "~" + r_path[len(home_prefix):]
            if r_path.startswith(home_prefix + os.sep) or r_path == home_prefix
            else r_path
        )
        from workspace_mode import detect_workspace_os_mode

        mode_info = detect_workspace_os_mode(resolved_path)
        v_meta = mode_info.get("vessel_meta") or {}
        items.append(
            {
                "name": r_name,
                "session_name": canonical_session or s_name,
                "path": r_path,
                "short_path": short_path,
                "active": canonical_session is not None,
                "aliases": aliases,
                "os_mode": mode_info["os_mode"],
                "default_harness": mode_info["default_harness"],
                "vessel_template": v_meta.get("template", "") if mode_info["os_mode"] == "joshua-vessel" else "",
            }
        )

    items.sort(key=lambda item: (not item["active"], item["name"].lower()))
    return items
