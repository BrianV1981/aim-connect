# Security Policy & Threat Model

## Supported Versions

| Version | Supported |
| :--- | :--- |
| `2.0.x` (`master`) | ✅ Supported |
| `< 2.0.0` | ❌ Upgrade to `v2.0.0+` |

## Reporting a Vulnerability

**Please do NOT open public GitHub issues for security vulnerabilities.**

Report vulnerabilities privately via **GitHub Private Vulnerability Reporting**:
- **Advisory Portal:** <https://github.com/BrianV1981/aim-connect/security/advisories/new>

Include steps to reproduce, affected endpoints or files, and impact assessment. You can expect an initial acknowledgment within **72 hours** and coordinated disclosure once a fix is released.

---

## Security Architecture & Invariants

1. **Three-Factor Auth (3FA) + FIDO2 WebAuthn:** Interactive cockpit access requires Stealth Passphrase + Admin Password + TOTP (with replay protection, sliding 4-hour active-user token TTL, and lockout rate limiting) or registered FIDO2 Passkeys (`FaceID` / `TouchID` / `Windows Hello` / `YubiKey`).
2. **Host-TTY-Only Credential Bootstrap:** `totp.secret`, `password.hash`, and `passphrase.hash` (`0600` inside `AIM_AUTH_DIR`) are printed **once** on the local host TTY during first boot and are never readable or resettable through web endpoints.
3. **Transport & End-to-End Encryption:** Non-localhost plain-HTTP traffic is rejected (`HTTP 403`) unless arriving over an HTTPS proxy (`X-Forwarded-Proto: https`) or opt-in WireGuard-encrypted Tailscale CGNAT (`AIM_TAILSCALE_MODE=true`). Optional client-side `AES-256-GCM` WebSocket encryption scrambles terminal frames in the browser before they traverse any TLS tunnel.
4. **Opt-In Hosted Sandbox Gateway (`AIM_ENABLE_HOSTED_MODULES=false` by default):** Multi-tenant `bwrap` seats, `/api/joshua/*`, and `/api/v1/leads` remain disabled on standalone personal installs unless explicitly enabled.

## Residual SPA Risk (XSS)

The AIM-Connect frontend is a Single Page Application (SPA) that stores the active session `API Token` and optional `E2EE Secret` in browser `localStorage`.

- **Threat:** A Cross-Site Scripting (XSS) vulnerability in the browser context could read `localStorage` and compromise an active session.
- **Mitigation:** FastAPI enforces a strict `Content-Security-Policy` (without `'unsafe-eval'`), `X-Content-Type-Options: nosniff`, and `X-Frame-Options: DENY`, alongside path-traversal and argument-array subprocess guards across File, Browser, and Terminal APIs. Because the UI embeds rich components (`Monaco Editor` and `xterm.js`), we make **no false "XSS-proof" claims**—only run AIM-Connect on trusted origins and never render untrusted third-party HTML/JS inside your workspace.
