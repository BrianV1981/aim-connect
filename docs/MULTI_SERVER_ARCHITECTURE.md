# Multi-Server Architecture (`#306` Origin Switcher & `#344` Mutual PWA Scope)

AIM-Connect lets you link multiple machines—such as a local Linux/WSL2 **Workstation** running **Mode A** (`AIM_ENABLE_HOSTED_MODULES=false`) and a remote **Cloud VPS** running **Mode A** or **Mode B** (`AIM_ENABLE_HOSTED_MODULES=true`)—and jump between them in a single tap from desktop or mobile.

---

## 1. How Multi-Server Switching Actually Works

Unlike fragile proxy designs, **every AIM-Connect node is a complete, self-contained HTTPS web app** serving its own compiled `frontend/dist` bundle and FastAPI `:8000` backend:

1. **Configure Peer Nodes (`AIM_PEER_SERVERS` or Settings → Server Badge):**
   Set `AIM_PEER_SERVERS` in `.env` (or add peers in **Settings → Appearance / Server Identity**, persisted to `node_identity.json`) using `https://` origin URLs:
   ```ini
   AIM_NODE_LABEL="HOME-PC"
   AIM_APP_COLOR="#00FFA3"
   AIM_PEER_SERVERS="HOME-PC|https://aim.example.com|#00FFA3,CLOUD-VPS|https://vps.example.com|#00B8FF"
   ```
   *(Note: Always enter standard `https://` web origins—never raw WebSocket scheme paths; `sanitize_server_url()` normalizes and validates `http(s)://` origins automatically).*
2. **Mutual PWA `scope_extensions` (`#344`):**
   Each node's dynamic `/manifest.json` (`backend/node_identity.py`) automatically publishes `scope_extensions` listing its configured `https://` peers (`/.well-known/web-app-origin-association`), so switching between `https://aim.example.com` and `https://vps.example.com` inside an installed mobile PWA stays fullscreen without popping open an in-app browser address bar.
3. **Per-Origin Authentication & 1-Tap Passkeys (`#349`):**
   - Each server maintains its own isolated `tokens.json` session store—tokens are **not** shared across origins.
   - Register a **FIDO2 Passkey (`FaceID` / `TouchID` / `YubiKey`)** once on each node (or share a common parent `WEBAUTHN_RP_ID="example.com"` across subdomains like `aim.example.com` and `vps.example.com`). Switching servers re-authenticates in `<1s` via biometric prompt with zero TOTP typing.

---

## 2. Recommended Networking Topologies

### Option A: Tailscale Serve (`https://<node>.<tailnet>.ts.net` — Best for Private Fleets)
* **Setup:** Install Tailscale on each host and your phone, then run `./scripts/tailscale-serve.sh on` on every server to expose `:8000` over automatic MagicDNS TLS certificates.
* **Peer Config:** Add `https://workstation.tailnet.ts.net` and `https://vps.tailnet.ts.net` to `AIM_PEER_SERVERS`.
* **Pros:** Zero public internet exposure, automatic HTTPS for WebAuthn Passkeys, and survives residential IP changes.

### Option B: Cloudflare Named Tunnels (Best for Clientless Browser Access)
* **Setup:** Bind each server's port `8000` to its own subdomain (`https://aim.example.com`, `https://vps.example.com`) using `cloudflared`.
* **Critical Dual-Tunnel Rule:** Mint a **separate Cloudflare tunnel UUID** for every physical/cloud machine (e.g., `aim-workstation` vs. `aim-vps`). Never run the same tunnel UUID on two hosts simultaneously, or Cloudflare will load-balance requests across both machines and break stateful WebSockets.

### Option C: Direct VPS Reverse Proxy (Caddy / Nginx)
* **Setup:** On cloud servers with static public IPs, reverse-proxy `https://vps.example.com` to `127.0.0.1:8000` via Caddy (see [`SELF_HOSTED_PROXY_ARCHITECTURE.md`](./SELF_HOSTED_PROXY_ARCHITECTURE.md)).
