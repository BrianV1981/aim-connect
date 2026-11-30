# AIM-Connect

[![MIT License](https://img.shields.io/badge/License-MIT-00FFA3.svg?style=flat-square&labelColor=050505)](LICENSE)
[![Try Interactive Demo](https://img.shields.io/badge/LIVE_DEMO-Interactive_Browser_Preview-00FFA3?style=for-the-badge&logo=googlechrome&logoColor=050505&labelColor=050505)](https://brianv1981.github.io/aim-connect/)
[![Buy Me A Coffee](https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png)](https://buymeacoffee.com/brianv1981)

**The `tmux` AI agent cockpit that is safe to expose to the internet and brings every agent back into its exact conversation after a reboot.**

Run `Claude Code`, `Codex`, `OpenCode`, `Grok`, or `Antigravity` inside normal `tmux` sessions on your Linux or WSL2 machine, then supervise, read, edit code, and approve prompts from any phone or laptop browser—protected by 3-factor login, FaceID/TouchID passkeys, and optional browser-to-host `AES-256-GCM` WebSocket encryption. No SSH keys on client devices, no native app to install, and `$0` monthly SaaS fees.

<p align="center">
  <a href="https://brianv1981.github.io/aim-connect/">
    <img src="docs/screenshots/emerald-matrix-showcase.png" alt="Try the interactive AIM-Connect browser demo" width="880" />
  </a>
  <br />
  <sub><a href="https://brianv1981.github.io/aim-connect/"><strong>Click to try the interactive browser demo</strong></a> (runs entirely in your browser, no install needed).</sub>
</p>

## ⚡ 3-Command Quick Start (Linux / WSL2)

```bash
git clone https://github.com/BrianV1981/aim-connect.git && cd aim-connect
./scripts/quickstart.sh          # builds the web UI + Python virtualenv
./startup.sh                     # prints your one-time 3FA login codes & starts http://localhost:8000
```

On first launch, `./startup.sh` prints your **TOTP QR code**, **Admin Password**, and **Passphrase** once in your terminal—save all three before closing the window (`rm backend/passphrase.hash && ./startup.sh` regenerates a lost factor on the host TTY).

<p align="center">
  <img src="docs/screenshots/safe-boot-restore.gif" alt="Cold-boot Safe Mode -> Selective Session Restore -> Exact CLI Conversation Resume" width="880" />
</p>

---

## Why AIM-Connect Instead of Another `tmux` Web UI?

| What You Need | How AIM-Connect Handles It |
| :--- | :--- |
| **Safe over public HTTPS or Tailscale** | 3FA (Passphrase + Password + TOTP), FIDO2 Passkeys (**FaceID / TouchID / YubiKey**), rate limiting, IP allowlists, and optional client-side `AES-256-GCM` WebSocket E2EE. |
| **Survives reboots without RAM stampedes** | Supervised `systemd --user` Safe-Boot comes online in `<2s` without auto-spawning 15 heavy CLIs at once; reopen everything or pick specific saved sessions in `SelectiveRestoreModal`, resuming each pane's **exact** conversation (`claude -r`, `codex resume`, `opencode -s`, `grok -r`, `agy --conversation`). |
| **Clean LLM Chat View + Raw `tmux` Terminal** | Opens AI agent sessions in formatted Markdown **Chat View** with smart stick-to-bottom autoscroll (pauses the moment you scroll up) and inline permission-gate approval buttons—or flip to interactive `xterm.js` **Raw Terminal** anytime. |
| **Built-in IDE, Diffs & Co-Pilot Browser** | Split-pane Monaco code editor + side-by-side Git **Diff** viewer (`HTTP 409` `mtime` conflict guard), SQLite `FTS5` **Forensics** search, and an embedded `--headless=new` Chromium Co-Pilot Browser with isolated background agent tabs and human 2FA takeover. |
| **Works comfortably on a phone** | Standalone installable PWA with per-server monogrammed icons, `🔊` **Neural TTS** spoken summaries (offline `piper` ONNX or Edge Neural voices), `✋ Waiting` audio chimes, multi-row composer, and a developer keybar (`Tab`, `Esc`, sticky `Ctrl`) that suppresses mobile autocorrect ghosting. |

---

## 🚀 Core Capabilities

*   **Multi-Session AI Fleet Cockpit (`Fleet Sidebar`):** Monitor concurrent `Claude Code`, `Codex`, `OpenCode`, `Grok`, `Antigravity`, and plain `tmux` sessions with live state detection (`THINKING`, `✋ Waiting` chimes, `ERROR`, `IDLE`), `RECENT` MRU filtering, context-window meters, and `Cmd+K` instant search.
*   **Cold-Boot Safe Mode & Exact Conversation Restore:** Snapshot your `tmux` layout (protected by an Empty-Save Guardrail). On restore, every pane resumes its own saved conversation ID—even when two agents run in the same folder—paired with reversible WSL2 Always-On keepalive (`./scripts/wsl-keepalive.sh on | off | status`).
*   **Co-Pilot Browser V2 (`CDP :9222`):** Stream isolated subagent Chrome tabs inside a resizable split pane with zero focus theft, `<5ms` zero-VLM self-healing site maps, `🎯` Pick Element + console/network error injection to chat, favorites folders (`OPEN ALL`), file uploads, and clean Google 2FA sign-in handoff.
*   **Split-Pane Monaco IDE & Git Diff:** Browse files, read project docs in 1-tab reader mode, preview audio/video/images inline, edit code safely, and inspect working-tree Git diffs side-by-side with your terminal.
*   **Cross-Fleet Forensics, History & Token Grabber:** Search tool calls and transcripts across sessions via read-only SQLite `FTS5`, browse multi-session `HISTORY` with `.md` Flight Record export, and grab URLs (with automatic secret-query redaction), paths, IPs, and git SHAs from `2,000`-line scrollback.
*   **`🔊` Offline & Cloud Neural TTS:** Listen to spoken agent completion summaries hands-free via local offline `piper-tts` ONNX models, Microsoft Edge Neural voices, or browser Web Speech fallback.
*   **Multi-Server Switcher & Optional Sandbox Gateway:** Jump between multiple AIM-Connect machines (`Workstation`, `VPS`, `Lab`) with color-coded PWA icons, or opt in (`AIM_ENABLE_HOSTED_MODULES=true`, default `false`) to run multi-tenant `bwrap` sandbox seats signed by `AIM_GATEWAY_SIGNING_SECRET`.

---

## 🛠️ Manual Setup & Configuration

If you prefer running each setup step manually instead of `./scripts/quickstart.sh`:

1. **Configure `.env` (optional):**
   ```bash
   cp .env.example .env
   ```
   Common optional settings:
   - `ALLOWED_IPS`: Comma-separated allowlist of client IPs (leave blank to allow any authenticated IP).
   - `ALLOW_HTTP=true`: Allow plain HTTP on trusted private networks such as Tailscale (`100.x.x.x`) or local Docker bridges.
   - `AIM_PUBLIC_URL` / `CLOUDFLARED_CONFIG`: Public URL display and optional Cloudflare Tunnel config path.
2. **Build frontend & install backend:**
   ```bash
   cd frontend && npm ci && npm run build && cd ..
   cd backend && python3 -m venv venv && ./venv/bin/pip install -r requirements.txt && cd ..
   ```
3. **Start the server and capture first-run credentials:**
   ```bash
   ./startup.sh
   ```
   > ⚠️ Your TOTP QR code, Admin Password, and Passphrase are shown **once** on the host terminal and never exposed over web routes. To regenerate a lost factor on the host TTY: `rm backend/passphrase.hash && ./startup.sh` (or `backend/password.hash` / `backend/totp.secret`).
4. **Supervised Cold-Boot Service (Optional, Linux / WSL2 `systemd`):**
   ```bash
   ./scripts/install-headless-boot.sh --install --configure-tmux
   ```
   See [`docs/HEADLESS_BOOT_AND_RECOVERY.md`](docs/HEADLESS_BOOT_AND_RECOVERY.md) for full `systemd --user` and Windows Task Scheduler cold-boot details.
5. **Workspace Save/Restore Plugin (`tmux-resurrect`):**
   ```bash
   git clone https://github.com/tmux-plugins/tmux-resurrect ~/.tmux/plugins/tmux-resurrect
   echo "run-shell ~/.tmux/plugins/tmux-resurrect/resurrect.tmux" >> ~/.tmux.conf
   tmux source-file ~/.tmux.conf
   ```
   Then open **Settings → TMUX & BOOT** and click **SYNC** once (backs up `~/.tmux.conf.aim-bak`).

---

## 🐳 Deployment (Docker)

AIM-Connect includes a multi-stage `Dockerfile` and `docker-compose.yml`:
- **Stage 1** compiles the React frontend bundle (`node:20-bookworm-slim`).
- **Stage 2** runs FastAPI + `tmux` + `git` + `node`/`npm` + `python3` + `ripgrep` + `jq` + `openssh-client` as a non-root user (`appuser`) with `/api/health` checks.
- Persists 3FA hashes, TOTP secrets, and WebAuthn passkeys in `aim-auth-data` (`/app/auth_data`), and persists user-installed npm/pip agent CLIs in `aim-tools-data` (`/app/.local`).
- Binds `127.0.0.1:8000` on the host by default (override via `AIM_BIND_HOST` in `.env`).
- **Honest Docker vs. Bare-Metal Trade-Off:** Docker creates an **isolated container** `tmux` server—it cannot attach to pre-existing `tmux` sessions on your host OS, and embedded Chrome CDP (`:9222`) is not bundled inside the slim image. Use Docker when you want a self-contained sandbox (`docker exec -it aim-connect npm i -g @openai/codex opencode-ai`), and run natively via `./scripts/quickstart.sh && ./startup.sh` when you want to supervise your host machine's existing `tmux` sessions and local Chrome browser.

```bash
docker compose up -d --build
docker logs aim-connect -f   # capture your initial 3FA QR code, password, and passphrase
```

---

## 🌐 Remote Access: Tailscale, Cloudflare Tunnel, or Reverse Proxy

Out of the box, `./startup.sh` listens locally on `http://localhost:8000`. Pick the remote access path that fits how you work:

### 1. Tailscale (Fastest — Zero Domain Required)
- **Recommended — HTTPS & Passkeys (`./scripts/tailscale-serve.sh`):** Install Tailscale on your host and phone, then run `./scripts/tailscale-serve.sh on` (`tailscale serve --bg 8000`) to get an automatic `https://<machine>.<tailnet>.ts.net` TLS endpoint with WebAuthn FaceID/TouchID passkey support and zero public internet exposure.
- **Direct Tailnet IP (`http://100.x.x.x:8000`):** Set `AIM_TAILSCALE_MODE=true` in `.env` to trust WireGuard-encrypted Tailscale CGNAT/ULA peers (`100.64.0.0/10`) while still blocking unencrypted Wi-Fi/LAN HTTP (or set `ALLOW_HTTP=true` for custom private subnets; in Docker also set `AIM_BIND_HOST=100.x.x.x`).

### 2. Cloudflare Tunnel (Clientless Access From Any Browser)
- Bind port `8000` to your domain with `cloudflared`. AIM-Connect's 3FA + Passkeys + optional `AES-256-GCM` WebSocket E2EE protect your terminal even on a borrowed laptop with no VPN client installed.
- **Tip for smooth WebSocket streams:** Add `protocol: http2` at the top of `~/.cloudflared/config.yml` if residential UDP/QUIC buffers drop heavy terminal redraws.
- **WSL2 DNS Cache Tip:** If a brand-new tunnel hostname returns `NXDOMAIN` inside WSL2, set `[network] generateResolvConf = false` in `/etc/wsl.conf` and point `/etc/resolv.conf` to `1.1.1.1` / `8.8.8.8`.

### 3. Nginx / Caddy + Let's Encrypt
- On a VPS with a public IP, reverse-proxy HTTPS + WebSockets (`Upgrade` / `Connection` headers) directly to `127.0.0.1:8000`.

---

## 📖 How to Use the UI

*   **Fleet Sidebar, Repo Launcher & Workspace Save/Restore:** Open the **Fleet Sidebar** to switch `tmux` sessions, filter by `THINKING` / `NEW` / `RECENT`, launch local Git repositories via **`REPOS`**, resume an agent in an idle shell via **`RESUME`**, or save and selectively restore workspaces via **`SAVE` / `RESTORE`**.
*   **`CHAT VIEW` vs. `RAW TERM`:** Agent sessions default to **`CHAT VIEW`** with formatted Markdown, tool pills, inline permission-gate buttons, and smart stick-to-bottom autoscroll (scroll up anytime to pause; tap `↓` to jump back). Click **`CHAT VIEW`** in the subbar to switch to interactive **`RAW TERM`** (`xterm.js`), where scrolling up into `tmux copy-mode` surfaces a 1-tap `↓` button to exit scrollback cleanly.
*   **`Cmd+K` Command Palette & Token Grabber:** Press `Cmd+K` (`Ctrl+K`) to jump across sessions, run macros, switch servers, or open **GRAB** to copy URLs (secrets redacted), file paths, IPs, and git SHAs from scrollback.
*   **Split-Pane Files, Docs & Git Diff:** Tap `FILES` to browse your repo side-by-side with your chat/terminal, read Markdown docs in `1-TAB` mode, preview media, edit in Monaco, or inspect side-by-side Git diffs.
*   **Co-Pilot Browser (`🌐 BROWSER`):** Select `BROWSER` in the `[TERMINAL | BROWSER | FILES]` bar (or mobile dock) to view the embedded `--headless=new` Chrome session (`127.0.0.1:9222`). Follow color-coded leased agent tabs in `WATCH ONLY` mode, toggle `CONTROL ON` + `TYPE / 2FA` (or `CLEAN LOGIN` / `POPOUT LIVE`) to complete sign-in gates, inspect DOM nodes with `🎯`, manage favorites folders, and use `📷+` **Screenshot-to-Conversation** (with canvas markup) or `⬇` Downloads.
*   **Forensics, Voice & Mobile Keybar:** Open **FORENSICS** for SQLite `FTS5` transcript search and swarm activity, tap `🎤` / `🔊` for voice dictation and Neural TTS readback, or toggle `KB ON` for the mobile developer keybar.
*   **Settings (`⚙️`):** Configure appearance themes, plain-English `?` help bubbles on every control, `TMUX & BOOT` safe-boot/WSL2 keepalive switches, **FaceID / TouchID** passkeys, server badges, and `AES-256-GCM` E2EE.

---

> [!CAUTION]
> **FULL TERMINAL ACCESS**
> AIM-Connect grants full shell execution rights as the OS user running the backend. Always expose remote access over HTTPS (Tailscale Serve, Cloudflare Tunnel, or TLS reverse proxy), keep `.env` and `backend/*.secret` / `*.hash` out of version control, and see [`SECURITY.md`](SECURITY.md) for the threat model and vulnerability reporting contact.

---

## 🧪 Testing

```bash
cd backend
./venv/bin/python3 -m pytest tests/ test_auth.py -q
```

**465+ automated tests (170+ core backend/security assertions + UI, restore, browser, and shareability contracts)** run locally and on GitHub Actions CI on every push and pull request.

---

☕ **Support the project:** [Buy Me a Coffee](https://buymeacoffee.com/brianv1981) · **Related tools:** [A.I.M. Ecosystem Directory](https://github.com/BrianV1981/aim-ecosystem)
