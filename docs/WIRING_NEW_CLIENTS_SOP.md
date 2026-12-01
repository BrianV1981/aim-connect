# SOP: Provisioning a Mode B Multi-Tenant Operator Seat

This standard operating procedure covers onboarding an external subscriber/operator seat when running AIM-Connect in **Mode B — Multi-Tenant Sandbox & Per-Contract Database Gateway**.

> [!IMPORTANT]
> **Mode B Prerequisites (Disabled by Default in Mode A):**
> 1. Set `AIM_ENABLE_HOSTED_MODULES=true` in `.env` (personal Mode A installs default to `false` and reject JWT `/ws` seats with `WS 4003`).
> 2. Install Linux Bubblewrap (`sudo apt-get install -y bubblewrap` providing `bwrap`).
> 3. Configure a strong 64-character hex `AIM_GATEWAY_SIGNING_SECRET` (`openssl rand -hex 32`; placeholder strings are rejected at runtime).
> 4. *(Optional)* Set `AIM_ADMIN_CLI_EMAILS` only for trusted operator emails permitted to spawn `admin-cli`, and `AIM_SMTP_*` if seats send email via loopback `/api/sandbox/email-relay`.

---

## 1. Resolve the Canonical `workspace_id`

`ws_handler.resolve_workspace_id_for_email(email)` maps a verified JWT email (`"e"` claim) to `agent_workspaces/agent-<workspace_id>/`:

1. **External Registry Lookup (Optional):** If an external operator registry module is present (`core.identity.resolve_workspace_id_for_email`), AIM-Connect resolves opaque registry IDs (e.g., `op_01hxyz...`).
2. **Standalone Fallback (Default):** Lowercases and replaces **every non-alphanumeric character** (`re.sub(r"[^a-zA-Z0-9]", "_")`) with an underscore:
   - `Jane.Doe+ops@Example.com` → `jane_doe_ops_example_com`

---

## 2. Provision the Isolated Seat Directory

Create the tenant's workspace and per-contract `shared_database/` directory (`AIM_CONNECT_ROOT` defaults to the repository root):

```bash
export AIM_CONNECT_ROOT="${AIM_CONNECT_ROOT:-$(pwd)}"
mkdir -p "$AIM_CONNECT_ROOT/agent_workspaces/agent-<workspace_id>/shared_database"
```

---

## 3. Seed Per-Contract SQLite Data (Optional)

Place or initialize the tenant's contract database inside `shared_database/`:

```bash
sqlite3 "$AIM_CONNECT_ROOT/agent_workspaces/agent-<workspace_id>/shared_database/joshua.db" "VACUUM;"
```

*   Inside `bwrap`, `shared_data_dir` is mounted at `{workspace_dir}/shared_database`.
*   Gateway API routes (`GET /api/v1/leads` and `/api/joshua/*`) enforce `verify_gateway_jwt` purpose checks (`"p": "leads-dashboard"` / `"ai-analyst"`), read-only `SQLITE_SELECT` authorizers, `SAFE_MASTER_COLUMNS` projection, `muted='1'` row exclusion (including schema-qualified CTE guards), and monthly turn metering.

---

## 4. Verify Seat Readiness

```bash
ls -la "$AIM_CONNECT_ROOT/agent_workspaces/agent-<workspace_id>/shared_database/"
```

When the subscriber connects with a valid HMAC-signed gateway JWT (`AIM_GATEWAY_SIGNING_SECRET`), `ws_handler.py` spawns their selected public harness (`opencode`, `grok`, or `agy`) inside a shell-free `bwrap` namespace (`--tmpfs /tmp`, masked home directory, one-shot unlinked `.seat_env_*.json` API key injection). See [SANDBOX_MODEL.md](./SANDBOX_MODEL.md) for the full `bwrap` specification.
