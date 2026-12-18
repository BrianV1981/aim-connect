# Inbound Agent Email (`@agents.<yourdomain>`) — Cloudflare Email Routing Worker → HMAC Webhook

AIM-Connect supports two-way threaded email with J.O.S.H.U.A. AI-Analyst seats using **Cloudflare Email Routing** on a dedicated subdomain (for example, `agents.example.com`) paired with the open-source `postal-mime` Edge Worker in [`../scripts/cloudflare/inbound-email-worker/`](../scripts/cloudflare/inbound-email-worker/).

This architecture requires **zero open TCP port `25`** on the origin VPS (delivering HTTPS webhooks over your existing Cloudflare Tunnel) and leaves your root domain's `MX` records (e.g., `@example.com` on Google Workspace, Microsoft 365, or Bluehost) completely untouched.

---

## 1. Subdomain DNS Isolation (`agents.<yourdomain>`)

Scope Cloudflare Email Routing strictly to the `agents` subdomain so root `@<yourdomain>` corporate mail is unaffected:

| Type | Name | Value / Target | Purpose |
|------|------|----------------|---------|
| `MX` | `agents` | `route1.mx.cloudflare.net` (prio `69`), `route2.mx.cloudflare.net` (`95`), `route3.mx.cloudflare.net` (`23`) | Routes `*@agents.<yourdomain>` inbound SMTP to Cloudflare Email Routing edge. |
| `TXT` | `agents` | `"v=spf1 include:_spf.mx.cloudflare.net ~all"` | Subdomain SPF policy for `agents.<yourdomain>`. |
| `TXT` | `_dmarc.agents` | `"v=DMARC1; p=reject; adkim=r; aspf=r;"` | Enforces strict DMARC alignment on `agents.<yourdomain>`. |

In **Cloudflare Dashboard → Email → Email Routing → Routing Rules**:
1. Add subdomain **`agents.<yourdomain>`**.
2. Set the **Catch-All** rule (`*@agents.<yourdomain>`) action to **Send to a Worker** → `aim-inbound-email-worker`.

---

## 2. Mandatory Security Guardrails (`#378`)

> **Critical Anti-Prompt-Injection Invariant:**  
> An open agent email inbox that runs LLM tool loops on arbitrary inbound mail is an immediate indirect prompt-injection and data-exfiltration vector. `POST /api/joshua/inbound-email` enforces five non-negotiable guardrails before any LLM call can occur:

1. **Dedicated HMAC-SHA256 Webhook Auth + 300s Skew + SQLite Replay Cache:**
   - The Worker signs `X-AIM-Email-Timestamp + "." + raw_json_body` using `AIM_INBOUND_EMAIL_WEBHOOK_SECRET` (`X-AIM-Email-Signature: sha256=<hex>`).
   - The backend verifies signatures with `hmac.compare_digest`, rejects secrets identical to `AIM_GATEWAY_SIGNING_SECRET`, blocks timestamps outside `±300s`, and deduplicates `(message_sha256, recipient + Message-ID)` in `0600` `AUTH_STATE_DIR/inbound_email_state.db` (`HTTP 409` on replay).
2. **Mail-Loop & Bounce Storm Breaker:**
   - Immediately drops (`HTTP 202`, zero reply, zero LLM call) empty envelope bounces (`MAIL FROM: <>`), `mailer-daemon`/`postmaster`/`noreply` senders, `Auto-Submitted` (`!= "no"`), `Precedence: bulk|junk|list|auto_reply`, `X-Auto-Response-Suppress`, and self-originating `@agents.<yourdomain>` or parent-domain addresses.
3. **Cryptographic Sender Lock + RFC 5322 `From:` Domain Alignment:**
   - Rejects multi-address `From:` header smuggling (`From: victim@corp.com, attacker@evil.com`).
   - Requires single RFC 5322 `From:` to match the target seat's server-verified `seat_email` (from `AUTH_STATE_DIR/inbound_seat_allowlist.json` or provisioned workspace `.env` — never LLM-writable files).
   - Requires Cloudflare's topmost `Authentication-Results` to prove cryptographic authenticity **aligned with the `From:` domain**: `dmarc=pass`, OR `From:`-aligned `dkim=pass` (`header.d=`), OR `From:`-aligned `spf=pass` (where envelope `MAIL FROM` domain aligns with `From:` domain, defeating unaligned `spf=pass` spoofing from `evil.com`).
4. **Zero-LLM Drop / Passive Quarantine for Unverified Senders:**
   - Messages failing sender lock or domain alignment **never invoke the LLM or any tool**.
   - `AIM_INBOUND_EMAIL_UNVERIFIED_POLICY=reject` (default) rejects with `HTTP 403`; `quarantine` logs inert plain-text metadata into the `0600` `quarantine_emails` SQLite table (`HTTP 202`) with no HTML rendering or auto-reply.
5. **Hard-Locked Outbound Recipient (`Reply-To` Hijack Prevention) & Export Containment:**
   - Outbound replies (`To:`) are always hard-locked to the seat's verified `seat_email`, ignoring any untrusted `Reply-To:` header in the incoming email.
   - Replies set `Reply-To: joshua+<operator_id>@agents.<yourdomain>`, `In-Reply-To`, `References`, and `Auto-Submitted: auto-replied`, and scope attachments strictly to `exports/*.{csv,xlsx}`.
   - Every inbound email and assistant response is persisted into the seat's active `conversations.db` generation (`GEN #N`) so the thread appears seamlessly in the web dashboard.
6. **Durable Send Idempotency & Inbound Channel Tool Boundary (`#387`):**
   - Outbound `email_lead_report` and final threaded replies reserve a `(seat_email, context_id, step_key)` row in `AUTH_STATE_DIR/inbound_email_state.db` before SMTP; `pending`/`sent`/`uncertain` states are never auto-resent, and ambiguous SMTP failures are recorded `uncertain` for review.
   - Inbound webhook processing records `processing`/`completed`/`failed_before_send`/`sent_uncertain` state so only safe pre-send failures may be retried; `message_sha256` comes from the signed webhook payload and any `X-AIM-Message-SHA256` header must match.
   - Inbound-email turns use a deterministic tool allowlist (read/report/export/email only); network, wiki/profile/handoff writes, and ticket mutations are blocked, and slash-skill directives are not expanded from email bodies.

---

## 3. Deploying the Cloudflare Worker & Backend Configuration

### Backend `.env` (`aim-connect`)
```ini
AIM_ENABLE_HOSTED_MODULES=true
AIM_INBOUND_EMAIL_DOMAIN=agents.example.com
# Generate a dedicated 64-char hex secret (distinct from AIM_GATEWAY_SIGNING_SECRET):
#   openssl rand -hex 32
AIM_INBOUND_EMAIL_WEBHOOK_SECRET=<64-char-hex>
AIM_INBOUND_EMAIL_UNVERIFIED_POLICY=reject
AIM_INBOUND_EMAIL_MAX_PER_HOUR=10
```

### Cloudflare Worker (`scripts/cloudflare/inbound-email-worker/`)
```bash
cd scripts/cloudflare/inbound-email-worker
cp wrangler.toml.example wrangler.toml
# Edit AIM_INBOUND_WEBHOOK_URL in wrangler.toml to point at your tunnel endpoint:
#   https://api.example.com/api/joshua/inbound-email
npm install
npm test
npx wrangler secret put AIM_INBOUND_EMAIL_WEBHOOK_SECRET
npm run deploy
```
