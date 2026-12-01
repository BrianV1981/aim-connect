# AIM-Connect: Startup Guide (Ngrok)

This guide shows how to expose a single-port AIM-Connect deployment (`http://127.0.0.1:8000`) over HTTPS using **Ngrok**.

> [!IMPORTANT]
> **Always Tunnel Port `8000` (Compiled Production Bundle):**
> Never expose the local Vite development server publicly. Tunneling FastAPI `:8000` ensures all traffic receives AIM-Connect's `Content-Security-Policy`, HTTPS/Origin enforcement, and per-IP rate limiting.

---

## 1. Build & Start AIM-Connect (`:8000`)

From the root of your clone:

```bash
./scripts/quickstart.sh   # one-time frontend dist/ build + Python virtualenv setup
./startup.sh              # starts FastAPI on :8000 (prints 3FA credentials on first boot)
```

---

## 2. Start the Ngrok HTTPS Tunnel to `:8000`

Authenticate your local `ngrok` CLI once (`ngrok config add-authtoken <TOKEN>`), then bind your static Ngrok HTTPS domain to `127.0.0.1:8000`:

```bash
tmux new-session -d -s aim_ngrok "ngrok http --url=your-static-domain.ngrok-free.app 8000"
```

*(Note: AIM-Connect does not read Ngrok tokens from `.env`; `ngrok` manages its own CLI config under `~/.config/ngrok/ngrok.yml`).*

---

## 3. Safe Service Operations

* **Recycle only the `:8000` backend without dropping your tunnel:**
  ```bash
  ./backend/restart_server.sh
  ```
* **Watch the Ngrok tunnel status:**
  ```bash
  tmux attach -t aim_ngrok   # detach with Ctrl+B, then D
  ```
* **Stop only the Ngrok tunnel session:**
  ```bash
  tmux kill-session -t aim_ngrok
  ```
  *(Avoid destroying the entire `tmux` server indiscriminately, as doing so terminates all active AI agent workspaces).*
