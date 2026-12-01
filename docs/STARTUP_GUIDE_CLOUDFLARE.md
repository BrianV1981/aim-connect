# AIM-Connect: Startup Guide (Cloudflare Tunnel)

This guide shows how to expose a single-port AIM-Connect deployment (`http://127.0.0.1:8000`) over HTTPS using **Cloudflare Tunnel (`cloudflared`)**.

> [!IMPORTANT]
> **Always Tunnel Port `8000` (Compiled Production Bundle):**
> Never expose the local Vite development server publicly. Tunneling FastAPI `:8000` ensures all traffic passes through AIM-Connect's `Content-Security-Policy`, HTTPS enforcement, WebSocket `Origin` checks, and `CF-Connecting-IP` rate-limit protections.

---

## 1. Build & Start AIM-Connect (`:8000`)

From the root of your clone:

```bash
./scripts/quickstart.sh   # one-time frontend dist/ build + Python virtualenv setup
./startup.sh              # starts FastAPI on :8000 (prints 3FA credentials on first boot)
```

---

## 2. Expose Port `8000` via Cloudflare

### Option A: Named Cloudflare Tunnel (Recommended for Permanent Domains)
1. Create a dedicated tunnel for this machine (`cloudflared tunnel create aim-node-1`). **Never reuse the same tunnel UUID across two machines simultaneously.**
2. Configure `~/.cloudflared/config.yml` (adding `protocol: http2` prevents residential UDP/QUIC buffer drops on heavy terminal streams):
   ```yaml
   tunnel: <YOUR-TUNNEL-UUID>
   credentials-file: /home/<user>/.cloudflared/<YOUR-TUNNEL-UUID>.json
   protocol: http2

   ingress:
     - hostname: aim.example.com
       service: http://127.0.0.1:8000
     - service: http_status:404
   ```
3. Set `CLOUDFLARED_CONFIG="$HOME/.cloudflared/config.yml"` in `.env` and re-run `./startup.sh` (or install supervised boot units via `./scripts/install-headless-boot.sh --install --start`).

### Option B: Ephemeral Quick Tunnel (Rapid Testing Without a Domain)
```bash
tmux new-session -d -s aim_quick_tunnel "cloudflared tunnel --url http://127.0.0.1:8000"
tmux capture-pane -pt aim_quick_tunnel | grep trycloudflare.com
```

---

## 3. Safe Service Operations

* **Recycle only the `:8000` backend (keeps tunnels and agent sessions alive):**
  ```bash
  ./backend/restart_server.sh
  ```
* **Inspect running `tmux` sessions:**
  ```bash
  tmux ls
  ```
* **Stop only a temporary Quick Tunnel session:**
  ```bash
  tmux kill-session -t aim_quick_tunnel
  ```
  *(Avoid destroying the entire `tmux` server indiscriminately, as doing so terminates all active AI agent workspaces).*
