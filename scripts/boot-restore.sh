#!/bin/bash
set -uo pipefail

# ==============================================================================
# A.I.M. CONNECT - HEADLESS COLD-BOOT SAFE-MODE & WORKSPACE RESTORE (#299, #322)
# ==============================================================================
# 1. Safe-Boot default (#322): auto_restore_on_boot defaults to FALSE so the
#    control plane (:8000 / :8001 / cloudflared) comes online immediately (~150MB)
#    and the Operator can restore all or selected sessions from the Home UI.
# 2. When auto_restore_on_boot is explicitly set to TRUE and no tmux server is
#    running, bootstrap aim_restore_tmp and restore saved sessions (filtering out
#    supervised control-plane daemon panes when systemd services are installed).
# 3. Always invoke ./startup.sh in idempotent health-check mode afterward.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

export PATH="$HOME/.local/bin:/usr/local/bin:$PATH"

RESURRECT_RESTORE_SCRIPT="${AIM_RESURRECT_RESTORE_SCRIPT:-$HOME/.tmux/plugins/tmux-resurrect/scripts/restore.sh}"
RESURRECT_LAST_PRIMARY="${AIM_RESURRECT_LAST_FILE:-$HOME/.local/share/tmux/resurrect/last}"
RESURRECT_LAST_FALLBACK="$HOME/.tmux/resurrect/last"
TMUX_SETTINGS_FILE="${AIM_TMUX_SETTINGS_FILE:-$HOME/.aim_tmux_settings.json}"
BOOT_RESTORE_WAIT_SECONDS="${AIM_BOOT_RESTORE_WAIT_SECONDS:-5}"
RESTORE_TIMEOUT_SECONDS="${AIM_RESURRECT_RESTORE_TIMEOUT_S:-45}"
STARTUP_SCRIPT="${AIM_STARTUP_SCRIPT:-$REPO_ROOT/startup.sh}"
KEEPALIVE_SCRIPT="${AIM_KEEPALIVE_SCRIPT:-$SCRIPT_DIR/wsl-keepalive.sh}"
USER_SYSTEMD_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
PYTHON_BIN="$(command -v python3 || echo python)"

resolve_last_snapshot() {
    if [ -e "$RESURRECT_LAST_PRIMARY" ]; then
        echo "$RESURRECT_LAST_PRIMARY"
        return 0
    fi
    if [ -e "$RESURRECT_LAST_FALLBACK" ]; then
        echo "$RESURRECT_LAST_FALLBACK"
        return 0
    fi
    echo ""
}

has_saved_snapshot() {
    [ -n "$(resolve_last_snapshot)" ]
}

# #322: Safe-Boot default is FALSE unless explicitly set to true in ~/.aim_tmux_settings.json.
is_auto_restore_enabled() {
    if [ -f "$TMUX_SETTINGS_FILE" ] && grep -Eq '"auto_restore_on_boot"[[:space:]]*:[[:space:]]*true' "$TMUX_SETTINGS_FILE" 2>/dev/null; then
        return 0
    fi
    return 1
}

is_supervised_systemd_installed() {
    [ -f "$USER_SYSTEMD_DIR/aim-connect.service" ]
}

if ! tmux has-session 2>/dev/null; then
    if ! is_auto_restore_enabled; then
        echo "[boot-restore] Safe Boot active (auto_restore_on_boot=false); starting AIM-Connect control plane only."
    elif [ -x "$RESURRECT_RESTORE_SCRIPT" ] && has_saved_snapshot; then
        echo "[boot-restore] Dead tmux daemon detected; bootstrapping cold-boot tmux-resurrect restore..."
        LAST_SNAP="$(resolve_last_snapshot)"
        STAGE_DIR=""
        EXCLUDE_DAEMONS="0"
        if is_supervised_systemd_installed; then
            EXCLUDE_DAEMONS="1"
        fi
        if [ -f "$LAST_SNAP" ]; then
            STAGE_DIR="$(mktemp -d "${TMPDIR:-/tmp}/aim_boot_resurrect.XXXXXX")"
            PYTHONPATH="$REPO_ROOT/backend" "$PYTHON_BIN" -c '
import os, sys
from pathlib import Path
import pane_sessions as ps
import tmux_workspace_manager as twm
src = Path(sys.argv[1])
dst_dir = Path(sys.argv[2])
exclude_daemons = sys.argv[3] == "1"
manifest = ps.read_manifest()
filtered, _ = twm.filter_resurrect_snapshot_text(
    src.read_text(encoding="utf-8", errors="ignore"),
    selected_sessions=None,
    exclude_daemons=exclude_daemons,
    manifest=manifest,
)
(dst_dir / "last").write_text(filtered, encoding="utf-8")
archive = src.resolve().parent / "pane_contents.tar.gz"
if not archive.is_file():
    archive = src.parent / "pane_contents.tar.gz"
if archive.is_file():
    os.symlink(str(archive), str(dst_dir / "pane_contents.tar.gz"))
' "$LAST_SNAP" "$STAGE_DIR" "$EXCLUDE_DAEMONS" 2>/dev/null || { rm -rf "$STAGE_DIR"; STAGE_DIR=""; }
        fi

        if is_supervised_systemd_installed && [ "${AIM_SKIP_SYSTEMCTL:-0}" != "1" ] && command -v systemd-run >/dev/null 2>&1 && systemctl --user show-environment >/dev/null 2>&1; then
            systemd-run --user --scope --quiet --collect -p OOMPolicy=continue -- tmux new-session -d -s aim_restore_tmp || tmux new-session -d -s aim_restore_tmp
        else
            tmux new-session -d -s aim_restore_tmp
        fi
        tmux set-option -g mouse on 2>/dev/null || true
        RESTORE_RC=0
        if [ -n "$STAGE_DIR" ] && [ -f "$STAGE_DIR/last" ]; then
            PREV_RES_DIR="$(tmux show-option -gqv @resurrect-dir 2>/dev/null || true)"
            tmux set-option -g @resurrect-dir "$STAGE_DIR"
            if command -v timeout >/dev/null 2>&1; then
                timeout -k 5 "$RESTORE_TIMEOUT_SECONDS" tmux run-shell "$RESURRECT_RESTORE_SCRIPT" || RESTORE_RC=$?
            else
                tmux run-shell "$RESURRECT_RESTORE_SCRIPT" || RESTORE_RC=$?
            fi
            if [ -n "$PREV_RES_DIR" ]; then
                tmux set-option -g @resurrect-dir "$PREV_RES_DIR"
            else
                tmux set-option -gu @resurrect-dir 2>/dev/null || true
            fi
        else
            if command -v timeout >/dev/null 2>&1; then
                timeout -k 5 "$RESTORE_TIMEOUT_SECONDS" tmux run-shell "$RESURRECT_RESTORE_SCRIPT" || RESTORE_RC=$?
            else
                tmux run-shell "$RESURRECT_RESTORE_SCRIPT" || RESTORE_RC=$?
            fi
        fi
        if [ "$RESTORE_RC" -ne 0 ]; then
            tmux display-message -d 1500 "Tmux restore finished (timed out after ${RESTORE_TIMEOUT_SECONDS}s)." 2>/dev/null || true
        fi
        sleep "$BOOT_RESTORE_WAIT_SECONDS"
        tmux kill-session -t aim_restore_tmp 2>/dev/null || true
        [ -n "$STAGE_DIR" ] && rm -rf "$STAGE_DIR"
        echo "[boot-restore] Cold-boot tmux-resurrect restore completed."
    else
        echo "[boot-restore] No tmux-resurrect snapshot or restore.sh found; skipping snapshot restore."
    fi
else
    echo "[boot-restore] Active tmux server detected; skipping cold-boot restore to preserve live sessions."
fi

if [ -f "$STARTUP_SCRIPT" ]; then
    echo "[boot-restore] Running idempotent startup.sh health-check..."
    bash "$STARTUP_SCRIPT"
else
    echo "[boot-restore] ERROR: startup.sh not found at $STARTUP_SCRIPT" >&2
    exit 1
fi

if [ -f "$KEEPALIVE_SCRIPT" ] && { [ -n "${AIM_KEEPALIVE_SCRIPT:-}" ] || [ "$STARTUP_SCRIPT" = "$REPO_ROOT/startup.sh" ]; }; then
    bash "$KEEPALIVE_SCRIPT" ensure-handle >/dev/null 2>&1 || true
fi
