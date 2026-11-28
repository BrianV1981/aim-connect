#!/bin/bash

# Safely recycle the :8000 Uvicorn server without killing sibling MCP or cloudflared services (#201/#206/#322).
# Routes through `systemctl --user restart aim-connect.service` when supervised systemd units are installed,
# with automatic tmux PID-recycle fallback on non-systemd hosts.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AIM_PORT="${AIM_PORT:-8000}"
USER_SYSTEMD_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
SYSTEMCTL_BIN="${AIM_SYSTEMCTL_BIN:-systemctl}"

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

if is_supervised_systemd_mode; then
    echo "🔄 Recycling supervised aim-connect.service on :${AIM_PORT} via systemd..."
    MAIN_PID="$("$SYSTEMCTL_BIN" --user show -p MainPID --value aim-connect.service 2>/dev/null || echo 0)"
    PID_8000="$(listen_pid_main)"
    if [ -n "$PID_8000" ] && [ "$PID_8000" != "$MAIN_PID" ]; then
        kill "$PID_8000" 2>/dev/null
        for _ in {1..30}; do
            [ -z "$(listen_pid_main)" ] && break
            sleep 0.1
        done
    fi
    "$SYSTEMCTL_BIN" --user restart aim-connect.service
    echo "🚀 Supervised aim-connect.service restarted cleanly (MCP & cloudflared untouched)!"
    exit 0
fi

echo "🛑 Stopping existing Uvicorn server on :${AIM_PORT}..."

PID_8000="$(listen_pid_main)"
if [ -n "$PID_8000" ]; then
    kill "$PID_8000" 2>/dev/null
fi

echo "⏳ Waiting for port ${AIM_PORT} to clear..."
for _ in {1..50}; do
    if [ -z "$(listen_pid_main)" ]; then
        break
    fi
    sleep 0.1
done

if [ -n "$(listen_pid_main)" ]; then
    echo "❌ Error: Port ${AIM_PORT} is still in use. Restart failed."
    exit 1
fi

echo "✅ Port ${AIM_PORT} is clear. Relaunching in aim-connect-workspace:servers via startup.sh..."
"$REPO_ROOT/startup.sh"
echo "🚀 Server restart command sent successfully!"
