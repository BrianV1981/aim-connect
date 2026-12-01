#!/bin/bash
set -euo pipefail

# ==============================================================================
# A.I.M. CONNECT - SUPERVISED SYSTEMD CONTROL PLANE & SAFE-BOOT INSTALLER (#299, #322)
# ==============================================================================
# Usage:
#   ./scripts/install-headless-boot.sh --status
#   ./scripts/install-headless-boot.sh --install [--configure-tmux] [--start]
#   ./scripts/install-headless-boot.sh --configure-tmux
#   ./scripts/install-headless-boot.sh --uninstall

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
SYSTEMD_TEMPLATE_DIR="$SCRIPT_DIR/systemd"
USER_SYSTEMD_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
TMUX_CONF="${AIM_TMUX_CONF:-$HOME/.tmux.conf}"

AIM_ENV_FILE="${AIM_ENV_FILE:-$REPO_ROOT/.env}"
_CALLER_AIM_MCP_DIR="${AIM_MCP_DIR:-}"
_CALLER_CLOUDFLARED_BIN="${CLOUDFLARED_BIN:-}"
_CALLER_CLOUDFLARED_CONFIG="${CLOUDFLARED_CONFIG:-}"
if [ -f "$AIM_ENV_FILE" ]; then
    set -a
    # shellcheck disable=SC1090
    source "$AIM_ENV_FILE"
    set +a
fi

AIM_MCP_DIR="${_CALLER_AIM_MCP_DIR:-${AIM_MCP_DIR:-$HOME/aim-mcp}}"
CLOUDFLARED_BIN="${_CALLER_CLOUDFLARED_BIN:-${CLOUDFLARED_BIN:-$HOME/.local/bin/cloudflared}}"
CLOUDFLARED_CONFIG="${_CALLER_CLOUDFLARED_CONFIG:-${CLOUDFLARED_CONFIG:-$HOME/.cloudflared/config.yml}}"

SUPERVISED_UNITS=(
    "aim-connect.service"
    "aim-mcp.service"
    "aim-cloudflared.service"
    "aim-connect-boot.service"
)

ACTION="status"
CONFIGURE_TMUX=0
START_NOW=0

for arg in "$@"; do
    case "$arg" in
        --install)
            ACTION="install"
            ;;
        --uninstall)
            ACTION="uninstall"
            ;;
        --status)
            ACTION="status"
            ;;
        --configure-tmux)
            CONFIGURE_TMUX=1
            ;;
        --start)
            START_NOW=1
            ;;
        -h|--help)
            echo "Usage: $0 [--status | --install | --uninstall] [--configure-tmux] [--start]"
            exit 0
            ;;
        *)
            echo "Unknown option: $arg" >&2
            exit 2
            ;;
    esac
done

configure_tmux_conf() {
    touch "$TMUX_CONF"
    if ! grep -q "@resurrect-capture-pane-contents" "$TMUX_CONF" 2>/dev/null; then
        printf "\nset -g @resurrect-capture-pane-contents 'on'\n" >> "$TMUX_CONF"
        echo "[headless-boot] Added @resurrect-capture-pane-contents 'on' to $TMUX_CONF"
    else
        echo "[headless-boot] @resurrect-capture-pane-contents already present in $TMUX_CONF"
    fi

    if ! grep -q "@resurrect-processes" "$TMUX_CONF" 2>/dev/null; then
        RESUME_PY="$REPO_ROOT/scripts/aim_pane_resume.py"
        RULES=""
        for h in agy grok opencode codex claude gemini; do
            RULES="$RULES \"~$h->python3 $RESUME_PY $h\""
        done
        if [ -f "$USER_SYSTEMD_DIR/aim-connect.service" ] || [ "$ACTION" = "install" ]; then
            DAEMON_TAIL="~node ~python3"
        else
            DAEMON_TAIL="~node ~python3 ~cloudflared"
        fi
        printf "set -g @resurrect-processes '%s %s'\n" "${RULES# }" "$DAEMON_TAIL" >> "$TMUX_CONF"
        if ! grep -q "@resurrect-hook-post-save-all" "$TMUX_CONF" 2>/dev/null; then
            printf "set -g @resurrect-hook-post-save-all 'python3 %s --capture'\n" "$RESUME_PY" >> "$TMUX_CONF"
        fi
        echo "[headless-boot] Added @resurrect-processes (exact per-pane agent resume) to $TMUX_CONF"
    else
        echo "[headless-boot] Preserving existing @resurrect-processes in $TMUX_CONF"
    fi
}

render_unit_template() {
    local src="$1"
    local dst="$2"
    sed \
        -e "s|__REPO_ROOT__|$REPO_ROOT|g" \
        -e "s|__HOME__|$HOME|g" \
        -e "s|__AIM_MCP_DIR__|$AIM_MCP_DIR|g" \
        -e "s|__CLOUDFLARED_BIN__|$CLOUDFLARED_BIN|g" \
        -e "s|__CLOUDFLARED_CONFIG__|$CLOUDFLARED_CONFIG|g" \
        "$src" > "$dst"
}

run_systemctl_user() {
    if [ "${AIM_SKIP_SYSTEMCTL:-0}" = "1" ]; then
        return 0
    fi
    if command -v systemctl >/dev/null 2>&1; then
        systemctl --user "$@" || true
    fi
}

if [ "$CONFIGURE_TMUX" = "1" ] && [ "$ACTION" = "status" ]; then
    configure_tmux_conf
    exit 0
fi

case "$ACTION" in
    install)
        chmod +x "$SCRIPT_DIR/boot-restore.sh" "$REPO_ROOT/startup.sh" "$REPO_ROOT/backend/restart_server.sh"
        mkdir -p "$USER_SYSTEMD_DIR"
        for unit in "${SUPERVISED_UNITS[@]}"; do
            render_unit_template "$SYSTEMD_TEMPLATE_DIR/$unit" "$USER_SYSTEMD_DIR/$unit"
            echo "[headless-boot] Installed user unit: $USER_SYSTEMD_DIR/$unit"
        done

        if [ "$CONFIGURE_TMUX" = "1" ]; then
            configure_tmux_conf
        fi

        run_systemctl_user daemon-reload
        for unit in "${SUPERVISED_UNITS[@]}"; do
            run_systemctl_user enable "$unit"
        done

        if [ "$START_NOW" = "1" ] && [ "${AIM_SKIP_SYSTEMCTL:-0}" != "1" ]; then
            bash "$REPO_ROOT/startup.sh"
        fi

        if [ "${AIM_SKIP_SYSTEMCTL:-0}" != "1" ] && command -v loginctl >/dev/null 2>&1; then
            CURRENT_USER="${USER:-$(id -un)}"
            LINGER_STATE="$(loginctl show-user "$CURRENT_USER" -p Linger --value 2>/dev/null || echo "unknown")"
            if [ "$LINGER_STATE" != "yes" ]; then
                echo "[headless-boot] TIP: Run 'sudo loginctl enable-linger $CURRENT_USER' so user systemd units start at boot before interactive login."
            fi
        fi
        ;;
    uninstall)
        for unit in "${SUPERVISED_UNITS[@]}"; do
            run_systemctl_user stop "$unit"
            run_systemctl_user disable "$unit"
            rm -f "$USER_SYSTEMD_DIR/$unit"
            echo "[headless-boot] Removed user unit: $USER_SYSTEMD_DIR/$unit"
        done
        run_systemctl_user daemon-reload
        ;;
    status)
        for unit in "${SUPERVISED_UNITS[@]}"; do
            if [ -f "$USER_SYSTEMD_DIR/$unit" ]; then
                echo "[headless-boot] Unit installed: $USER_SYSTEMD_DIR/$unit"
            else
                echo "[headless-boot] Unit NOT installed: $USER_SYSTEMD_DIR/$unit"
            fi
        done
        if grep -q "@resurrect-processes" "$TMUX_CONF" 2>/dev/null; then
            echo "[headless-boot] tmux-resurrect @resurrect-processes configured in $TMUX_CONF"
        else
            echo "[headless-boot] tmux-resurrect @resurrect-processes NOT found in $TMUX_CONF"
        fi
        run_systemctl_user is-enabled aim-connect.service
        run_systemctl_user is-enabled aim-connect-boot.service
        ;;
esac
