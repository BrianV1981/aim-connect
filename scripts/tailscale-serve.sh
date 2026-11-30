#!/usr/bin/env bash
# Zero-domain Tailscale HTTPS & tailnet helper for AIM-Connect (#338).
# Usage:
#   ./scripts/tailscale-serve.sh on [port]     # Expose https://<machine>.<tailnet>.ts.net -> localhost:<port>
#   ./scripts/tailscale-serve.sh off           # Stop tailscale serve proxy
#   ./scripts/tailscale-serve.sh status [port] # Print Tailscale IP, MagicDNS URL, and serve status

set -euo pipefail

ACTION="${1:-status}"
PORT="${2:-${AIM_PORT:-8000}}"

if ! command -v tailscale >/dev/null 2>&1; then
    echo "[ERROR] 'tailscale' CLI not found. Install from https://tailscale.com/download first." >&2
    exit 1
fi

TS_IP="$(tailscale ip -4 2>/dev/null | head -n 1 || true)"

case "$ACTION" in
    on)
        echo "[tailscale] Routing tailnet HTTPS -> http://127.0.0.1:${PORT} ..."
        tailscale serve --bg "${PORT}"
        echo "[OK] Tailscale HTTPS proxy active (supports FaceID / TouchID / YubiKey WebAuthn Passkeys)."
        tailscale serve status || true
        ;;
    off)
        echo "[tailscale] Turning off tailscale serve proxy..."
        tailscale serve --https=443 off 2>/dev/null || tailscale serve reset
        echo "[OK] Tailscale HTTPS proxy stopped."
        ;;
    status)
        echo "[tailscale] Tailnet IPv4 : ${TS_IP:-unavailable}"
        if [ -n "$TS_IP" ]; then
            echo "  - Option A (Recommended — HTTPS + Passkeys): ./scripts/tailscale-serve.sh on ${PORT}"
            echo "  - Option B (Direct Tailnet HTTP): set AIM_TAILSCALE_MODE=true in .env -> http://${TS_IP}:${PORT}"
        fi
        tailscale serve status 2>/dev/null || true
        ;;
    *)
        echo "Usage: $0 {on|off|status} [port]" >&2
        exit 2
        ;;
esac
