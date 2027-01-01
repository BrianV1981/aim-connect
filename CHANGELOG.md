# Changelog

All notable changes to AIM-Connect are documented in this file.

## [v2.1.0] - 2027-01-01
- Feature (File Browser & Editor): VS Code-grade File Browser overhaul with custom IDE right-click context menu, live `Copy Selection` in Edit Code mode, sticky escapable `READ-ONLY SELECT MODE`, decluttered segmented `PREVIEW | EDIT CODE | DIFF` bar, slim status bar (`Ln/Col`, selection, wrap, language, `UTF-8`), dirty-tab close guard, prominent `SAVE (Ctrl+S)` button, new-file auto-open, left-aligned `COPY ALL` action row, native Windows 11 (WSL2 `explorer.exe /select`) & Linux file manager reveal, inline Image Markup Editor, automatic `/api/file/stat` disk sync, browser-style pinned file tabs, 2 MiB chunked Markdown preview, drag-to-chat `@file` chips, and `/api/file/view` local browser preview (#397, #402, #405, #417, #419, #433, #434, #435, #436, #437)
- Feature (Settings, Themes & User Guide): Rebuilt Settings modal with uniform locked shell, fixed left rail, live search + jump-and-highlight, 10-chapter searchable in-app & Markdown User Guide (`docs/USER_GUIDE.md`), and Cyber Amethyst (`cyber`) + Tactical Amber (`amber`) themes with dual-tone swatch cards (#420, #421, #422, #426)
- Feature (Co-Pilot Browser V2): Added Chrome-style tab right-click menu, left-locked close-protected tab pinning, per-tab speaker mute/unmute (`POST /api/browser/tabs/{id}/mute`), right-click page context menu + reliable `Ctrl+V` paste, configurable download folder & `chrome://settings` shortcut, CDP download validation/progress badges, expanded Browser Settings + idle `:9222` reaper, `about:blank` overlay, and Mode A `file://` navigation (#382, #384, #395, #398, #399, #419, #423, #424)
- Feature (Chat View & Cross-Harness UX): Live Antigravity CLI tool call / step progress / `update_steps` HUD & `AskQuestionModel`/`ToolConfirmationModel` Prompt Cards, OpenCode question wizard cards, interactive `/rewind` cursor picker & confirm gate, cross-harness `Escape` & red stop-sign interrupt (`POST /api/sessions/{name}/interrupt`), chronological multi-reply assistant segments, exact live pane CID resolution, per-session `CHAT VIEW`/`RAW TERM` memory, high-contrast `NEW` unread glow, semantic green WebSocket `CONNECTED` LED, compact model/effort badge, and `@`-attachment submit confirmation (#308, #377, #383, #386, #388, #390, #391, #392, #393, #394, #396, #400, #401, #406, #408, #409, #410, #411, #412, #415, #416, #418)
- Performance & Reliability: Eliminated `:8000` `loop._default_executor` lockups via O(subtree) `/proc/<pid>/task/<tid>/children` scanning, isolated PTY & telemetry executors, singleflight fleet snapshot coalescing (`fresh_ts` tracking), and frontend poll/wheel deduplication; added rotating `0600` crash diagnostics (`aim-connect.log`/`errors.log`), `faulthandler`/`SIGUSR1`, React `ErrorBoundary`, `OOMPolicy=continue` isolation for `tmux`/Chrome, and cold-boot `tmux-resurrect` TSV repair + guarded 15m autosave (#414, #425, #429, #430)
- Security, Licensing & Demo Parity: Migrated project license to Apache License 2.0 + `NOTICE`, added Cloudflare Inbound Email Worker with HMAC/DMARC/DKIM/SPF sender lock and replay/idempotency ledgers, hardened Mode A/B authz/WebAuthn/SQLite timeouts/exports/`bwrap` isolation, extracted `joshua_sql.py` & `joshua_exports.py`, and installed the automated CI Demo Parity Gate (`demoParity.test.js`) with refreshed GitHub Pages demo (`docs/demo/`) (#368, #369, #370, #371, #372, #373, #374, #375, #376, #378, #379, #380, #381, #385, #387, #389, #403, #404, #427, #428, #431, #432, #438)

## [v2.0.2] - 2026-12-10
- Feature: Running `tmux` session rename via admin `PATCH /api/sessions/{session_name}` (migrating `recent_sessions`, `pane_sessions`, and Co-Pilot Browser `leases.json`) paired with the Fleet Sidebar `⋮` (**Rename** / **Delete**) action menu and zero-drop WebSocket session transition (Closes #363, #367)
- Feature: Mode B `/api/joshua/*` gateway JWT metering now honors signed `ql` monthly query-limit claims (#611) and widens the `AGENTS.md` system-prompt slice to `16,000` characters for full MCP tool catalogs (Closes #366)
- Performance: `CHAT VIEW` (`GET /api/sessions/{name}/live-turns`) stat/mtime-keyed LRU transcript & history index caching, SQL `COUNT(*) GROUP BY session_id` OpenCode turn counts (`1,470 ms -> <65 ms`), and `LiveTranscriptStage` `AbortController` + in-flight overlap polling guard (Closes #365)
- Fix: Preserved consecutive `Antigravity` (`AGY`) `PLANNER_RESPONSE` replies across async background-task wakeups in `CHAT VIEW` and History Vault via `_merge_consecutive_assistant_text()` (Closes #360)
- Fix: Enforced `KillMode=process` on `aim-connect.service` & `aim-connect-boot.service`, isolated initial `tmux` server bootstrap inside `systemd-run --user --scope`, and emitted `/ws` `session_missing` (`4004`) instead of spawning ghost `backend/` sessions on stale browser reconnects (Closes #362)
- Fix: Executed `tmux-resurrect` `restore.sh` outside synchronous `tmux run-shell` under a bounded `AIM_RESURRECT_RESTORE_TIMEOUT_S` (`45s` default) process-group `timeout -k 5` with an unconditional `EXIT` trap so hung restores or `tmux_spinner.sh` status bars always reap and reset cleanly (Closes #364)

## [v2.0.1] - 2026-12-01
- Security: Hardened trusted-proxy client IP resolution (`CF-Connecting-IP` / `X-Forwarded-Proto`), `/ws` & `/ws/browser` `Origin` + TLS + `ALLOWED_IPS` gates, server-bound WebAuthn Passkeys (`60s` nonce TTL + atomic challenge consumption), multi-slot TOTP replay protection, and multi-user session prefix RBAC across REST & WebSockets (Closes #349, #350, #354, #358)
- Security: Upgraded optional WebSocket E2EE to salted `PBKDF2-HMAC-SHA256` (`AIM2` header with `v1` backwards compatibility), hardened Mode B `bwrap` sandboxes (argv-only `tmux` spawn, `--tmpfs /tmp`, read-only CLI binds, unlinked `0600` seat secret injection, `AIM_ADMIN_CLI_EMAILS` allowlist), and routed `GET /api/v1/leads` through metered `SQLITE_SELECT` CTE-safe authorizer (Closes #347, #352, #353, #355)
- Feature: First-class `Claude Code` parity via unified `backend/harness_registry.py`, `node`/`claude` process detection, `~/.claude/projects/*.jsonl` live `CHAT VIEW` + History Vault + `FTS5` search reader, and `CLAUDE` vessel badges (Closes #348)
- Feature: Unified interactive GitHub Pages showcase (`docs/demo/`) built directly from the React `frontend/` via `vite build --mode demo` + `mockBackend.js`, eliminating `12,000+` lines of drifted Vanilla JS, alongside the Dual-Use Mode A / Mode B documentation overhaul (Closes #345, #356)
- Fix: Clean-clone Mode A boot (`httpx` in `backend/requirements.txt`, lazy Mode B router import, placeholder secret rejection), locally bundled `monaco-editor` (zero `cdn.jsdelivr.net` CSP dependency), same-origin `window.fetch` token guard, 3-choice Macro import (`Cancel` no-op), `AbortController` session-switch guards, `/app/auth_data` Docker state persistence, mobile WCAG 1.4.4 zoom + modal dialog accessibility, and `v2.0.1` version/tag & test hygiene alignment (Closes #346, #351, #357, #358, #359)

## [v2.0.0] - 2026-11-29
- Feature: Emerald Matrix V4 Cockpit UI (`4` semantic themes, multi-server switcher with monogrammed PWA icons, 5-tab plain-English Settings with `?` help bubbles, and Gold-Standard `CHAT VIEW` stick-to-bottom autoscroll + `RAW TERM` `tmux copy-mode` exit) (Closes #256–#335)
- Feature: Supervised `systemd --user` Safe-Boot (`auto_restore_on_boot: false`), `SelectiveRestoreModal`, and exact per-pane conversation resume across Antigravity, Claude Code, Codex, OpenCode, and Grok (Closes #313, #322)
- Feature: Embedded `--headless=new` Co-Pilot Browser V2 (`CDP :9222`) with focus-safe background subagent tab leasing, `<5ms` zero-VLM self-healing site maps, `🎯` Pick Element + console/network error badge, favorites folders, file uploads, and clean Google 2FA handoff (Closes #240, #249–#255, #274–#281, #326–#333)
- Feature: Split-Pane Monaco Web IDE (`HTTP 409` `mtime` guard, side-by-side Git Diffs, 1-tab Docs reader), SQLite WAL `FTS5` Forensics, canonical A-Mail (`amail`) swarm routing, and offline `piper-tts` / Edge Neural TTS (Closes #209–#229, #319)
- Feature: Plain-English `README.md` + 3-command `./scripts/quickstart.sh`, opt-in `AIM_ENABLE_HOSTED_MODULES` gating (default `false`), zero-domain `AIM_TAILSCALE_MODE` + `./scripts/tailscale-serve.sh`, developer-ready Docker image (`git`, `node`/`npm`, `ripgrep`, `jq`), and `SECURITY.md` disclosure policy (Closes #336–#339)

## [v1.8.0] - 2026-08-12
- Security: Completed Audit #4 Multi-Tenant Security Freeze (B+)
- Security: Absolute paths bound for secret files to prevent CWD vulnerabilities (Closes #169)
- Security: Migrated shell=False and patched unsafe CSV integrations (#165 partial; Operator-gated BYOK bwrap env isolation completed in #347)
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

## [1.1.0] - 2026-07-15

### Added
- **Three-Factor Auth:** Added stealth passphrase field ("Name") as third authentication factor. Login flow is now Passphrase + Password + TOTP — three-factor without biometrics.
- **TOTP Replay Protection:** Same TOTP code cannot be reused within its validity window.
- **Session Name Validation:** tmux session names are validated against `^[a-zA-Z0-9_-]{1,64}$` to prevent unexpected behavior.
- **Auth Attempts TTL Cleanup:** Rate-limiting entries are now evicted after the lockout window expires, preventing unbounded memory growth.
- **Token File Permissions:** `tokens.json` is now created with `0o600` permissions, matching `totp.secret` and `password.hash`.
- **Macro Library Manager:** Unified persistent state manager for keyboard macros and actions inside Settings (`⚙️`).
- **Sticky Ctrl & Auto-Capitalization:** Added sticky `Ctrl` ASCII modifier and post-punctuation auto-shift on the Standard on-screen keyboard.

### Security
- **CRITICAL:** Removed debug prints that leaked TOTP tokens and password lengths to stdout on auth failure.
- Added `tokens.json`, `passphrase.hash`, and `macros.json` to `.gitignore` and CI secret guard.
- Auth error messages are now generic ("Invalid credentials") to prevent information leakage.
- All auth failures logged via structured `logger.warning()` with IP only — no sensitive data.

### Changed
- Version aligned across VERSION file, frontend, and CHANGELOG (was 1.0.1/1.0.2/1.0.0).
- Upgraded auth from two-factor to three-factor with backward-compatible passphrase field.

### Fixed
- **Scrollback Auth Bypass:** Fixed `window.fetch` → `fetch` in scrollback endpoint call, which was bypassing the API token injection and silently breaking the feature in production.
- **Keyboard Infinite Recursion:** Fixed `triggerFeedback()` calling itself recursively instead of `playClickSound()`, which crashed the browser tab on desktop.
- **TOTP Provisioning Name:** Changed from "aim-agy" to "aim-connect" for correct branding in authenticator apps.
- **Duplicate Import:** Removed duplicate `import json` statement.
- **Mobile PWA Rendering:** Fixed Android OS navigation bar clipping via dynamic `window.innerHeight` `--vh` CSS binding.
- **Mobile Touch-Scroll Lock:** Replaced `disableStdin` toggle with passive `textarea.readOnly` handling so finger swipes pass cleanly to `xterm.js`.

## [1.0.0] - 2026-07-06

### Added
- **Web Terminal (`xterm.js`):** Full browser-based terminal emulator backed by `pty.fork()` and persistent `tmux` sessions.
- **Session Manager & Web IDE:** Create, attach, and kill `tmux` workspaces and browse/edit files from the browser.
- **Mobile Developer Keyboard & Commander Toolbar:** Custom HTML developer keybar and macro pill bar.
- **Dual-Layer Initial Auth & Docker Setup:** Admin password + TOTP authentication, `secure_path()` path-traversal wrapper, `.env` configuration, `Dockerfile`, and `startup.sh`.
