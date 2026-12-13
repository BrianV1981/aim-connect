#!/bin/bash

# ==========================================
# A.I.M. CONNECT - MASTER STARTUP SCRIPT
# ==========================================
# Default mode: Idempotent health-check (only starts stopped services).
# Pass --foreground for single-process Uvicorn supervision (systemd / Docker).
# Pass --restart to tear down and recreate all services.

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

load_dotenv_safe() {
    local env_file="$1"
    [ -f "$env_file" ] || return 0
    local line key val
    while IFS= read -r line || [ -n "$line" ]; do
        line="${line%$'\r'}"
        line="${line#"${line%%[![:space:]]*}"}"
        [ -z "$line" ] && continue
        [[ "$line" == \#* ]] && continue
        if [[ "$line" == export[[:space:]]* ]]; then
            line="${line#export}"
            line="${line#"${line%%[![:space:]]*}"}"
        fi
        if [[ "$line" =~ ^([A-Za-z_][A-Za-z0-9_]*)=(.*)$ ]]; then
            key="${BASH_REMATCH[1]}"
            val="${BASH_REMATCH[2]}"
            if [[ "$val" =~ ^\"(.*)\"[[:space:]]*$ ]]; then
                val="${BASH_REMATCH[1]}"
            elif [[ "$val" =~ ^\'(.*)\'[[:space:]]*$ ]]; then
                val="${BASH_REMATCH[1]}"
            else
                val="${val%%[[:space:]]#*}"
                val="${val%"${val##*[![:space:]]}"}"
            fi
            val="${val//\$\{HOME\}/$HOME}"
            val="${val//\$HOME/$HOME}"
            if [ -z "${!key:-}" ]; then
                export "$key=$val"
            fi
        fi
    done < "$env_file"
}

load_dotenv_safe "$DIR/.env"

AIM_HOST="${AIM_HOST:-0.0.0.0}"
AIM_PORT="${AIM_PORT:-8000}"
AIM_VENV_DIR="${AIM_VENV_DIR:-$DIR/backend/venv}"
AIM_MCP_DIR="${AIM_MCP_DIR:-$HOME/aim-mcp}"
CLOUDFLARED_BIN="${CLOUDFLARED_BIN:-$HOME/.local/bin/cloudflared}"
CLOUDFLARED_CONFIG="${CLOUDFLARED_CONFIG:-$HOME/.cloudflared/config.yml}"
AIM_PUBLIC_URL="${AIM_PUBLIC_URL:-http://localhost:${AIM_PORT}}"
AIM_MCP_PUBLIC_URL="${AIM_MCP_PUBLIC_URL:-}"
AIM_WS_PING_INTERVAL="${AIM_WS_PING_INTERVAL:-30}"
AIM_WS_PING_TIMEOUT="${AIM_WS_PING_TIMEOUT:-60}"
AIM_WS_MAX_QUEUE="${AIM_WS_MAX_QUEUE:-128}"
UVICORN_WS_ARGS=(--ws-ping-interval "$AIM_WS_PING_INTERVAL" --ws-ping-timeout "$AIM_WS_PING_TIMEOUT" --ws-max-queue "$AIM_WS_MAX_QUEUE")
USER_SYSTEMD_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
SYSTEMCTL_BIN="${AIM_SYSTEMCTL_BIN:-systemctl}"

# [Foreground Mode] Canonical single-process Uvicorn entrypoint (Docker & aim-connect.service)
if [ "${1:-}" = "--foreground" ]; then
    echo -e "\033[36m[1/1] Starting FastAPI Backend in foreground (${AIM_HOST}:${AIM_PORT})...\033[0m"
    cd "$DIR/backend" || exit 1
    if [ -x "$AIM_VENV_DIR/bin/uvicorn" ]; then
        exec "$AIM_VENV_DIR/bin/python3" "$AIM_VENV_DIR/bin/uvicorn" main:app --host "$AIM_HOST" --port "$AIM_PORT" "${UVICORN_WS_ARGS[@]}"
    else
        exec uvicorn main:app --host "$AIM_HOST" --port "$AIM_PORT" "${UVICORN_WS_ARGS[@]}"
    fi
fi

# Pre-flight first-run 3FA bootstrap: when run interactively on a TTY, print QR code,
# password, and passphrase to the foreground terminal before launching detached services (#206, #235).
TOTP_SECRET_PATH="${AIM_AUTH_DIR:+$AIM_AUTH_DIR/totp.secret}"
TOTP_SECRET_PATH="${TOTP_SECRET_PATH:-$DIR/backend/totp.secret}"
PASSWORD_HASH_PATH="${AIM_AUTH_DIR:+$AIM_AUTH_DIR/password.hash}"
PASSWORD_HASH_PATH="${PASSWORD_HASH_PATH:-$DIR/backend/password.hash}"
PASSPHRASE_HASH_PATH="${AIM_AUTH_DIR:+$AIM_AUTH_DIR/passphrase.hash}"
PASSPHRASE_HASH_PATH="${PASSPHRASE_HASH_PATH:-$DIR/backend/passphrase.hash}"
if [ -t 1 ] && { [ ! -f "$TOTP_SECRET_PATH" ] || [ ! -f "$PASSWORD_HASH_PATH" ] || [ ! -f "$PASSPHRASE_HASH_PATH" ]; }; then
    if [ -x "$DIR/backend/venv/bin/python3" ]; then
        (cd "$DIR/backend" && "$DIR/backend/venv/bin/python3" -c "import main")
    elif command -v python3 >/dev/null 2>&1; then
        (cd "$DIR/backend" && python3 -c "import main")
    fi
fi

listen_pid_main() {
    if [ "$AIM_PORT" = "8000" ]; then
        lsof -tiTCP:8000 -sTCP:LISTEN 2>/dev/null | head -n 1
    else
        lsof -tiTCP:"$AIM_PORT" -sTCP:LISTEN 2>/dev/null | head -n 1
    fi
}

is_supervised_systemd_mode() {
    if [ "${AIM_FORCE_TMUX_MODE:-0}" = "1" ]; then
        return 1
    fi
    if { [ -n "${PYTEST_CURRENT_TEST:-}" ] || [ "${AIM_CONNECT_TEST:-0}" = "1" ]; } && [ "${AIM_FAKE_SYSTEMCTL_ACTIVE:-0}" != "1" ]; then
        return 1
    fi
    if [ ! -f "$USER_SYSTEMD_DIR/aim-connect.service" ]; then
        return 1
    fi
    if ! command -v "$SYSTEMCTL_BIN" >/dev/null 2>&1; then
        return 1
    fi
    if [ "${AIM_FAKE_SYSTEMCTL_ACTIVE:-0}" = "1" ]; then
        return 0
    fi
    "$SYSTEMCTL_BIN" --user show-environment >/dev/null 2>&1
}

# ==============================================================================
# MODE A: OS-Supervised systemd --user Control Plane (#322)
# ==============================================================================
if is_supervised_systemd_mode; then
    if [ "${1:-}" = "--restart" ]; then
        echo -e "\033[33m[--restart] Recycling supervised systemd services...\033[0m"
        tmux kill-session -t aim-backend 2>/dev/null
        tmux kill-session -t aim-ngrok 2>/dev/null
        tmux kill-session -t aim-connect-workspace 2>/dev/null
        "$SYSTEMCTL_BIN" --user restart aim-connect.service
        if [ -f "$AIM_MCP_DIR/start_mcp.sh" ] && [ -f "$USER_SYSTEMD_DIR/aim-mcp.service" ]; then
            "$SYSTEMCTL_BIN" --user restart aim-mcp.service
        fi
        if [ -f "$CLOUDFLARED_CONFIG" ] && [ -f "$USER_SYSTEMD_DIR/aim-cloudflared.service" ]; then
            "$SYSTEMCTL_BIN" --user restart aim-cloudflared.service
        fi
    else
        PID_8000="$(listen_pid_main)"
        if "$SYSTEMCTL_BIN" --user is-active --quiet aim-connect.service && [ -n "$PID_8000" ]; then
            echo -e "\033[92m[1/3] FastAPI Backend active via systemd on :${AIM_PORT} (PID $PID_8000)\033[0m"
        else
            if [ -n "$PID_8000" ]; then
                echo -e "\033[33m[1/3] Handing off unmanaged :${AIM_PORT} listener (PID $PID_8000) to aim-connect.service...\033[0m"
                kill "$PID_8000" 2>/dev/null
                for _ in {1..30}; do
                    [ -z "$(listen_pid_main)" ] && break
                    sleep 0.1
                done
            fi
            echo -e "\033[36m[1/3] Starting supervised aim-connect.service (:${AIM_PORT})...\033[0m"
            "$SYSTEMCTL_BIN" --user start aim-connect.service
        fi

        PID_8001="$(lsof -tiTCP:8001 -sTCP:LISTEN 2>/dev/null | head -n 1)"
        if [ -n "$PID_8001" ]; then
            echo -e "\033[92m[2/3] MCP Server already running on :8001 (PID $PID_8001)\033[0m"
        elif [ -f "$AIM_MCP_DIR/start_mcp.sh" ] && [ -f "$USER_SYSTEMD_DIR/aim-mcp.service" ]; then
            echo -e "\033[36m[2/3] Starting supervised aim-mcp.service (:8001)...\033[0m"
            "$SYSTEMCTL_BIN" --user start aim-mcp.service
        else
            echo -e "\033[33m[2/3] Skipping MCP Server ($AIM_MCP_DIR/start_mcp.sh not found)\033[0m"
        fi

        PID_CF="$(pgrep -f "cloudflared tunnel" 2>/dev/null | head -n 1)"
        if [ -n "$PID_CF" ]; then
            echo -e "\033[92m[3/3] Cloudflared Tunnel already active (PID $PID_CF)\033[0m"
        elif [ -f "$CLOUDFLARED_CONFIG" ] && [ -f "$USER_SYSTEMD_DIR/aim-cloudflared.service" ]; then
            echo -e "\033[36m[3/3] Starting supervised aim-cloudflared.service...\033[0m"
            "$SYSTEMCTL_BIN" --user start aim-cloudflared.service
        else
            echo -e "\033[33m[3/3] Skipping Cloudflared Tunnel ($CLOUDFLARED_CONFIG not found)\033[0m"
        fi
    fi

    echo -e "\n\033[92m==========================================\033[0m"
    echo -e "\033[92m🚀 SYSTEM ONLINE & SUPERVISED (systemd)!\033[0m"
    echo -e "Your URL: \033[93m$AIM_PUBLIC_URL\033[0m"
    if [ -n "$AIM_MCP_PUBLIC_URL" ]; then
        echo -e "Your MCP: \033[93m$AIM_MCP_PUBLIC_URL\033[0m"
    fi
    echo -e "To access, scan the backend TOTP code and punch the PIN into the web lock screen."
    echo -e "\033[92m==========================================\033[0m\n"
    exit 0
fi

# ==============================================================================
# MODE B: Automatic Tmux Fallback (non-systemd hosts, macOS, containers)
# ==============================================================================
if [ "${1:-}" = "--restart" ]; then
    echo -e "\033[33m[--restart] Stopping existing aim-connect-workspace session and tunnels...\033[0m"
    tmux kill-session -t aim-backend 2>/dev/null
    tmux kill-session -t aim-ngrok 2>/dev/null
    tmux kill-session -t aim-connect-workspace 2>/dev/null
    pkill -f "cloudflared tunnel" 2>/dev/null
    pkill -f "./ngrok" 2>/dev/null
fi

ensure_window() {
    local win="$1"
    if ! tmux list-windows -t aim-connect-workspace -F "#{window_name}" 2>/dev/null | grep -qx "$win"; then
        tmux new-window -t aim-connect-workspace -n "$win"
    fi
}

if ! tmux has-session -t aim-connect-workspace 2>/dev/null; then
    tmux new-session -d -s aim-connect-workspace -n "servers"
else
    ensure_window "servers"
fi

PID_8000="$(listen_pid_main)"
if [ -n "$PID_8000" ]; then
    echo -e "\033[92m[1/3] FastAPI Backend already running on :${AIM_PORT} (PID $PID_8000)\033[0m"
else
    echo -e "\033[36m[1/3] Starting FastAPI Backend (Port ${AIM_PORT})...\033[0m"
    if [ -x "$AIM_VENV_DIR/bin/uvicorn" ]; then
        tmux send-keys -t aim-connect-workspace:servers "cd \"$DIR/backend\" && \"$AIM_VENV_DIR/bin/python3\" \"$AIM_VENV_DIR/bin/uvicorn\" main:app --host $AIM_HOST --port $AIM_PORT ${UVICORN_WS_ARGS[*]}" Enter
    else
        tmux send-keys -t aim-connect-workspace:servers "cd \"$DIR/backend\" && uvicorn main:app --host $AIM_HOST --port $AIM_PORT ${UVICORN_WS_ARGS[*]}" Enter
    fi
fi

PID_8001="$(lsof -tiTCP:8001 -sTCP:LISTEN 2>/dev/null | head -n 1)"
if [ -n "$PID_8001" ]; then
    ensure_window "mcp"
    echo -e "\033[92m[2/3] MCP SSE Server already running on :8001 (PID $PID_8001)\033[0m"
elif [ -f "$AIM_MCP_DIR/start_mcp.sh" ]; then
    ensure_window "mcp"
    echo -e "\033[36m[2/3] Starting MCP SSE Server (Port 8001)...\033[0m"
    tmux send-keys -t aim-connect-workspace:mcp "cd \"$AIM_MCP_DIR\" && ./start_mcp.sh" Enter
else
    echo -e "\033[33m[2/3] Skipping MCP SSE Server ($AIM_MCP_DIR/start_mcp.sh not found)\033[0m"
fi

PID_CF="$(pgrep -f "cloudflared tunnel" 2>/dev/null | head -n 1)"
if [ -n "$PID_CF" ]; then
    ensure_window "cloudflared"
    echo -e "\033[92m[3/3] Cloudflared Tunnel already active (PID $PID_CF)\033[0m"
elif [ -f "$CLOUDFLARED_CONFIG" ]; then
    ensure_window "cloudflared"
    echo -e "\033[36m[3/3] Opening Secure Cloudflared Tunnel...\033[0m"
    tmux send-keys -t aim-connect-workspace:cloudflared "\"$CLOUDFLARED_BIN\" tunnel --config \"$CLOUDFLARED_CONFIG\" run" Enter
else
    echo -e "\033[33m[3/3] Skipping Cloudflared Tunnel ($CLOUDFLARED_CONFIG not found)\033[0m"
fi

echo -e "\n\033[92m==========================================\033[0m"
echo -e "\033[92m🚀 SYSTEM ONLINE & SECURE!\033[0m"
echo -e "Your URL: \033[93m$AIM_PUBLIC_URL\033[0m"
if [ -n "$AIM_MCP_PUBLIC_URL" ]; then
    echo -e "Your MCP: \033[93m$AIM_MCP_PUBLIC_URL\033[0m"
fi
echo -e "To access, scan the backend TOTP code and punch the PIN into the web lock screen."
echo -e "\033[92m==========================================\033[0m\n"
