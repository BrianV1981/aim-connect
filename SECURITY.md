# Security Policy & Threat Model

## Supported Versions

| Version | Supported |
| :--- | :--- |
| `2.0.x` (`master`) | ✅ Supported |
| `< 2.0.0` | ❌ Upgrade to `v2.0.2+` |

## Reporting a Vulnerability

**Please do NOT open public GitHub issues for security vulnerabilities.**

Report vulnerabilities privately via **GitHub Private Vulnerability Reporting**:
- **Advisory Portal:** <https://github.com/BrianV1981/aim-connect/security/advisories/new>

Include steps to reproduce, affected endpoints or files, and impact assessment. You can expect an initial acknowledgment within **72 hours** and coordinated disclosure once a fix is released.

---

## Security Architecture & Invariants

1. **Three-Factor Auth (3FA) + FIDO2 WebAuthn:** Interactive Mode A cockpit access requires Stealth Passphrase + Password + TOTP (with multi-slot `(username, otp)` replay protection, sliding 4-hour active-user token TTL, bounded token eviction, and trusted-proxy per-IP lockout rate limiting) or server-origin-verified FIDO2 Passkeys (`FaceID` / `TouchID` / `Windows Hello` / `YubiKey`) using single-use `60s`-TTL challenges. Optional `users.json` accounts enforce session-prefix RBAC across both HTTP and `/ws`.
2. **Host-TTY-Only Credential Bootstrap:** `totp.secret`, `password.hash`, and `passphrase.hash` (`0600` inside `AIM_AUTH_DIR`) are printed **once** on the local host TTY (or container logs when `AIM_PRINT_BOOTSTRAP_CREDS=1`) during first boot and are never readable or resettable through web endpoints.
3. **Trusted-Proxy Transport & End-to-End Encryption:** Non-localhost plain-HTTP and `ws://` traffic is rejected (`HTTP 403` / `WS 4403`) unless arriving through a trusted proxy (`127.0.0.1` / `::1` / `AIM_TRUSTED_PROXIES`) supplying `X-Forwarded-Proto: https` or opt-in WireGuard-encrypted Tailscale CGNAT (`AIM_TAILSCALE_MODE=true`). WebSocket upgrades validate `Origin` against the server allowlist and `node_identity.json` peers. Optional client-side `PBKDF2-HMAC-SHA256` (`100,000` iterations) + `AES-256-GCM` (`AIM2` framing) encrypts terminal frames in the browser before they traverse any TLS tunnel.
4. **Dual-Use Isolation (`AIM_ENABLE_HOSTED_MODULES=false` by default):** Mode B multi-tenant `bwrap` seats (`/ws` JWT branch), `/api/joshua/*`, and `/api/v1/leads` are disabled on standalone personal installs unless explicitly opted in. When enabled, Mode B spawns `bwrap` via shell-free `argv` arrays (`--tmpfs /tmp`, read-only CLI binds, unlinked `0600` one-shot secret files, `AIM_ADMIN_CLI_EMAILS` default-deny allowlist) and enforces read-only `SQLITE_SELECT` authorizers + `muted='1'` filtering on per-contract databases.

## Residual SPA Risk (XSS)

The AIM-Connect frontend is a Single Page Application (SPA) that stores the active session `API Token` and optional `E2EE Secret` in browser `localStorage` (cleared automatically on logout or session expiry) and injects `x-api-token` strictly on same-origin `/api/*` requests.

- **Threat:** A Cross-Site Scripting (XSS) vulnerability in the browser context could read `localStorage` and compromise an active session.
- **Mitigation:** FastAPI enforces a strict `Content-Security-Policy` (`script-src 'self'` with locally bundled Monaco workers and zero external script CDNs, plus `sandbox` CSP on archived HTML transcripts), `X-Content-Type-Options: nosniff`, and `X-Frame-Options: DENY`, alongside symlink-aware `realpath` + `.env*` / `AUTH_STATE_DIR` blocks across File, Browser, and Terminal APIs. Because the UI embeds rich developer components (`Monaco Editor` and `xterm.js`), we make **no false "XSS-proof" claims**—only run AIM-Connect on trusted HTTPS origins and never run the backend process as `root`.
