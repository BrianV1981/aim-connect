# A.I.M. Connect — Agent Architecture & Handoff Guide

> **MANDATE:** Read this architectural reference before modifying backend routes, WebSocket handlers, or frontend state managers. AIM-Connect bridges a Python FastAPI control plane, a React 19 + Vite SPA (`xterm.js` + locally bundled `monaco-editor`), system `tmux` / PTY processes, Chrome DevTools Protocol (`:9222`), and optional Bubblewrap (`bwrap`) sandboxes.

> **Last Updated:** 2027-01-01 (`v2.1.0` — Post-`#368`–`#438` Release & Documentation Sync; supersedes `v2.0.2`)

---

## 1. Dual-Use Operating Model (`Mode A` vs. `Mode B`)

AIM-Connect supports two explicit operating modes controlled by `AIM_ENABLE_HOSTED_MODULES` (`backend/feature_flags.py`):

1. **Mode A — Personal / Self-Hosted AI Fleet Cockpit (`AIM_ENABLE_HOSTED_MODULES=false`, Default):**
   - Supervises local `tmux` sessions running `Claude Code`, `Codex`, `OpenCode`, `Grok`, `Antigravity`, or standard shells as the host OS user.
   - Provides formatted `CHAT VIEW` + `RAW TERM` (`xterm.js`), Co-Pilot Browser V2 (`CDP :9222`), Split-Pane Monaco IDE + Git Diffs, SQLite `FTS5` Forensics, Cold-Boot Selective Restore, and optional `users.json` session-prefix RBAC.
   - Mode B multi-tenant `/ws` JWT branches and `/api/joshua/*` + `/api/v1/leads` routers are unmounted/rejected (`WS 4003`).
2. **Mode B — Multi-Tenant Sandbox & Per-Contract Database Gateway (`AIM_ENABLE_HOSTED_MODULES=true`, Opt-In):**
   - Lazily mounts hosted gateway routers and enables HMAC-signed JWT authentication (`AIM_GATEWAY_SIGNING_SECRET`) on `/ws`, `/api/joshua/*`, `/api/v1/leads`, and `/api/fleet/*`.
   - Spawns per-subscriber Linux Bubblewrap (`bwrap`) sandboxes inside `agent_workspaces/agent-<id>/` with read-only `SQLITE_SELECT` authorizers and metered query budgets.

---

## 2. Backend Module Structure (`backend/`)

```text
backend/
├── main.py                      FastAPI orchestrator, trusted-proxy HTTPS/CSP middleware, auth/token state
├── config.py                    Shared runtime flags (ENABLE_E2EE, E2EE_SECRET) mutated atomically across modules
├── feature_flags.py             AIM_ENABLE_HOSTED_MODULES gate separating Mode A from Mode B
├── harness_registry.py          Single source of truth classifying claude, codex, opencode, grok, and agy
├── harness_transcript.py        Transcript normalization helpers for multi-harness JSONL streams
├── ws_handler.py                WebSocket /ws bridge (Plane A admin PTY, 4004 session_missing guard, & Mode B shell-free bwrap argv spawn)
├── e2ee.py                      Salted PBKDF2-HMAC-SHA256 (AIM2) + legacy SHA-256 AES-256-GCM framing
├── routes_auth.py               POST /api/auth (3FA + multi-slot TOTP replay cache), /api/logout, /api/health
├── routes_webauthn.py           FIDO2 Passkey registration & login with server-origin + peer allowlist checks
├── webauthn_manager.py          0600 webauthn.json storage & 60s-TTL atomic nonce challenge consumption
├── node_identity.py             Server badge metadata, AIM_PEER_SERVERS parsing, & PWA scope_extensions
├── routes_sessions.py           Tmux fleet telemetry, session CRUD + PATCH /api/sessions/{name} rename, Cold-Boot restore, E2EE toggle, Neural TTS
├── pane_sessions.py             Exact per-pane CLI conversation manifest (with rename migration) for Cold-Boot Selective Restore
├── recent_sessions.py           MRU session tracker persisted in AIM_AUTH_DIR
├── tmux_workspace_manager.py    tmux-resurrect snapshot parser, Empty-Save Guardrail, systemd-run cgroup scope, & timeout-guarded restore
├── routes_forensics.py          Live CHAT VIEW tailing (stat/mtime LRU cache, multi-reply merge, OpenCode SQL COUNT(*)), History Vault, FTS5 DB
├── routes_browser.py            Co-Pilot Browser V2 CDP (:9222) proxy, /ws/browser screencast, tab leases, maps
├── routes_files.py              Symlink-safe File Explorer CRUD, Git diffs, .env/AUTH_STATE_DIR deny guards
├── dashboard_jwt.py             Shared HMAC-SHA256 gateway JWT verifier (purpose, expiry, placeholder reject)
├── sandbox_smtp.py              Expiring workspace-bound loopback SMTP relay tokens & secret redaction
├── routes_agents.py             Mode B workspace setup, Grok OAuth, sandboxed /history HTML, symlink-safe /download
├── routes_fleet.py              Mode B JWT-authenticated subscriber session list/kill
├── routes_api.py                Mode B metered GET /api/v1/leads routed through SAFE_MASTER_COLUMNS & mute CTE
├── routes_joshua_analyst.py     Mode B Territory Analyst SSE loop (16,000-char AGENTS.md slice, signed ql quota claim), SQLITE_SELECT authorizer, & IP-pinned web_recon
├── tickets_bridge.py            Mode B PostgREST exact-match support ticket helper
├── opencode_providers.py        Mode B OpenCode provider config writer (pure JSON, zero shell interpolation)
├── opencode_skills.py           Mode B read-only skill mount builder for OpenCode sandboxes
└── grok_auth.py                 Mode B Grok OAuth PKCE helper
```

### Shared State & Path Portability (`main.py`)

All filesystem paths resolve dynamically from `AIM_CONNECT_ROOT` and `AUTH_STATE_DIR` (`AIM_AUTH_DIR`, defaulting to `backend/` on bare metal and `/app/auth_data` in Docker)—there are zero hardcoded `/home/<user>` paths in runtime code.

---

## 3. Authentication, Transport Trust & E2EE

1. **Trusted Proxy Resolution (`resolve_client_ip` & `is_secure_transport`):**
   - `CF-Connecting-IP`, `X-Forwarded-For`, and `X-Forwarded-Proto` are honored **only** when the immediate peer socket IP is loopback (`127.0.0.1` / `::1`) or listed in `AIM_TRUSTED_PROXIES`.
   - Both HTTP middleware and WebSocket endpoints (`/ws`, `/ws/browser`) enforce HTTPS (or `AIM_TAILSCALE_MODE=true` CGNAT / `ALLOW_HTTP=true`), `ALLOWED_IPS`, and `Origin` allowlists.
2. **4-Layer Mode A Auth & RBAC:**
   - Stealth Passphrase (`passphrase.hash`) + Password (`password.hash`) + TOTP (`totp.secret`, `90s` multi-slot replay window) — or server-bound FIDO2 WebAuthn Passkeys (`webauthn.json`).
   - Multi-user accounts in `users.json` with `role: "user"` enforce `prefix` scoping across both REST (`/api/sessions`) and WebSocket (`/ws`) session attachment.
3. **WebSocket E2EE (`e2ee.py` / `frontend/src/e2ee.js`):**
   - Plane A uses versioned `AIM2` framing (`PBKDF2-HMAC-SHA256`, `100,000` iterations, random 16-byte salt + 12-byte IV + `AES-256-GCM`) with `v1` fallback; runtime toggles update `backend/config.py` immediately without restart.

---

## 4. Infrastructure Supervision & Service Recycling

AIM-Connect supports two process topologies:

### A. Supervised `systemd --user` Control Plane (Recommended on Linux / WSL2)
Installed via `./scripts/install-headless-boot.sh --install --configure-tmux`:
- `aim-connect.service` runs `./startup.sh --foreground` (`:8000`) outside `tmux` (`Restart=always`, `KillMode=process`, `OOMPolicy=continue`), and new `tmux` server bootstraps run inside `systemd-run --user --scope` (`#362`) so recycling `:8000` never terminates the `tmux` server or running agent sessions.
- Stale browser reconnects to a non-existent admin session on `/ws` emit a structured `session_missing` control frame and close with `4004` rather than implicitly spawning a new `tmux` session inside `backend/` (`#362`).
- Workspace restores execute `tmux-resurrect/scripts/restore.sh` outside synchronous `tmux run-shell` under a process-group `timeout -k 5` (`AIM_RESURRECT_RESTORE_TIMEOUT_S`, default `45s`) with an unconditional `EXIT` trap so stalled `send-keys` or `tmux_spinner.sh` status bars always reap and reset cleanly (`#364`).
- Optional `aim-mcp.service` (`:8001`) and `aim-cloudflared.service` run alongside it.

### B. Fallback Tmux Topology (`aim-connect-workspace`)
On hosts without `systemd --user` (containers, macOS, minimal environments), `./startup.sh` manages windows inside `aim-connect-workspace`:
1. **`aim-connect-workspace:servers` (`:8000`):** FastAPI / Uvicorn backend.
2. **`aim-connect-workspace:mcp` (`:8001`, optional):** Sister MCP SSE server (`AIM_MCP_DIR`).
3. **`aim-connect-workspace:cloudflared` (optional):** Cloudflare edge tunnel (`CLOUDFLARED_CONFIG`).

### Safe Start & Single-Service Recycle Commands

Always filter `lsof` with `-sTCP:LISTEN` so Chrome or client sockets connected to `:8000` are never killed:

```bash
# Idempotent health-check startup (starts only stopped services)
./startup.sh

# Preferred helper: cleanly recycles ONLY :8000 (via systemd --user or aim-connect-workspace:servers)
./backend/restart_server.sh

# Manual TCP LISTEN PID lookup check
lsof -tiTCP:8000 -sTCP:LISTEN
```

---

## 5. High-Risk Subsystems & Engineering Invariants

*   **WebSocket Binary PTY Stream (`ws_handler.py`):** Transports raw PTY bytes in `ArrayBuffer` frames; JSONL transcript tailing (`read_jsonl_lines_from_offset`) reads in binary mode so multi-byte UTF-8 emojis (`🔊`) never desynchronize `f.seek()` byte offsets.
*   **Concurrent Tmux Paste Buffers:** Always use named buffers (`tmux load-buffer -b <unique_name>` + `tmux paste-buffer -d -b <unique_name>`) via `asyncio.create_subprocess_exec`—never global unnamed `tmux set-buffer`.
*   **Mobile Virtual Keyboard (`Keyboard.jsx`):** Injects bytes directly over the WebSocket (or into Monaco only when `editorRef.current.hasTextFocus()` is true) while `xterm.js` uses passive `textarea.readOnly` touch handling.
*   **Persisted `0600` State (`AUTH_STATE_DIR`):** `totp.secret`, `password.hash`, `passphrase.hash`, `tokens.json`, `users.json`, `webauthn.json`, `macros.json`, `pane_sessions.json`, `recent_sessions.json`, `tmux_settings.json`, and `forensics_fts.db` all reside inside `AUTH_STATE_DIR` (`AIM_AUTH_DIR`) and write atomically via `atomic_write_json_0600()`.

---

## 6. Key Environment Variables (`.env`)

See [`.env.example`](../.env.example) for the complete annotated template:

| Variable | Default | Purpose |
|----------|---------|---------|
| `AIM_CONNECT_ROOT` | Auto-detected | Repository root directory |
| `AIM_AUTH_DIR` | `backend/` (`/app/auth_data` in Docker) | Directory for `0600` credentials, tokens, passkeys, macros, & FTS5 cache |
| `AIM_ENABLE_HOSTED_MODULES` | `false` | `false` = Mode A Personal Cockpit; `true` = Mode B Sandbox & DB Gateway |
| `AIM_TAILSCALE_MODE` | `false` | Permit Tailscale CGNAT/ULA WireGuard peers without allowing LAN HTTP |
| `ALLOW_HTTP` | `false` | Permit plain HTTP on non-Tailscale private bridges (`false` in Docker by default) |
| `AIM_TRUSTED_PROXIES` | `127.0.0.1,::1` | Proxies trusted to supply `X-Forwarded-Proto` & `CF-Connecting-IP` |
| `AIM_PEER_SERVERS` | — | Paired servers (`Label\|https://host\|#HexColor`) for Multi-Server Switcher |
| `ENABLE_E2EE` / `E2EE_SECRET` | `false` / `""` | Optional `PBKDF2` + `AES-256-GCM` WebSocket frame encryption |
| `AIM_GATEWAY_SIGNING_SECRET` | — | Mode B 64-char hex HMAC secret (placeholder values rejected) |
| `AIM_ADMIN_CLI_EMAILS` | `""` (deny all) | Mode B email allowlist permitted to spawn `admin-cli` |
| `AIM_SMTP_HOST` / `PORT` / `USER` / `PASS` | — | Mode B host-only loopback SMTP relay credentials |
| `AIM_RESURRECT_RESTORE_TIMEOUT_S` | `45` | Max seconds before process-group `timeout -k 5` reaps a stalled `tmux-resurrect` restore |

---

## 7. Related Documentation

- [Documentation Index](./README.md)
- [Mode B Sandbox Model (`bwrap`)](./SANDBOX_MODEL.md)
- [Headless Boot & Recovery](./HEADLESS_BOOT_AND_RECOVERY.md)
- [Multi-Server Architecture](./MULTI_SERVER_ARCHITECTURE.md)
- [Self-Hosted Reverse Proxy (Caddy)](./SELF_HOSTED_PROXY_ARCHITECTURE.md)
- [Startup Guide (Cloudflare)](./STARTUP_GUIDE_CLOUDFLARE.md) · [Startup Guide (Ngrok)](./STARTUP_GUIDE_NGROK.md)
- [SOP: Wiring New Mode B Clients](./WIRING_NEW_CLIENTS_SOP.md)
