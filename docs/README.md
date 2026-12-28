# 📖 AIM-Connect Documentation Wiki

Welcome to the **AIM-Connect** documentation hub.

While the root [README.md](../README.md) provides a 3-command quick start, this `docs/` directory contains architecture specs, deployment topologies, operational SOPs, and historical design records.

---

## 🧭 Dual-Use Architecture Overview

AIM-Connect supports two distinct operating modes from a single codebase (controlled via `AIM_ENABLE_HOSTED_MODULES` in `.env`):

1. **Mode A — Personal / Self-Hosted AI Fleet Cockpit (`AIM_ENABLE_HOSTED_MODULES=false`, Default):** Supervises local `tmux` coding agents (`Claude Code`, `Codex`, `OpenCode`, `Grok`, `Antigravity`), Co-Pilot Browser (`CDP :9222`), Split-Pane Monaco IDE, SQLite `FTS5` Forensics, Neural TTS, and Cold-Boot Selective Restore with OS user shell access.
2. **Mode B — Multi-Tenant Sandbox & Database Gateway (`AIM_ENABLE_HOSTED_MODULES=true`, Opt-In):** Provisions isolated Linux Bubblewrap (`bwrap`) subscriber seats and metered read-only/per-contract SQLite workspaces authenticated via HMAC-signed gateway JWTs.

Both modes can run independently or pair across personal workstations and cloud VPS nodes via the Multi-Server Switcher (`AIM_PEER_SERVERS`).

---

## 🏛️ Architecture & Security

*   [**Agent Architecture & Handoff Guide**](./AGENT_ARCHITECTURE.md) — Complete `backend/` module map, 4-layer auth & session-prefix RBAC, WebSocket PTY & E2EE framing, and Mode A / Mode B boundaries.
*   [**Sandbox Model (`bwrap`)**](./SANDBOX_MODEL.md) — Mode B Bubblewrap filesystem isolation, shell-free `argv` spawning, read-only CLI mounts, and one-shot secret injection.
*   [**Mode B Least-Privilege `systemd` Isolation**](./MODE_B_SYSTEMD_ISOLATION.md) — Dedicated `User=aim-analyst` service sandboxing, cgroup `MemoryMax`/`CPUQuota` caps, and HTTP analyst gateway flags.
*   [**Inbound Agent Email (`@agents.<yourdomain>`)**](./INBOUND_AGENT_EMAIL.md) — Subdomain Cloudflare Email Routing Worker → HMAC-SHA256 webhook architecture, cryptographic `From:`-aligned DMARC/DKIM/SPF sender lock, and anti-prompt-injection guardrails.
*   [**Multi-Server Architecture**](./MULTI_SERVER_ARCHITECTURE.md) — Pairing multiple AIM-Connect servers via `node_identity.json`, mutual PWA `scope_extensions`, and FIDO2 Passkeys.

## 🌐 Deployment & Networking

*   [**Headless Boot, Supervised `systemd` & Break-Glass Recovery**](./HEADLESS_BOOT_AND_RECOVERY.md) — Out-of-`tmux` `systemd --user` supervision (`:8000`), Two-Stage Safe-Boot selective session restore, Windows 11 WSL2 `ONSTART`, and Tailscale SSH recovery.
*   [**Self-Hosted Reverse Proxy Architecture (Caddy)**](./SELF_HOSTED_PROXY_ARCHITECTURE.md) — Exposing port `8000` directly on a static-IP VPS with automatic Let's Encrypt TLS via Caddy.
*   [**Startup Guide (Cloudflare Tunnel)**](./STARTUP_GUIDE_CLOUDFLARE.md) — Exposing `:8000` over Cloudflare Named or Quick Tunnels without port forwarding.
*   [**Startup Guide (Ngrok)**](./STARTUP_GUIDE_NGROK.md) — Exposing `:8000` over an authenticated static Ngrok HTTPS endpoint.

## 🔧 Operations & UI Reference

*   [**Enterprise User Guide (Full UI Handbook)**](./USER_GUIDE.md) — Comprehensive, screenshot-illustrated walkthrough of the Cockpit, Fleet Sidebar, Chat View, File Explorer & Pinned Tabs, Inline Image Markup Editor, Co-Pilot Browser, Voice/Macros, and Settings/3FA (also searchable in-app under **Settings → `USER GUIDE`**).
*   [**Mobile Keyboard & Terminal Shortcuts**](./TERMINAL_SHORTCUTS.md) — Difference between `STANDARD ABC` (sticky `Ctrl` + QWERTY) and `HACKER KEYS` quick-action touch decks, plus essential `readline` / `tmux` shortcuts.
*   [**SOP: Wiring New Mode B Clients**](./WIRING_NEW_CLIENTS_SOP.md) — Standard operating procedure for provisioning Mode B `agent_workspaces/agent-<id>/` directories and per-contract SQLite databases.

## 🗄️ Exploratory & Historical Design Archive

Preserved pre-`v2.0` design explorations and articles (superseded where noted by current production specs above):

*   [**AIM-Connect Native App Whitepaper**](./NATIVE_APP_WHITEPAPER.md) — Exploratory comparison between the shipped PWA (`scope_extensions`) and a hypothetical React Native + OS Widget port.
*   [**Historical Feature Brief: Native HTML Scrollback**](./MOBILE_SCROLLING_UPGRADE.md) — Early design brief that led to `ScrollbackOverlay.jsx` (`RAW TERM`) and default Markdown `CHAT VIEW`.
*   [**Historical Vision: Multi-Tenant AI Hosting Platform**](./SOVEREIGN_AI_PLATFORM_VISION.md) — Early conceptual draft that evolved into Mode A (`CHAT VIEW` + `users.json` RBAC) and Mode B (`bwrap` gateway).
*   [**Historical Launch Article Draft (`v1.6` Era)**](./aim_connect_article.md) — Early long-form essay preserved for background context.

## 🔒 Security Policy & Changelog

See the root [SECURITY.md](../SECURITY.md) for vulnerability disclosure and threat model details, and [CHANGELOG.md](../CHANGELOG.md) for release notes.
