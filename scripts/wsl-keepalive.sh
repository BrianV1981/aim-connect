#!/bin/bash
set -euo pipefail

# ==============================================================================
# A.I.M. CONNECT - REVERSIBLE WSL2 ALWAYS-ON & PRE-LOGIN BOOT CONTROLLER (#305, #322)
# ==============================================================================
# Usage:
#   ./scripts/wsl-keepalive.sh on [--onstart]
#   ./scripts/wsl-keepalive.sh off
#   ./scripts/wsl-keepalive.sh off-onstart
#   ./scripts/wsl-keepalive.sh status [--json]
#   ./scripts/wsl-keepalive.sh ensure-handle

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MERGE_PY="$SCRIPT_DIR/windows/wsl_config_merge.py"
PYTHON_BIN="$(command -v python3 || echo python)"
ONSTART_TASK_NAME="${AIM_ONSTART_TASK_NAME:-AIM-Connect-WSL-Boot}"

ACTION="status"
JSON_OUTPUT=0
ENABLE_ONSTART=0

for arg in "$@"; do
    case "$arg" in
        on|--on|enable|--enable)
            ACTION="on"
            ;;
        onstart|--onstart)
            if [ "$ACTION" = "status" ]; then
                ACTION="on"
            fi
            ENABLE_ONSTART=1
            ;;
        off-onstart|--off-onstart|disable-onstart|--disable-onstart)
            ACTION="off_onstart"
            ;;
        off|--off|disable|--disable|revert|--revert)
            ACTION="off"
            ;;
        status|--status)
            ACTION="status"
            ;;
        ensure-handle|--ensure-handle)
            ACTION="ensure_handle"
            ;;
        --json)
            JSON_OUTPUT=1
            ;;
        -h|--help)
            echo "Usage: $0 [on [--onstart] | off | off-onstart | status | ensure-handle] [--json]"
            exit 0
            ;;
        *)
            echo "Unknown option: $arg" >&2
            echo "Usage: $0 [on [--onstart] | off | off-onstart | status | ensure-handle] [--json]" >&2
            exit 2
            ;;
    esac
done

resolve_wsl_interop() {
    if [ "${AIM_SKIP_WIN_EXEC:-0}" = "1" ]; then
        echo ""
        return 0
    fi
    local cmd_exe="/mnt/c/Windows/System32/cmd.exe"
    if [ ! -x "$cmd_exe" ]; then
        echo ""
        return 0
    fi
    if [ -n "${WSL_INTEROP:-}" ] && [ -S "${WSL_INTEROP:-}" ]; then
        if (cd /mnt/c && WSL_INTEROP="$WSL_INTEROP" timeout 2 "$cmd_exe" /d /c "exit 0" </dev/null >/dev/null 2>&1); then
            echo "$WSL_INTEROP"
            return 0
        fi
    fi
    local sock
    for sock in $(ls -t /run/WSL/*_interop 2>/dev/null || true); do
        if [ -S "$sock" ]; then
            if (cd /mnt/c && WSL_INTEROP="$sock" timeout 2 "$cmd_exe" /d /c "exit 0" </dev/null >/dev/null 2>&1); then
                echo "$sock"
                return 0
            fi
        fi
    done
    echo ""
}

ACTIVE_INTEROP="$(resolve_wsl_interop)"

resolve_win_home() {
    if [ -n "${AIM_WIN_HOME:-}" ]; then
        echo "$AIM_WIN_HOME"
        return 0
    fi
    local cmd_exe="/mnt/c/Windows/System32/cmd.exe"
    if [ -n "$ACTIVE_INTEROP" ] && [ -x "$cmd_exe" ] && command -v wslpath >/dev/null 2>&1; then
        local raw_prof
        raw_prof="$(cd /mnt/c && WSL_INTEROP="$ACTIVE_INTEROP" timeout 2 "$cmd_exe" /d /c "echo %USERPROFILE%" </dev/null 2>/dev/null | tr -d '\r' | tail -n 1 || true)"
        if [ -n "$raw_prof" ] && [[ "$raw_prof" != *"%USERPROFILE%"* ]]; then
            local converted
            converted="$(wslpath -u "$raw_prof" 2>/dev/null || true)"
            if [ -n "$converted" ] && [ -d "$converted" ]; then
                echo "$converted"
                return 0
            fi
        fi
    fi
    if [ -n "${USER:-}" ] && [ -d "/mnt/c/Users/$USER" ]; then
        echo "/mnt/c/Users/$USER"
        return 0
    fi
    local candidate
    for candidate in /mnt/c/Users/*; do
        if [ -d "$candidate/AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Startup" ]; then
            echo "$candidate"
            return 0
        fi
    done
    echo ""
}

resolve_distro_name() {
    local raw="${AIM_WSL_DISTRO:-${WSL_DISTRO_NAME:-}}"
    if [ -z "$raw" ] && command -v wslpath >/dev/null 2>&1; then
        local unc
        unc="$(wslpath -w / 2>/dev/null | tr -d '\r' || true)"
        if [[ "$unc" =~ ^\\\\wsl(\.localhost|\$)\\([^\\]+) ]]; then
            raw="${BASH_REMATCH[2]}"
        fi
    fi
    if [ -z "$raw" ]; then
        raw="Ubuntu"
    fi
    echo "$raw" | tr -cd 'a-zA-Z0-9_.-'
}

WIN_HOME="$(resolve_win_home)"
WSLCONFIG_PATH="${AIM_WSLCONFIG_PATH:-${WIN_HOME:+$WIN_HOME/.wslconfig}}"
STARTUP_DIR="${AIM_WIN_STARTUP_DIR:-${WIN_HOME:+$WIN_HOME/AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Startup}}"
LOCALAPPDATA_DIR="${AIM_WIN_LOCALAPPDATA_DIR:-${WIN_HOME:+$WIN_HOME/AppData/Local/AIM-Connect}}"
STARTUP_VBS="${STARTUP_DIR:+$STARTUP_DIR/aim-wsl-keepalive.vbs}"
LEGACY_VBS="${LOCALAPPDATA_DIR:+$LOCALAPPDATA_DIR/wsl-keepalive.vbs}"
ONSTART_VBS="${LOCALAPPDATA_DIR:+$LOCALAPPDATA_DIR/aim-wsl-keepalive.vbs}"
ONSTART_MARKER="${LOCALAPPDATA_DIR:+$LOCALAPPDATA_DIR/onstart-task.installed}"
SCHTASKS_EXE="${AIM_SCHTASKS_BIN:-/mnt/c/Windows/System32/schtasks.exe}"
SAFE_DISTRO="$(resolve_distro_name)"
KEEPALIVE_PROC_NAME="$(echo "${AIM_KEEPALIVE_PROC_NAME:-aim_wsl_keepalive_sleep}" | tr -cd 'a-zA-Z0-9_.-')"
if [ -z "$KEEPALIVE_PROC_NAME" ]; then
    KEEPALIVE_PROC_NAME="aim_wsl_keepalive_sleep"
fi

is_keepalive_running() {
    pgrep -f "^${KEEPALIVE_PROC_NAME}([[:space:]]|$)" >/dev/null 2>&1
}

is_idle_timeout_set() {
    [ -n "$WSLCONFIG_PATH" ] && [ -f "$WSLCONFIG_PATH" ] && grep -Eiq '^[[:space:]]*vmIdleTimeout[[:space:]]*=[[:space:]]*-1([[:space:]]|$)' "$WSLCONFIG_PATH"
}

is_startup_installed() {
    { [ -n "$STARTUP_VBS" ] && [ -f "$STARTUP_VBS" ]; } || { [ -n "$LEGACY_VBS" ] && [ -f "$LEGACY_VBS" ]; }
}

is_onstart_installed() {
    [ -n "$ONSTART_MARKER" ] && [ -f "$ONSTART_MARKER" ]
}

write_vbs_launcher() {
    local dst="$1"
    mkdir -p "$(dirname "$dst")"
    printf "' Headless zero-window WSL2 keepalive handle for AIM-Connect (#305/#311/#322)\r\nSet sh = CreateObject(\"WScript.Shell\")\r\nsh.Run \"wsl.exe -d %s --exec bash -c \"\"pgrep -f '^%s([[:space:]]|\$)' >/dev/null 2>&1 || exec -a %s sleep infinity\"\"\", 0, False\r\n" "$SAFE_DISTRO" "$KEEPALIVE_PROC_NAME" "$KEEPALIVE_PROC_NAME" > "$dst"
}

install_onstart_scheduled_task() {
    if [ -z "$LOCALAPPDATA_DIR" ] || [ -z "$ONSTART_VBS" ]; then
        return 1
    fi
    write_vbs_launcher "$ONSTART_VBS"

    local win_vbs_path="$ONSTART_VBS"
    if command -v wslpath >/dev/null 2>&1 && [ "${AIM_SKIP_WIN_EXEC:-0}" != "1" ]; then
        win_vbs_path="$(wslpath -w "$ONSTART_VBS" 2>/dev/null || echo "$ONSTART_VBS")"
    fi

    if [ -n "${AIM_SCHTASKS_BIN:-}" ] && [ -x "$SCHTASKS_EXE" ]; then
        if "$SCHTASKS_EXE" /Create /TN "$ONSTART_TASK_NAME" /SC ONSTART /TR "wscript.exe //B //NoLogo \"$win_vbs_path\"" /F >/dev/null 2>&1; then
            printf "%s\n" "$ONSTART_TASK_NAME" > "$ONSTART_MARKER"
            return 0
        fi
        return 1
    fi

    if [ "${AIM_SKIP_WIN_EXEC:-0}" != "1" ] && [ -n "$ACTIVE_INTEROP" ] && [ -x "$SCHTASKS_EXE" ]; then
        if (cd /mnt/c && WSL_INTEROP="$ACTIVE_INTEROP" timeout 5 "$SCHTASKS_EXE" /Create /TN "$ONSTART_TASK_NAME" /SC ONSTART /TR "wscript.exe //B //NoLogo \"$win_vbs_path\"" /F </dev/null >/dev/null 2>&1); then
            printf "%s\n" "$ONSTART_TASK_NAME" > "$ONSTART_MARKER"
            return 0
        fi
    fi
    return 1
}

remove_onstart_scheduled_task() {
    local legacy_task="AIM-WSL-Keepalive"
    if [ -n "${AIM_SCHTASKS_BIN:-}" ] && [ -x "$SCHTASKS_EXE" ]; then
        "$SCHTASKS_EXE" /Delete /TN "$ONSTART_TASK_NAME" /F >/dev/null 2>&1 || true
        if [ "$ONSTART_TASK_NAME" != "$legacy_task" ]; then
            "$SCHTASKS_EXE" /Delete /TN "$legacy_task" /F >/dev/null 2>&1 || true
        fi
    elif [ "${AIM_SKIP_WIN_EXEC:-0}" != "1" ] && [ -n "$ACTIVE_INTEROP" ] && [ -x "$SCHTASKS_EXE" ]; then
        (cd /mnt/c && WSL_INTEROP="$ACTIVE_INTEROP" timeout 5 "$SCHTASKS_EXE" /Delete /TN "$ONSTART_TASK_NAME" /F </dev/null >/dev/null 2>&1) || true
        if [ "$ONSTART_TASK_NAME" != "$legacy_task" ]; then
            (cd /mnt/c && WSL_INTEROP="$ACTIVE_INTEROP" timeout 5 "$SCHTASKS_EXE" /Delete /TN "$legacy_task" /F </dev/null >/dev/null 2>&1) || true
        fi
    fi
    [ -n "$ONSTART_MARKER" ] && rm -f "$ONSTART_MARKER"
    [ -n "$ONSTART_VBS" ] && rm -f "$ONSTART_VBS"
}

spawn_keepalive_handle() {
    local target_vbs=""
    if [ -n "$STARTUP_VBS" ] && [ -f "$STARTUP_VBS" ]; then
        target_vbs="$STARTUP_VBS"
    elif [ -n "$ONSTART_VBS" ] && [ -f "$ONSTART_VBS" ]; then
        target_vbs="$ONSTART_VBS"
    elif [ -n "$LEGACY_VBS" ] && [ -f "$LEGACY_VBS" ]; then
        target_vbs="$LEGACY_VBS"
    fi

    local wscript_exe="/mnt/c/Windows/System32/wscript.exe"
    if [ "${AIM_SKIP_WIN_EXEC:-0}" != "1" ] && [ -n "$ACTIVE_INTEROP" ] && [ -n "$target_vbs" ] && [ -x "$wscript_exe" ] && command -v wslpath >/dev/null 2>&1; then
        local win_vbs_path
        win_vbs_path="$(wslpath -w "$target_vbs")"
        (cd /mnt/c && WSL_INTEROP="$ACTIVE_INTEROP" setsid "$wscript_exe" //B //NoLogo "$win_vbs_path" </dev/null >/dev/null 2>&1 &)
        for _ in 1 2 3 4 5 6 7 8 9 10; do
            if is_keepalive_running; then
                return 0
            fi
            sleep 0.2
        done
    fi

    if ! is_keepalive_running; then
        nohup bash -c "exec -a \"$KEEPALIVE_PROC_NAME\" sleep infinity" </dev/null >/dev/null 2>&1 &
        sleep 0.1
    fi
}

case "$ACTION" in
    on)
        if [ -z "$WSLCONFIG_PATH" ] || [ -z "$STARTUP_DIR" ]; then
            echo "[wsl-keepalive] ERROR: Could not locate Windows user profile directory (/mnt/c/Users/<user>)." >&2
            exit 1
        fi
        "$PYTHON_BIN" "$MERGE_PY" --force "$WSLCONFIG_PATH" >/dev/null
        write_vbs_launcher "$STARTUP_VBS"

        ONSTART_NOTE=""
        if [ "$ENABLE_ONSTART" = "1" ]; then
            if install_onstart_scheduled_task; then
                ONSTART_NOTE="REGISTERED ($ONSTART_TASK_NAME)"
            else
                ONSTART_NOTE="FALLBACK TO SIGN-IN STARTUP (run elevated PowerShell once if pre-login boot is needed)"
                echo "[wsl-keepalive] NOTE: Windows ONSTART task '$ONSTART_TASK_NAME' requires Administrator elevation; shell:startup launcher remains active."
            fi
        fi

        spawn_keepalive_handle

        echo "[wsl-keepalive] ENABLED WSL2 Always-On Mode:"
        echo "  - .wslconfig vmIdleTimeout=-1 : $WSLCONFIG_PATH"
        echo "  - Windows Startup launcher    : $STARTUP_VBS"
        if [ -n "$ONSTART_NOTE" ]; then
            echo "  - Pre-login ONSTART task      : $ONSTART_NOTE"
        fi
        echo "  - Keepalive handle            : ACTIVE (closing Windows Terminal will NOT shut down WSL)"
        echo "  - To turn OFF & revert        : ./scripts/wsl-keepalive.sh off"
        ;;

    off_onstart)
        remove_onstart_scheduled_task
        echo "[wsl-keepalive] Removed pre-login Scheduled Task '$ONSTART_TASK_NAME' (sign-in Startup state preserved)."
        ;;

    ensure_handle)
        if is_idle_timeout_set && { is_startup_installed || is_onstart_installed; }; then
            if ! is_keepalive_running; then
                spawn_keepalive_handle
            fi
        fi
        ;;

    off)
        pkill -f "^${KEEPALIVE_PROC_NAME}([[:space:]]|$)" 2>/dev/null || true
        for _ in 1 2 3 4 5; do
            if ! is_keepalive_running; then
                break
            fi
            sleep 0.1
        done

        remove_onstart_scheduled_task
        if [ -n "$STARTUP_VBS" ] && [ -f "$STARTUP_VBS" ]; then
            rm -f "$STARTUP_VBS"
        fi
        if [ -n "$LEGACY_VBS" ] && [ -f "$LEGACY_VBS" ]; then
            rm -f "$LEGACY_VBS"
        fi
        if [ -n "$WSLCONFIG_PATH" ] && [ -f "$WSLCONFIG_PATH" ]; then
            "$PYTHON_BIN" "$MERGE_PY" --remove "$WSLCONFIG_PATH" >/dev/null
        fi

        echo "[wsl-keepalive] DISABLED & REVERTED WSL2 Always-On Mode:"
        echo "  - Keepalive handle stopped"
        echo "  - Windows Startup launcher & ONSTART task removed"
        echo "  - vmIdleTimeout=-1 removed from ${WSLCONFIG_PATH:-.wslconfig}"
        ;;

    status)
        IDLE_OK="false"
        STARTUP_OK="false"
        ONSTART_OK="false"
        PROC_OK="false"
        ALWAYS_ON="false"
        is_idle_timeout_set && IDLE_OK="true"
        is_startup_installed && STARTUP_OK="true"
        is_onstart_installed && ONSTART_OK="true"
        is_keepalive_running && PROC_OK="true"
        if [ "$IDLE_OK" = "true" ] && { [ "$STARTUP_OK" = "true" ] || [ "$ONSTART_OK" = "true" ] || [ "$PROC_OK" = "true" ]; }; then
            ALWAYS_ON="true"
        fi

        if [ "$JSON_OUTPUT" = "1" ]; then
            "$PYTHON_BIN" -c "import json,sys; print(json.dumps({
                'wsl_always_on_enabled': sys.argv[1] == 'true',
                'wsl_idle_timeout_configured': sys.argv[2] == 'true',
                'windows_startup_installed': sys.argv[3] == 'true',
                'windows_onstart_task_installed': sys.argv[4] == 'true',
                'windows_onstart_task_name': sys.argv[5],
                'wsl_keepalive_running': sys.argv[6] == 'true',
                'wslconfig_path': sys.argv[7],
                'startup_vbs_path': sys.argv[8],
            }))" "$ALWAYS_ON" "$IDLE_OK" "$STARTUP_OK" "$ONSTART_OK" "$ONSTART_TASK_NAME" "$PROC_OK" "${WSLCONFIG_PATH:-}" "${STARTUP_VBS:-}"
        else
            echo "[wsl-keepalive] WSL2 Always-On : $([ "$ALWAYS_ON" = "true" ] && echo "ENABLED" || echo "OFF (Default Windows behavior)")"
            echo "  - .wslconfig vmIdleTimeout=-1 : $IDLE_OK (${WSLCONFIG_PATH:-not found})"
            echo "  - Windows Startup VBS         : $STARTUP_OK (${STARTUP_VBS:-not found})"
            echo "  - Pre-login ONSTART Task      : $ONSTART_OK ($ONSTART_TASK_NAME)"
            echo "  - Keepalive handle active     : $PROC_OK"
        fi
        ;;
esac
