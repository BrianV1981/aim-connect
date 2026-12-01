# AIM-Connect: Product Roadmap

This document tracks what has already graduated into production (`v2.0+`) alongside upcoming architectural enhancements for both **Mode A (Personal AI Fleet Cockpit)** and **Mode B (Multi-Tenant Sandbox & Database Gateway)**.

---

## ✅ Shipped in v2.0 / v2.0.1 (Live Today)

The following capabilities from the original `v1.x` roadmap are now built and shipped in `master`:

1. **Multi-Server Origin Switcher & Mutual PWA Scope (`#306`, `#344`):** 1-tap switching across paired AIM-Connect servers (`AIM_PEER_SERVERS` / `node_identity.json`) with per-server color-coded monogrammed PWA icons and `scope_extensions`.
2. **FIDO2 WebAuthn Passkeys (`#205`, `#349`):** FaceID, TouchID, Windows Hello, and hardware security key login with server-origin validation and single-use `60s` nonces.
3. **Strict Content-Security-Policy & Offline-Ready Monaco (`#173`, `#357`):** `script-src 'self'` with locally bundled Monaco workers (zero external CDN script requests) and salted `PBKDF2-HMAC-SHA256` + `AES-256-GCM` WebSocket E2EE (`#352`).
4. **Native HTML Scrollback, `FTS5` Forensics & History Vault (`#214`, `#334`, `#335`, `#348`):** Default formatted `CHAT VIEW` + smart stick-to-bottom across `Claude Code`, `Codex`, `OpenCode`, `Grok`, and `Antigravity`, plus `2,000`-line ANSI `ScrollbackOverlay`, SQLite `FTS5` search, and `.md` Flight Record export.
5. **Side-by-Side Visual Git Diffs & `HTTP 409` Conflict Guard (`#212`):** Split-pane Monaco diff viewer comparing working-tree edits against `HEAD`.
6. **Custom Macro Library & Developer Keybar (`#104`, `#294`, `#351`):** Local + server-synced macro pills with voice triggers, safe 3-choice JSON import/export, and `STANDARD ABC` / `HACKER KEYS` touch decks.
7. **Supervised `systemd --user` Control Plane & Selective Safe-Boot Restore (`#313`, `#322`):** Out-of-`tmux` `Restart=always` supervision (`./scripts/install-headless-boot.sh`), WSL2 `ONSTART` keepalive, and per-pane exact CLI conversation resume.
8. **Installable Mobile PWA, Dictation & Offline Neural TTS (`#222`, `#339`):** Standalone PWA manifest, continuous voice dictation, and `🔊` offline `piper-tts` ONNX / Edge Neural readback.

---

## 🎯 Planned Future Enhancements

### 1. Interactive Git Staging & Commit Panel
*   **Goal:** Extend the existing read-only Git Diff viewer in `FileExplorer` with selective file/hunk staging (`git add -p`), branch switching, and commit authoring for touch-first mobile code reviews.

### 2. Web Push & Webhook Alerting on `✋ Waiting` Gates
*   **Goal:** Complement in-tab audio chimes with optional Web Push (VAPID) or outbound webhook notifications (Telegram / Slack / Discord / ntfy) when a background `tmux` agent hits an approval prompt or error while your phone screen is locked.

### 3. Host Resource Telemetry Strip (CPU / RAM / GPU / VRAM)
*   **Goal:** Optional lightweight host metrics drawer showing per-session RSS memory, system load, disk headroom, and local GPU VRAM utilization alongside `FleetSidebar` context-window bars.

### 4. Terminal QR Handoff Helper (`./scripts/qr-login-url.sh`)
*   **Goal:** Render an ASCII QR code of the active `tailscale serve` or `cloudflared` HTTPS URL in the host terminal so pairing a phone browser takes one camera scan.

### 5. Mode B Hardening Phase 2 (`--unshare-net` Egress Proxy, `seccomp`, & `cgroups v2`)
*   **Goal:** Layer per-seat Linux network namespace isolation (restricting sandbox egress strictly to configured LLM/API hosts and loopback `/api/sandbox/email-relay`), BPF syscall filtering, and `cgroups v2` CPU/RAM/PID quotas onto Mode B `bwrap` seats (`docs/SANDBOX_MODEL.md`).
