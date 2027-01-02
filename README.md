# AIM-Connect

[![Release v2.1.0](https://img.shields.io/badge/Release-v2.1.0-00FFA3.svg?style=flat-square&labelColor=050505)](https://github.com/BrianV1981/aim-connect/releases/latest)
[![Apache-2.0 License](https://img.shields.io/badge/License-Apache_2.0-00FFA3.svg?style=flat-square&labelColor=050505)](LICENSE)
[![Try Interactive Demo](https://img.shields.io/badge/LIVE_DEMO-Interactive_Browser_Preview-00FFA3?style=for-the-badge&logo=googlechrome&logoColor=050505&labelColor=050505)](https://brianv1981.github.io/aim-connect/)
[![Buy Me A Coffee](https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png)](https://buymeacoffee.com/brianv1981)

**The `tmux` AI agent cockpit that is safe to expose to the internet and brings every agent back into its exact conversation after a reboot.**

Run `Claude Code`, `Codex`, `OpenCode`, `Grok`, or `Antigravity` inside normal `tmux` sessions on your Linux or WSL2 machine, then supervise, read, edit code, and approve prompts from any phone or laptop browser—protected by 3-factor login, FaceID/TouchID passkeys, and optional browser-to-host `AES-256-GCM` WebSocket encryption. No SSH keys on client devices, no native app to install, and `$0` monthly SaaS fees.

<p align="center">
  <a href="https://brianv1981.github.io/aim-connect/">
    <img src="docs/screenshots/emerald-matrix-showcase.png" alt="Try the interactive AIM-Connect browser demo" width="880" />
  </a>
  <br />
  <sub><a href="https://brianv1981.github.io/aim-connect/"><strong>Click to try the interactive browser demo</strong></a> (built directly from the React UI, no install needed).</sub>
</p>

## ⚡ 3-Command Quick Start (Linux / WSL2)

```bash
git clone https://github.com/BrianV1981/aim-connect.git && cd aim-connect
./scripts/quickstart.sh          # verifies host tools, builds web UI + Python virtualenv
./startup.sh                     # prints your one-time 3FA login codes & starts http://localhost:8000
```

On first launch, `./startup.sh` prints your **TOTP QR code**, **Admin Password**, and **Passphrase** once in your terminal—save all three before closing the window (`rm backend/passphrase.hash && ./startup.sh` regenerates a lost factor on the host TTY).

### 🔄 Upgrading an Existing Install

```bash
git pull origin master
./scripts/quickstart.sh          # rebuilds frontend bundle & syncs Python dependencies
./backend/restart_server.sh      # recycles :8000 safely (systemd KillMode=process preserves all tmux sessions)
```

<p align="center">
  <img src="docs/screenshots/safe-boot-restore.gif" alt="Cold-boot Safe Mode -> Selective Session Restore -> Exact CLI Conversation Resume" width="880" />
</p>

---

## 🧭 Dual-Use Architecture: Personal Cockpit (`Mode A`) + Sandbox Gateway (`Mode B`)

AIM-Connect operates cleanly in two distinct modes—either standalone or paired side-by-side across local and cloud machines via the Multi-Server Switcher (`AIM_PEER_SERVERS`):

| Operating Mode | Toggle & Default | Execution Boundary & Use Case |
| :--- | :--- | :--- |
| **Mode A — Personal / Self-Hosted AI Fleet Cockpit** | `AIM_ENABLE_HOSTED_MODULES=false` *(Default)* | Orchestrates your own local `tmux` AI coding fleet (`Claude Code`, `Codex`, `OpenCode`, `Grok`, `Antigravity`), Co-Pilot Browser (`CDP :9222`), Split-Pane Monaco IDE + Git Diffs, SQLite `FTS5` Forensics, Neural TTS, and Cold-Boot Selective Restore with full OS user shell access (optional `users.json` session-prefix RBAC for collaborators). |
| **Mode B — Multi-Tenant Sandbox & Per-Contract Database Gateway** | `AIM_ENABLE_HOSTED_MODULES=true` *(Opt-In)* | Headless cloud/team gateway spawning isolated Linux Bubblewrap (`bwrap`) workspaces (`agent_workspaces/agent-<id>/`) and per-contract read-only/metered SQLite databases (`shared_database/`) authenticated via HMAC-signed gateway JWTs (`AIM_GATEWAY_SIGNING_SECRET`). |

See [`docs/USER_GUIDE.md`](docs/USER_GUIDE.md) for the full screenshot-illustrated operator handbook (also searchable in-app under **Settings → `USER GUIDE`**), and [`docs/README.md`](docs/README.md) / [`docs/AGENT_ARCHITECTURE.md`](docs/AGENT_ARCHITECTURE.md) for architectural specs.

---

## 📦 System Requirements & Prerequisites

Ensure the core host packages are installed before running `./scripts/quickstart.sh`:

*   **Core Host Packages (Required on Bare Metal / WSL2):**
    *   `tmux` (`3.2+`), `git`, `lsof`, `python3` (`3.10+` with `python3-venv`), and `nodejs` (`v20+` with `npm`).
    *   *Debian / Ubuntu / WSL2 one-liner:* `sudo apt-get update && sudo apt-get install -y tmux git lsof python3 python3-venv` (plus Node.js 20+ via NodeSource or `nvm`).
*   **Optional Co-Pilot Browser (`CDP :9222`):**
    *   Install `google-chrome-stable` or `chromium` on the host (`BROWSER_BIN` overrides binary discovery) along with standard headless Linux shared libraries (`libnss3`, `libatk-bridge2.0-0`, `libgbm1`, `libasound2t64` / `libasound2`, `fonts-liberation`).
*   **Optional Offline Neural TTS (`🔊`):**
    *   Install `piper-tts` inside `backend/venv` (`./backend/venv/bin/pip install piper-tts`) and place `.onnx` + `.onnx.json` voice models in `~/.local/share/aim-voices/piper`. When absent, AIM-Connect falls back to Edge Neural TTS or browser Web Speech.
*   **Optional Mode B Sandboxing (`AIM_ENABLE_HOSTED_MODULES=true`):**
    *   Install `bubblewrap` (`sudo apt-get install -y bubblewrap` providing `bwrap`) on Linux hosts serving isolated multi-tenant subscriber seats.

---

## Why AIM-Connect Instead of Another `tmux` Web UI?

| What You Need | How AIM-Connect Handles It |
| :--- | :--- |
| **Safe over public HTTPS or Tailscale** | 3FA (Passphrase + Password + TOTP), FIDO2 Passkeys (**FaceID / TouchID / YubiKey**) with passwordless 1-tap single-user login by default, trusted-proxy client IP rate limiting, IP allowlists, and optional client-side `PBKDF2` + `AES-256-GCM` WebSocket E2EE. |
| **Survives reboots without RAM stampedes** | Supervised `systemd --user` Safe-Boot comes online in `<2s` without auto-spawning 15 heavy CLIs at once; reopen everything or pick specific saved sessions in `SelectiveRestoreModal`, resuming each pane's **exact** conversation (`claude -r`, `codex resume`, `opencode -s`, `grok -r`, `agy --conversation`). |
| **Clean LLM Chat View + Raw `tmux` Terminal** | Opens AI agent sessions (`Claude Code`, `Codex`, `OpenCode`, `Grok`, `Antigravity`) in formatted Markdown **Chat View** with smart stick-to-bottom autoscroll, live step checklist HUD, interactive **Prompt Cards**, and inline permission-gate buttons—or flip to interactive `xterm.js` **Raw Terminal** anytime. |
| **Built-in Offline-Ready IDE, Diffs & Co-Pilot Browser** | Locally bundled Monaco code editor (`script-src 'self'`, zero CDN dependency) + side-by-side Git **Diff** viewer (`HTTP 409` `mtime` conflict guard), SQLite `FTS5` **Forensics** search, and an embedded `--headless=new` Chromium Co-Pilot Browser with isolated background agent tabs and human 2FA takeover. |
| **Works comfortably on a phone** | Standalone installable PWA with mutual multi-server scope (`scope_extensions`), `🔊` **Neural TTS** spoken summaries (offline `piper` ONNX or Edge Neural voices), `✋ Waiting` audio chimes, multi-row composer, and a developer keybar (`Tab`, `Esc`, sticky `Ctrl`) that suppresses mobile autocorrect ghosting. |

---

## 🚀 Core Capabilities

*   **Multi-Session AI Fleet Cockpit (`Fleet Sidebar`):** Monitor concurrent `Claude Code`, `Codex`, `OpenCode`, `Grok`, `Antigravity`, and plain `tmux` sessions with live state detection (`THINKING`, `✋ Waiting` chimes, `ERROR`, `IDLE`), inline `⋮` session rename/delete actions, `RECENT` MRU filtering, context-window meters, and `Cmd+K` instant search.
*   **Cold-Boot Safe Mode & Exact Conversation Restore:** Snapshot your `tmux` layout (protected by an Empty-Save Guardrail). On restore, every pane resumes its own saved conversation ID—even when two agents run in the same folder—paired with reversible WSL2 Always-On keepalive (`./scripts/wsl-keepalive.sh on | off | status`).
*   **Co-Pilot Browser V2 (`CDP :9222`):** Stream lease-isolated subagent Chrome tabs (`--tab <lease>`) inside a resizable split pane with zero focus theft, live `🤖` cursor HUD, `<5ms` zero-VLM self-healing site maps, `🎯` Pick Element + console/network error injection to chat, favorites folders (`OPEN ALL`), file uploads, and recommended zero-CDP **`CLEAN DESKTOP LOGIN` → `SAVE COOKIES & RESUME CO-PILOT`** handoff for Passkeys, Google OAuth, SSO, and 2FA. When the last lease closes it performs an idle `:9222` auto-shutdown (freeing Chrome RAM to `0 MB`), and unleased blank tabs show an explicit `about:blank` overlay with `RELEASE & CLOSE TAB` instead of parking silently.
*   **Live Agent Telemetry HUD & Interactive Prompt Cards:** `CHAT VIEW` extracts Antigravity CLI's active tool call, step progress, elapsed timer, and `update_steps` checklist live without extra subprocesses (`#377`), and turns `AskQuestionModel` / `ToolConfirmationModel` gates into **Prompt Cards** with `1`–`9` direct-digit choices, multi-select checkboxes, write-in answer input, and one-tap `SUBMIT` / `NEXT` / `SKIP` controls (`#308`).
*   **Cross-OS A-Mail & Swarm Dispatch:** Built-in **A-Mail** (`amail` / `aim-mailbox`) inbox plus `/api/swarm/dispatch` hands tasks across Windows desktop harnesses and WSL2/Linux CLI agents with bounded one-hop closeouts and zero cloud relays; pair it with the companion **`aim-office`** 2.5D pixel command floor and optional local voice narrator.
*   **Split-Pane Monaco IDE & Git Diff:** Browse files, read project docs in 1-tab reader mode, preview audio/video/images inline, edit code safely offline or over Tailscale, and inspect working-tree Git diffs side-by-side with your terminal.
*   **Cross-Fleet Forensics, History & Token Grabber:** Search tool calls and transcripts across sessions via read-only SQLite `FTS5`, browse multi-session `HISTORY` with `.md` Flight Record export, and grab URLs (with automatic secret-query redaction), paths, IPs, and git SHAs from `2,000`-line scrollback.
*   **`🔊` Offline & Cloud Neural TTS:** Listen to spoken agent completion summaries hands-free via local offline `piper-tts` ONNX models, Microsoft Edge Neural voices, or browser Web Speech fallback.
*   **Multi-Server Switcher & Optional Sandbox Gateway:** Jump between paired AIM-Connect machines (`Workstation`, `Cloud VPS`, `Lab`) in 1 tap via `AIM_PEER_SERVERS`, or opt into **Mode B** (`AIM_ENABLE_HOSTED_MODULES=true`) to serve `bwrap` sandbox seats signed by `AIM_GATEWAY_SIGNING_SECRET`, including threaded `@agents.<domain>` inbound agent email via a Cloudflare Email Worker with From-aligned DMARC/DKIM/SPF sender lock and SQLite replay protection (see `docs/INBOUND_AGENT_EMAIL.md`).

---

## 🛠️ Manual Setup & Configuration

If you prefer running each setup step manually instead of `./scripts/quickstart.sh`:

1. **Configure `.env` (optional):**
   ```bash
   cp .env.example .env
   ```
   Common optional settings:
   - `ALLOWED_IPS`: Comma-separated allowlist of client IPs (leave blank to allow any authenticated IP).
   - `AIM_TAILSCALE_MODE=true`: Permit WireGuard-encrypted Tailscale CGNAT/ULA peers without enabling plain LAN HTTP.
   - `ALLOW_HTTP=true`: Allow plain HTTP on custom private bridges or VPN subnets.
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
   > ⚠️ Your TOTP QR code, Admin Password, and Passphrase are shown **once** on the host terminal and never exposed over web routes. To regenerate a lost factor on bare metal: `rm backend/passphrase.hash && ./backend/restart_server.sh` (or `backend/password.hash` / `backend/totp.secret`).
4. **Supervised Cold-Boot Service (Optional, Linux / WSL2 `systemd`):**
   ```bash
   ./scripts/install-headless-boot.sh --install --configure-tmux
   ```
   See [`docs/HEADLESS_BOOT_AND_RECOVERY.md`](docs/HEADLESS_BOOT_AND_RECOVERY.md) for full `systemd --user` and Windows Task Scheduler `ONSTART` cold-boot details.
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
- Persists 3FA hashes, TOTP secrets, WebAuthn passkeys, macros, and `tmux` restore state inside `aim-auth-data` (`/app/auth_data`), and persists user-installed npm/pip agent CLIs inside `aim-tools-data` (`/app/.local`).
- Binds `127.0.0.1:8000` on the host by default (`ALLOW_HTTP=false`; set `ALLOW_HTTP=true` in `.env` only when accessing over an unencrypted private Docker bridge without a TLS proxy, or override `AIM_BIND_HOST`).
- **Credential Reset in Docker:** Because container state lives inside `/app/auth_data` (`aim-auth-data` volume), reset a forgotten factor with:
  ```bash
  docker exec aim-connect rm -f /app/auth_data/passphrase.hash && docker restart aim-connect
  ```
- **Honest Docker vs. Bare-Metal Trade-Off:** Docker creates an **isolated container** `tmux` server—it cannot attach to pre-existing `tmux` sessions on your host OS, and embedded Chrome CDP (`:9222`) is not bundled inside the slim image. Use Docker when you want a self-contained sandbox (`docker exec -it aim-connect npm i -g @anthropic-ai/claude-code @openai/codex opencode-ai`), and run natively via `./scripts/quickstart.sh && ./startup.sh` when you want to supervise your host machine's existing `tmux` sessions and local Chrome browser.

```bash
docker compose up -d --build
docker logs aim-connect -f   # prints your initial 3FA QR code, password, and passphrase once
```

---

## 🌐 Remote Access: Tailscale, Cloudflare Tunnel, or Reverse Proxy

Out of the box, `./startup.sh` listens locally on `http://localhost:8000`. Pick the remote access path that fits how you work:

### 1. Tailscale (Fastest — Zero Domain Required)
- **Recommended — HTTPS & Passkeys (`./scripts/tailscale-serve.sh`):** Install Tailscale on your host and phone, then run `./scripts/tailscale-serve.sh on` (`tailscale serve --bg 8000`) to get an automatic `https://<machine>.<tailnet>.ts.net` TLS endpoint with WebAuthn FaceID/TouchID passkey support and zero public internet exposure.
- **Direct Tailnet IP (`http://100.x.x.x:8000`):** Set `AIM_TAILSCALE_MODE=true` in `.env` to trust WireGuard-encrypted Tailscale CGNAT/ULA peers (`100.64.0.0/10`) while still blocking unencrypted Wi-Fi/LAN HTTP (or set `ALLOW_HTTP=true` for custom private subnets; in Docker also set `AIM_BIND_HOST=100.x.x.x`).

### 2. Cloudflare Tunnel (Clientless Access From Any Browser)
- Bind port `8000` (never Vite `:5173`) to your domain with `cloudflared`. AIM-Connect's 3FA + Passkeys + trusted-proxy `CF-Connecting-IP` rate limiting + optional `AES-256-GCM` WebSocket E2EE protect your terminal even on a borrowed laptop with no VPN client installed.
- **Tip for smooth WebSocket streams:** Add `protocol: http2` at the top of `~/.cloudflared/config.yml` if residential UDP/QUIC buffers drop heavy terminal redraws.
- **Multi-Node Rule:** Give every machine its own dedicated Cloudflare tunnel UUID (never run the same tunnel UUID across two machines simultaneously, or Cloudflare edge load-balancing will drop WebSockets).

### 3. Nginx / Caddy + Let's Encrypt
- On a VPS with a public IP, reverse-proxy HTTPS + WebSockets (`Upgrade` / `Connection` headers) directly to `127.0.0.1:8000` (see [`docs/SELF_HOSTED_PROXY_ARCHITECTURE.md`](docs/SELF_HOSTED_PROXY_ARCHITECTURE.md)).

---

## 📖 How to Use the UI

*   **Fleet Sidebar, Repo Launcher & Workspace Save/Restore:** Open the **Fleet Sidebar** to switch `tmux` sessions, rename or terminate a running session via its `⋮` menu, filter by `THINKING` / `NEW` / `RECENT`, launch local Git repositories via **`REPOS`**, resume an agent in an idle shell via **`RESUME`**, or save and selectively restore workspaces via **`SAVE` / `RESTORE`**.
*   **`CHAT VIEW` vs. `RAW TERM`:** Agent sessions default to **`CHAT VIEW`** with formatted Markdown, tool pills, live step checklist HUD, interactive **Prompt Cards** for consent/question gates, and smart stick-to-bottom autoscroll (scroll up anytime to pause; tap `↓` to jump back). Click **`CHAT VIEW`** in the subbar to switch to interactive **`RAW TERM`** (`xterm.js`), where scrolling up into `tmux copy-mode` surfaces a 1-tap `↓` button to exit scrollback cleanly.
*   **`Cmd+K` Command Palette & Token Grabber:** Press `Cmd+K` (`Ctrl+K`) to jump across sessions, run macros, switch servers, or open **GRAB** to copy URLs (secrets redacted), file paths, IPs, and git SHAs from scrollback.
*   **Split-Pane Files, Docs & Git Diff:** Tap `FILES` to browse your repo side-by-side with your chat/terminal, read Markdown docs in `1-TAB` mode, preview media, edit in Monaco, or inspect side-by-side Git diffs.
*   **Co-Pilot Browser (`🌐 BROWSER`):** Select `BROWSER` in the `[TERMINAL | BROWSER | FILES]` bar (or mobile dock) to view the embedded `--headless=new` Chrome session (`127.0.0.1:9222`). Follow color-coded leased agent tabs (`--tab <lease>`) in `WATCH ONLY` mode, use **`CLEAN LOGIN` / `CLEAN DESKTOP LOGIN` → `SAVE COOKIES & RESUME CO-PILOT`** *(recommended for Passkeys, Google/SSO & 2FA)* or toggle `CONTROL ON` + `TYPE / 2FA` / `POPOUT LIVE` to complete sign-in gates, inspect DOM nodes with `🎯`, manage favorites folders, use `📷+` **Screenshot-to-Conversation** (with canvas markup) or `⬇` Downloads, release blank tabs from the `about:blank` overlay, and rely on idle `:9222` auto-shutdown when no leases remain.
*   **Forensics, Voice & Mobile Keybar:** Open **FORENSICS** for SQLite `FTS5` transcript search and swarm activity, tap `🎤` / `🔊` for voice dictation and Neural TTS readback, or toggle `KB ON` (`STANDARD ABC` sticky-`Ctrl` vs `HACKER KEYS` quick-deck; see [`docs/TERMINAL_SHORTCUTS.md`](docs/TERMINAL_SHORTCUTS.md)).
*   **Settings (`⚙️`):** Configure appearance themes, plain-English `?` help bubbles on every control, `TMUX & BOOT` safe-boot/WSL2 keepalive switches, **FaceID / TouchID** passkeys, server badges, and `PBKDF2` + `AES-256-GCM` E2EE.

---

> [!CAUTION]
> **FULL OS USER SHELL ACCESS (MODE A)**
> In default Mode A (`AIM_ENABLE_HOSTED_MODULES=false`), AIM-Connect grants full shell execution rights as the OS user running the backend (never run the backend as `root`). Always expose remote access over HTTPS (Tailscale Serve, Cloudflare Tunnel, or TLS reverse proxy), keep `.env` and `backend/*.secret` / `*.hash` out of version control, and see [`SECURITY.md`](SECURITY.md) for the threat model and vulnerability reporting contact.

---

## 🧪 Testing & Linting

Install the test dependencies (`requirements-test.txt`) once before running the test suite:

```bash
# Backend security, restore, sandbox, and contract suite
cd backend
./venv/bin/pip install -r requirements-test.txt
./venv/bin/python3 -m pytest tests/ test_auth.py -q

# Frontend unit tests, oxlint static analysis, and GitHub Pages demo bundle check
cd ../frontend
npm ci && npm test && npm run lint && npm run build:demo
```

**837+ automated tests (`737` backend pytest tests including `170+` core backend/security assertions + `100` frontend unit & Demo Parity Gate tests covering Mode B sandbox, Claude/Codex/OpenCode/Grok/AGY parity, restore, browser, crash diagnostics, themes, and shareability contracts)** run locally and on GitHub Actions CI on every push and pull request.

---

## 🧩 A.I.M. Ecosystem Companions

AIM-Connect is the cockpit hub for a set of companion tools that plug into the same supervised fleet:

*   **[`aim-browser`](https://github.com/BrianV1981/aim-browser):** Shared Chromium CDP engine + CLI powering lease-isolated tabs, zero-VLM self-healing Website Maps, and the live cursor HUD.
*   **[`aim-joshua`](https://github.com/BrianV1981/aim-joshua):** Cross-harness project brain with worktree gates, handoff batons, and the `aim-memory` LanceDB hybrid memory + `aim-skill-library` packs.
*   **[`aim-mailbox`](https://github.com/BrianV1981/aim-mailbox):** Cross-OS, cross-harness **A-Mail** (`amail`) transport used for swarm dispatch and bounded one-hop closeouts.
*   **[`aim-office`](https://github.com/BrianV1981/aim-office):** Optional 2.5D pixel command floor that visualizes A-Mail courier walks, agent wake states, and live telemetry.
*   **[`aim-tmux-dashboard`](https://github.com/BrianV1981/aim-tmux-dashboard) (`aim-dash`) & [`aim-cron-dashboard`](https://github.com/BrianV1981/aim-cron-dashboard) (`aim-cron`):** Pure-terminal TUI twin pack for fleet popups, token-redacting scrollback grabs, plain-English cron review, and crontab time-machine backups.
*   **[`aim-ecosystem`](https://github.com/BrianV1981/aim-ecosystem):** Directory and architecture hub for the full open-source suite.

---

## 📄 License

Apache License, Version 2.0 ([`LICENSE`](LICENSE) + [`NOTICE`](NOTICE)) — Copyright 2026 Brian (`@BrianV1981`), A.I.M. Ecosystem.

**User Guide:** [`docs/USER_GUIDE.md`](docs/USER_GUIDE.md) · **Documentation Wiki:** [`docs/README.md`](docs/README.md) · **Related tools:** [A.I.M. Ecosystem Directory](https://github.com/BrianV1981/aim-ecosystem)

---

<!-- AIM_COFFEE_START -->
## ☕ Built by One Person — Not a SaaS

> **Own your stack. Don’t rent a seat.**

I’m a solo developer — no corporate budget, no VC runway, no product team. I build and ship the **A.I.M. Ecosystem** in the open so more of us can own our stack instead of renting every layer until the terms change.

| Principle | What It Means Here |
| :--- | :--- |
| **Own your stack. Don’t rent a seat.** | Local, open-source infrastructure beats another meter, seat fee, or feature gate. |
| **Ask, don’t thrash.** | Agents should consult the Operator, their tools, and shared memory instead of blindly thrashing a repo until something sticks. |

**Why this stays open source:**

- **Paywall fatigue & rug-pulls are real.** Too many of us have built a daily workflow only to watch the good parts get metered, gated, or deprecated because someone else’s roadmap shifted. When a tool you rely on stops being *yours*, you rebuild — locally and portably.
- **“Just $X/seat/month” adds up fast.** Multiply that across every CLI, model host, browser, and dashboard, and independence dies by a thousand subscriptions.
- **Hope, not hype.** Share the wrenches. Keep the soul of the stack on your own machine.

**Apache-2.0** means you can self-host, audit, fork, and walk away with the code — with clear patent and brand boundaries (see [LICENSE](LICENSE) and [NOTICE](NOTICE)). If these tools save you time or seat fees, a coffee is optional gratitude — never required access:

<p align="center">
  <a href="https://buymeacoffee.com/brianv1981" target="_blank" rel="noopener noreferrer">
    <img src="https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png" alt="Buy Me A Coffee" height="44" />
  </a>
  &nbsp;&nbsp;
  <a href="https://brianv1981.github.io/aim-connect/" target="_blank" rel="noopener noreferrer">
    <img src="https://img.shields.io/badge/LIVE_DEMO-Interactive_Browser_Preview-00FFA3?style=for-the-badge&logo=googlechrome&logoColor=050505&labelColor=050505" alt="Try AIM-Connect Live Interactive Demo" height="44" />
  </a>
</p>
<p align="center">
  <sub>Flagship cockpit of the <a href="https://github.com/BrianV1981/aim-ecosystem"><strong>A.I.M. Ecosystem</strong></a> · <a href="https://brianv1981.github.io/aim-connect/"><strong>Try the Live Interactive Demo</strong></a></sub>
</p>
<!-- AIM_COFFEE_END -->
