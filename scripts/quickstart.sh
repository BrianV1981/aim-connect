#!/usr/bin/env bash
# One-time local build helper for AIM-Connect (#336).
# Checks prerequisites, copies .env.example -> .env if missing, builds the React UI,
# and creates backend/venv with Python dependencies installed.

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

check_cmd() {
    if ! command -v "$1" >/dev/null 2>&1; then
        echo "[ERROR] Required command '$1' is not installed ($2)." >&2
        exit 1
    fi
}

check_cmd git "sudo apt install git"
check_cmd tmux "sudo apt install tmux"
check_cmd lsof "sudo apt install lsof"
check_cmd python3 "Python 3.10+ required"
check_cmd node "Node.js 20+ required"
check_cmd npm "npm required"

if [ "${1:-}" = "--check" ]; then
    echo "[OK] Prerequisites ready: git, tmux, lsof, python3, node, npm."
    exit 0
fi

if [ ! -f "$ROOT_DIR/.env" ] && [ -f "$ROOT_DIR/.env.example" ]; then
    cp "$ROOT_DIR/.env.example" "$ROOT_DIR/.env"
    chmod 600 "$ROOT_DIR/.env"
    echo "[1/3] Created .env from .env.example (0600)"
else
    echo "[1/3] Keeping existing .env"
fi

echo "[2/3] Building frontend production bundle..."
(
    cd "$ROOT_DIR/frontend"
    if [ -f package-lock.json ]; then
        npm ci
    else
        npm install
    fi
    npm run build
)

echo "[3/3] Setting up Python virtual environment..."
(
    cd "$ROOT_DIR/backend"
    if [ ! -x venv/bin/python3 ]; then
        python3 -m venv venv
    fi
    ./venv/bin/pip install --upgrade pip
    ./venv/bin/pip install -r requirements.txt
)

echo ""
echo "[READY] Build complete. Run ./startup.sh to print your one-time 3FA login codes and start :8000."
