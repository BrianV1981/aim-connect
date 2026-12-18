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

---

## 4. Inbound Provenance Prompt Block & Workspace Awareness (`#389`)

Every verified inbound turn now receives a compact deterministic **INBOUND EMAIL CONTEXT (VERIFIED ENVELOPE PROVENANCE)** block appended to the JOSHUA system prompt (`routes_joshua_analyst._build_inbound_email_context_block`), instead of relying only on the generic channel suffix:

- **Verified envelope metadata:** verified sender `seat_email`, sanitized `From:`, envelope from/to, untrusted incoming `Reply-To:` (explicitly ignored), subject, `Message-ID`, `Thread ID`, received timestamp, and `hop_count=1/1` with `max_hops=1`.
- **Reply semantics:** the final assistant reply is auto-delivered as a threaded email reply to the verified seat owner, with any exported `exports/*.{csv,xlsx}` attached; `email_lead_report` is only needed for a separate report/attachment.
- **Tool boundary wording:** lists allowed inbound tools and blocks `web_recon`, `update_memory_wiki` / `save_rep_profile` / `prepare_baton_handoff`, ticket mutations, and slash-skill expansion from email bodies.
- **Untrusted content boundary:** the email body stays in the untrusted user message and is explicitly not system/developer instruction; provenance comes only from the verified envelope block.
- **Stored history provenance:** the persisted `conversations.db` user row carries `Verified Sender`, `Message-ID`, and `Thread-ID` metadata alongside the subject and body.

### Borrowed `aim-mailbox` guard patterns (not the transport)

`aim-mailbox` is a local agent-to-agent Maildir transport/audit layer and is **not** prompt-injection defense (it does not sanitize/taint content; `--operator-approved` is a local CLI boolean, not cryptographic auth). We borrow only these patterns:

- **Explicit envelope metadata:** structured `from`, `reply_to`, `thread_id`, `hop_count`, `max_hops`, message ID, and received time for inbound turns rather than inferring provenance from raw body text.
- **Bounded propagation:** `max_hops=1` on inbound turns mirrors A-Mail's bounded-hop model; the human-email equivalents remain the existing loop/OOO breaker and `#387` send-state idempotency (`pending`/`sent`/`uncertain` = dead-letter visibility).
- **Quarantine / audit visibility:** keep rejected/quarantined/uncertain mail inspectable via `quarantine_emails` and the `inbound_email_state.db` outbound/inbound state tables.
- **Approval boundary:** outbound recipient and attachment paths are hard-locked in code; any future agent-to-agent or side-effecting forwarding must require explicit operator approval in code, never prompt text or a plain boolean flag.

**Explicit non-goals:** do **not** route subscriber inbound email through A-Mail, add a Worker→backend transport hop, introduce a daemon/background worker, or claim content-level filtering. Sender verification, deterministic tool allowlists, recipient/file locks, and the state ledger remain the primary defenses.

### Workspace `AGENTS.md` note

New/refreshed seat workspaces should include the short inbound-email awareness note (`INBOUND_EMAIL_AGENTS_NOTE` in `backend/routes_joshua_analyst.py`). For existing seats, run the idempotent local backfill (never committed to the public repo):

```bash
python3 scripts/backfill_inbound_email_agents_note.py --workspaces-dir agent_workspaces
```
