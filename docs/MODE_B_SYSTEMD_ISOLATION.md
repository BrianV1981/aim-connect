# Mode B Multi-Tenant Gateway — Least-Privilege `systemd` Isolation

When running **AIM-Connect** in **Mode B** (`AIM_ENABLE_HOSTED_MODULES=true`) as an internet-facing HTTP/SSE SQLite analyst gateway on a shared Linux VPS, run the FastAPI process under a dedicated unprivileged OS service account (`aim-analyst`) rather than a general login user that owns sibling application secrets or ETL cron pipelines.

See the ready-to-install unit template at [`../scripts/systemd/aim-connect-mode-b.service`](../scripts/systemd/aim-connect-mode-b.service).

---

## 1. Account & Filesystem Boundary Setup

```bash
# 1. Create a dedicated login-disabled service account
sudo useradd --system --create-home --home-dir /var/lib/aim-analyst \
  --shell /usr/sbin/nologin aim-analyst

# 2. Scope writable directories strictly to auth_data/ and agent_workspaces/
sudo mkdir -p /opt/aim-connect/auth_data /opt/aim-connect/agent_workspaces
sudo chown -R aim-analyst:aim-analyst /opt/aim-connect/auth_data /opt/aim-connect/agent_workspaces
sudo chmod 0700 /opt/aim-connect/auth_data /opt/aim-connect/agent_workspaces

# 3. Keep per-tenant SQLite files read-only to aim-analyst (owned by ETL writer user, group-readable 0440)
#    so Mode B queries can read shared_database/*.db via ?mode=ro without write permissions:
# sudo chown root:aim-analyst /opt/aim-connect/agent_workspaces/agent-*/shared_database/*.db
# sudo chmod 0440 /opt/aim-connect/agent_workspaces/agent-*/shared_database/*.db
```

---

## 2. Recommended Mode B `.env` Hardening Flags

```ini
AIM_ENABLE_HOSTED_MODULES=true
AIM_ENABLE_PUBLIC_TUI_WS=false
AIM_ALLOW_SUBSCRIBER_BYOK=false
AIM_JOSHUA_SQL_TIMEOUT_MS=2500
AIM_JOSHUA_EXPORT_RATE_LIMIT_PER_MIN=20
AIM_JOSHUA_MAX_EXPORT_FILES=50
```

| Variable | Default | Purpose |
|----------|---------|---------|
| `AIM_ENABLE_PUBLIC_TUI_WS` | `false` | Keeps legacy `/ws` PTY, `/api/grok/oauth/*`, and `/api/fleet/sessions/*` routes disabled on HTTP-only analyst gateways (`#372`). |
| `AIM_ALLOW_SUBSCRIBER_BYOK` | `false` | Blocks client-supplied `X-Joshua-BYOK-Key` headers from bypassing monthly `ql` query quotas (`#371`). |
| `AIM_JOSHUA_SQL_TIMEOUT_MS` | `2500` | Aborts runaway SQLite joins via `conn.set_progress_handler` (`#370`). |
| `AIM_BWRAP_UNSHARE_NET` | `false` | Optional `--unshare-net` network namespace isolation when `AIM_ENABLE_PUBLIC_TUI_WS=true` (`#372`). |

---

## 3. Enabling the Hardened Unit

```bash
sudo cp /opt/aim-connect/scripts/systemd/aim-connect-mode-b.service /etc/systemd/system/aim-connect.service
sudo systemctl daemon-reload
sudo systemctl enable --now aim-connect.service
sudo systemctl status aim-connect.service
```

Key `systemd` sandboxing directives enforced by the template:
- `User=aim-analyst` + `ProtectHome=tmpfs`: Hides `/home/*` sibling repositories, SSH keys, and `.env` files from the `:8000` worker.
- `ProtectSystem=strict` + `ReadOnlyPaths=` / `ReadWritePaths=`: Mounts the OS root and `backend/` code read-only, granting write access exclusively to `agent_workspaces/` and `auth_data/`.
- `NoNewPrivileges=true`, `PrivateTmp=true`, `RestrictSUIDSGID=true`: Blocks setuid escalation and shared `/tmp` side channels.
- `MemoryMax=2G` & `CPUQuota=150%`: Prevents any single gateway worker spike from starving co-hosted services (`cloudflared`, reverse proxies, or ETL jobs).
