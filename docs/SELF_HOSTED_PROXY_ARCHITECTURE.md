# Self-Hosted Reverse Proxy Architecture (Caddy + Static IP)

If your server has a **public static IPv4/IPv6 address** (such as a cloud VPS or dedicated server), you can expose AIM-Connect directly over HTTPS using **Caddy** with automatic Let's Encrypt TLS certificates—no third-party tunnel daemon required.

---

## 1. Subdomain Layout (`example.com`)

Point DNS `A` / `AAAA` records for each AIM-Connect node to its server's static IP:

* **Primary Node:** `aim.example.com` → Server 1 Static IP
* **Secondary Node (Optional):** `lab.example.com` → Server 2 Static IP

Link multiple nodes together via `AIM_PEER_SERVERS="MAIN|https://aim.example.com|#00FFA3,LAB|https://lab.example.com|#00B8FF"` (see [`MULTI_SERVER_ARCHITECTURE.md`](./MULTI_SERVER_ARCHITECTURE.md)).

---

## 2. Step-by-Step Production Setup

### Phase 1: Firewall & Host Prerequisites
Allow inbound HTTP (ACME challenge) and HTTPS, while keeping port `8000` closed to the public internet:
```bash
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
```

### Phase 2: Build & Start AIM-Connect on `:8000`
In production, FastAPI serves the compiled `frontend/dist` bundle directly on port `8000` (never run Vite `npm run dev` in production):
```bash
./scripts/quickstart.sh
AIM_HOST=127.0.0.1 ./startup.sh
```
*(For unattended reboot recovery on `systemd` Linux hosts, run `./scripts/install-headless-boot.sh --install --configure-tmux --start`; see [`HEADLESS_BOOT_AND_RECOVERY.md`](./HEADLESS_BOOT_AND_RECOVERY.md)).*

### Phase 3: Configure Caddy (`/etc/caddy/Caddyfile`)
Install Caddy (`sudo apt-get install -y caddy`) and proxy HTTPS + WebSockets to loopback `127.0.0.1:8000`. Because Caddy connects from `127.0.0.1`, AIM-Connect's `resolve_client_ip()` and `is_secure_transport()` automatically honor `X-Forwarded-For` and `X-Forwarded-Proto: https`:

```caddyfile
aim.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

Reload Caddy:
```bash
sudo systemctl reload caddy
```

---

## 3. Verifying Your Deployment

1. Check local health: `curl -sf https://aim.example.com/api/health`
2. Visit `https://aim.example.com` from your phone or laptop browser, sign in with your 3FA credentials printed on first boot, and optionally register a **FaceID / TouchID** passkey in **Settings → Security**.
