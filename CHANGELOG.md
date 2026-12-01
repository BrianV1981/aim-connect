# Changelog

## [v2.0.1] - 2026-12-01
- Security: Hardened trusted-proxy client IP resolution (`CF-Connecting-IP` / `X-Forwarded-Proto`), `/ws` & `/ws/browser` `Origin` + TLS + `ALLOWED_IPS` gates, server-bound WebAuthn Passkeys (`60s` nonce TTL + atomic challenge consumption), multi-slot TOTP replay protection, and multi-user session prefix RBAC across REST & WebSockets (Closes #349, #350, #354, #358)
- Security: Upgraded optional WebSocket E2EE to salted `PBKDF2-HMAC-SHA256` (`AIM2` header with `v1` backwards compatibility), hardened Mode B `bwrap` sandboxes (argv-only `tmux` spawn, `--tmpfs /tmp`, read-only CLI binds, unlinked `0600` seat secret injection, `AIM_ADMIN_CLI_EMAILS` allowlist), and routed `GET /api/v1/leads` through metered `SQLITE_SELECT` CTE-safe authorizer (Closes #347, #352, #353, #355)
- Feature: First-class `Claude Code` parity via unified `backend/harness_registry.py`, `node`/`claude` process detection, `~/.claude/projects/*.jsonl` live `CHAT VIEW` + History Vault + `FTS5` search reader, and `CLAUDE` vessel badges (Closes #348)
- Fix: Clean-clone Mode A boot (`httpx` in `backend/requirements.txt`, lazy Mode B router import, placeholder secret rejection), locally bundled `monaco-editor` (zero `cdn.jsdelivr.net` CSP dependency), same-origin `window.fetch` token guard, 3-choice Macro import (`Cancel` no-op), `AbortController` session-switch guards, `/app/auth_data` Docker state persistence, and mobile WCAG 1.4.4 zoom + modal dialog accessibility (Closes #346, #351, #357, #358)

## [v2.0.0] - 2026-11-29
- Feature: Emerald Matrix V4 Cockpit UI (`4` semantic themes, multi-server switcher with monogrammed PWA icons, 5-tab plain-English Settings with `?` help bubbles, and Gold-Standard `CHAT VIEW` stick-to-bottom autoscroll + `RAW TERM` `tmux copy-mode` exit) (Closes #256–#335)
- Feature: Supervised `systemd --user` Safe-Boot (`auto_restore_on_boot: false`), `SelectiveRestoreModal`, and exact per-pane conversation resume across Antigravity, Claude Code, Codex, OpenCode, and Grok (Closes #313, #322)
- Feature: Embedded `--headless=new` Co-Pilot Browser V2 (`CDP :9222`) with focus-safe background subagent tab leasing, `<5ms` zero-VLM self-healing site maps, `🎯` Pick Element + console/network error badge, favorites folders, file uploads, and clean Google 2FA handoff (Closes #240, #249–#255, #274–#281, #326–#333)
- Feature: Split-Pane Monaco Web IDE (`HTTP 409` `mtime` guard, side-by-side Git Diffs, 1-tab Docs reader), SQLite WAL `FTS5` Forensics, canonical A-Mail (`amail`) swarm routing, and offline `piper-tts` / Edge Neural TTS (Closes #209–#229, #319)
- Feature: Plain-English `README.md` + 3-command `./scripts/quickstart.sh`, opt-in `AIM_ENABLE_HOSTED_MODULES` gating (default `false`), zero-domain `AIM_TAILSCALE_MODE` + `./scripts/tailscale-serve.sh`, developer-ready Docker image (`git`, `node`/`npm`, `ripgrep`, `jq`), and `SECURITY.md` disclosure policy (Closes #336–#339)

## [v1.8.0] - 2026-08-12
- Security: Completed Audit #4 Multi-Tenant Security Freeze (B+)
- Security: Absolute paths bound for secret files to prevent CWD vulnerabilities (Closes #169)
- Security: Migrated shell=False and patched unsafe CSV integrations (#165 partial; BYOK bwrap env isolation remains Operator-gated)
- Security: Hardened CORS configuration natively via CORS_ORIGINS (Closes #164)
- Security: File API now returns proper HTTP 4xx status codes for authorization failures (Closes #170)
- Security: Hardened frontend Content-Security-Policy (CSP) and documented residual SPA risk (Closes #173)
- Fix: Updated docs and bumped version to v1.8.0 (Closes #171)

## [v1.7.14] - 2026-08-11
- Fix: Overhaul ws_handler.py for event-driven async file watching (Closes #206)


## [v1.7.13] - 2026-07-26
- Fix: ensure admin-cli isn't classified as a sub-session


## [v1.7.12] - 2026-07-26
- Fix: recursive session spamming bug on sub_session_id


## [v1.7.11] - 2026-07-26
- Fix: dynamically render history archive for base agents by discovering newest harness


## [v1.7.10] - 2026-07-26
- Fix: dynamic transcript resolution to handle new agent UUID conversations


## [v1.7.9] - 2026-07-26
- Fix: conditionally disable dummy OAuth token for admin-cli (Closes #147)


## [v1.7.8] - 2026-07-26
- Fix: restore --bind /tmp /tmp to fix subagent attachments (Closes #146)


## [v1.7.7] - 2026-07-26
- Fix: do not inject API key for admin-cli harness (Closes #145)


## [v1.7.6] - 2026-07-26
- Fix: parse base agent harnesses correctly in history endpoint to find opencode.db (Closes #143)


## [v1.7.5] - 2026-07-26
- Fix: check correct opencode.db location for base agents in history endpoint (Closes #142)


## [v1.7.4] - 2026-07-26
- Fix: Query opencode SQLite DB natively for history instead of websocket jsonl hack (Closes #141)


## [v1.7.3] - 2026-07-26
- Fix: Manually write transcript.jsonl for opencode to restore chat history (Closes #140)


## [v1.7.2] - 2026-07-20
- Fix: Refactored workspace isolation to use persistent root directories (Closes #119)


## [v1.7.1] - 2026-07-20
- fix: revert LeadDeed integration per user request (Closes #114)


## [v1.7.0] - 2026-07-20
- feat: add LeadDeed magic-link JWT validation and dynamic session spawning (Closes #112)


## [v1.6.3] - 2026-07-20
- fix: add placeholder to session select dropdown to prevent visual desync (Closes #110)


## [v1.6.2] - 2026-07-20
- fix: correct dictation spacing for quotation marks and update README (Closes #108)


## [v1.6.1] - 2026-07-20
- fix: add WS keep-alive and default text macros (Closes #106)


## [v1.6.0] - 2026-07-20
- feat: add Voice Triggers to Macro Library (Closes #104)


## [v1.5.0] - 2026-07-20
- feat: add verbal punctuation for dashes and parentheses, strip slash padding (Closes #102)


## [v1.4.2] - 2026-07-20
- fix: reset capitalization state memory when toggling microphone on (Closes #100)


## [v1.4.1] - 2026-07-20
- fix: strip native transcript spacing to prevent double spaces during continuous dictation (Closes #98)


## [v1.4.0] - 2026-07-20
- feat: add aim-ecosystem and support footer to welcome screen (Closes #96)


## [v1.3.1] - 2026-07-20
- fix: resolve xterm rendering glitch by replacing display:none with absolute overlay (Closes #94)


## [v1.3.0] - 2026-07-20
- feat: add stylized welcome screen and disable auto-session attach on login (Closes #93)


## [v1.2.2] - 2026-07-20
- fix: improve voice dictation regex pipeline for quotes, slashes, spacing, and autocaps (Closes #91)


## [v1.2.1] - 2026-07-20
- fix: surface hard speech recognition errors and halt continuous loops (Closes #89)


## [v1.2.0] - 2026-07-17
- Feature: Monaco Editor Integration (Closes #82)


All notable changes to this project will be documented in this file.

## [1.1.0] - 2026-07-15

### Added
- **Three-Factor Auth:** Added stealth passphrase field ("Name") as third authentication factor. Login flow is now Passphrase + Password + TOTP — three-factor without biometrics.
- **TOTP Replay Protection:** Same TOTP code cannot be reused within its validity window.
- **Session Name Validation:** tmux session names are validated against `^[a-zA-Z0-9_-]{1,64}$` to prevent unexpected behavior.
- **Auth Attempts TTL Cleanup:** Rate-limiting entries are now evicted after the lockout window expires, preventing unbounded memory growth.
- **Token File Permissions:** `tokens.json` is now created with `0o600` permissions, matching `totp.secret` and `password.hash`.

### Security
- **CRITICAL:** Removed debug prints that leaked TOTP tokens and password lengths to stdout on auth failure.
- Added `tokens.json`, `passphrase.hash`, and `macros.json` to `.gitignore` and CI secret guard.
- Auth error messages are now generic ("Invalid credentials") to prevent information leakage.
- All auth failures logged via structured `logger.warning()` with IP only — no sensitive data.

### Fixed
- **Scrollback Auth Bypass:** Fixed `window.fetch` → `fetch` in scrollback endpoint call, which was bypassing the API token injection and silently breaking the feature in production.
- **Keyboard Infinite Recursion:** Fixed `triggerFeedback()` calling itself recursively instead of `playClickSound()`, which crashed the browser tab on desktop.
- **TOTP Provisioning Name:** Changed from "aim-agy" to "aim-connect" for correct branding in authenticator apps.
- **Duplicate Import:** Removed duplicate `import json` statement.

### Changed
- Version aligned across VERSION file, frontend, and CHANGELOG (was 1.0.1/1.0.2/1.0.0).
- Upgraded auth from two-factor to three-factor with backward-compatible passphrase field.
- **Macro Library Manager:** A unified persistent state manager for all keyboard macros and hardcoded actions, accessible via a new ⚙️ settings modal.
- **Sticky Ctrl Modifier:** A dedicated `Ctrl` key on the Sovereign Keyboard that natively translates alpha inputs to raw ASCII control sequences (e.g., `Ctrl+W` -> `\x17`).
- **Auto-Capitalization:** The keyboard now natively detects punctuation (`.`, `!`, `?`) followed by a space and automatically engages the Shift modifier.

### Fixed
- **Scrollback Auth Bypass:** Fixed `window.fetch` → `fetch` in scrollback endpoint call, which was bypassing the API token injection and silently breaking the feature in production.
- **Keyboard Infinite Recursion:** Fixed `triggerFeedback()` calling itself recursively instead of `playClickSound()`, which crashed the browser tab on desktop.
- **TOTP Provisioning Name:** Changed from "aim-agy" to "aim-connect" for correct branding in authenticator apps.
- **Duplicate Import:** Removed duplicate `import json` statement.
- **Mobile PWA Rendering:** Fixed a critical bug on Android devices where the OS navigation bar clipped the bottom of the Progressive Web App. Implemented dynamic `window.innerHeight` binding to a CSS `--vh` variable.
- **Mobile Touch-Scroll Lock:** Fixed an issue where opening the Sovereign Keyboard completely disabled terminal touch-scrolling. Replaced the aggressive `disableStdin` hack with a passive `textarea.readOnly` state, perfectly blocking the native virtual keyboard while allowing raw finger-swipe pass-through to `xterm.js`.

## [Unreleased]

## [1.0.0] - 2026-07-06

### Added
- **Sovereign Web Terminal:** Full browser-based terminal emulator using `xterm.js`.
- **Tmux Integration (`pty.fork()`):** Persistent background sessions that survive browser disconnects.
- **Session Manager GUI:** Create, attach, and kill isolated tmux workspaces directly from the web header dropdown.
- **Web IDE (File Explorer):** A built-in visual file browser with full CRUD (Create, Rename, Delete, Save) capabilities.
- **Sovereign Mobile Keyboard:** A custom on-screen HTML developer keyboard that bypasses native mobile OS predictive text bugs.
- **Commander Toolbar:** A customizable macro execution bar that saves user-defined bash snippets to local storage.
- **Mobile Touch-Scroll Adapter:** Synthesizes mobile swipes into native tmux mouse-wheel events for smooth paging in `vim`/`less`.
- **Zero-Trust Security:** Dual-layer auth (Admin Password + Google Authenticator TOTP) guarding the WebSocket and API endpoints.
- **Deployment Architecture:** Fully Dockerized setup, `.env` file configuration, and a portable `startup.sh` script that natively serves the built frontend from FastAPI.

### Security
- Implemented `secure_path()` wrapper to prevent Path Traversal attacks on all file I/O endpoints.
- Isolated all secrets and explicitly untracked `totp.secret` and `password.hash` from git.
- Configurable CORS origins via `CORS_ORIGINS` environment variable.

### Changed
- Refactored frontend theme to use a high-contrast Navy Blue and Burnt Orange palette.
- Replaced raw print statements in the backend with structured Python `logging`.
- Added strict Python type hints and targeted docstrings for maintainability.
