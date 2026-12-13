# Mode B Multi-Tenant Gateway — Least-Privilege `systemd` Isolation

When running **AIM-Connect** in **Mode B** (`AIM_ENABLE_HOSTED_MODULES=true`) as an internet-facing HTTP/SSE SQLite analyst gateway on a shared Linux VPS, run the FastAPI process under a dedicated unprivileged OS service account (`aim-analyst`) rather than a general login user that owns sibling application secrets, SSH keys, tunnel credentials, or ETL cron pipelines.

See the ready-to-install unit template at [`../scripts/systemd/aim-connect-mode-b.service`](../scripts/systemd/aim-connect-mode-b.service).

---

## 1. Account & Two-User ETL / Analyst Filesystem Boundary Setup

```bash
# 1. Create a dedicated login-disabled service account
sudo useradd --system --user-group --create-home --home-dir /var/lib/aim-analyst \
  --shell /usr/sbin/nologin aim-analyst

# Optional one-way group membership when a separate ETL user (e.g. etl-runner) syncs daily SQLite files:
# etl-runner joins group aim-analyst for backup/audit reads; aim-analyst NEVER joins etl-runner's group.
# sudo usermod -aG aim-analyst etl-runner

# 2. Scope writable directories strictly to auth_data/ (0750) and agent_workspaces/ (0750 / 2770 — zero world bits)
sudo mkdir -p /opt/aim-connect/auth_data /opt/aim-connect/agent_workspaces
sudo chown -R aim-analyst:aim-analyst /opt/aim-connect/auth_data
sudo chmod 0750 /opt/aim-connect/auth_data

# Single-owner workspaces (0750) or two-account ETL + analyst group-shared workspaces (2770, o-rwx):
sudo chown etl-runner:aim-analyst /opt/aim-connect/agent_workspaces
sudo chmod 2770 /opt/aim-connect/agent_workspaces
sudo chmod 2770 /opt/aim-connect/agent_workspaces/agent-*
sudo chmod 0640 /opt/aim-connect/agent_workspaces/agent-*/.env

# 3. Sticky read-only shared_database/ boundary (1770 + 0640 DB):
#    Allows SQLite WAL ?mode=ro -shm coordination while kernel-blocking aim-analyst
#    from modifying (EACCES) or unlinking/replacing (EPERM) joshua.db:
sudo chown etl-runner:aim-analyst /opt/aim-connect/agent_workspaces/agent-*/shared_database
sudo chmod 1770 /opt/aim-connect/agent_workspaces/agent-*/shared_database
sudo chown etl-runner:aim-analyst /opt/aim-connect/agent_workspaces/agent-*/shared_database/joshua.db
sudo chmod 0640 /opt/aim-connect/agent_workspaces/agent-*/shared_database/joshua.db
```

> **Workspace Git Commits Across Service Accounts (`safe.directory`):**  
> When an ETL account initializes `agent-*/.git` and `aim-connect.service` runs as `User=aim-analyst`, ensure `agent-*/.git` is group-writable (`2770` dirs / `0660` files under group `aim-analyst`, zero world bits). `routes_joshua_analyst.py` passes `-c safe.directory=<workspace_dir>` automatically on `update_memory_wiki` and `prepare_baton_handoff` commits.

---

## 2. Recommended Mode B `.env` Hardening Flags

```ini
AIM_ENABLE_HOSTED_MODULES=true
AIM_ENABLE_PUBLIC_TUI_WS=false
AIM_ALLOW_SUBSCRIBER_BYOK=false
AIM_JOSHUA_SQL_TIMEOUT_MS=2500
AIM_JOSHUA_HIDE_INTERNAL_TOOL_EVENTS=true
AIM_JOSHUA_EXPORT_RATE_LIMIT_PER_MIN=20
AIM_JOSHUA_MAX_EXPORT_FILES=50
AIM_AUTH_DIR=/opt/aim-connect/auth_data
```

| Variable | Default | Purpose |
|----------|---------|---------|
| `AIM_ENABLE_PUBLIC_TUI_WS` | `false` | Keeps legacy `/ws` PTY, `/api/grok/oauth/*`, and `/api/fleet/sessions/*` routes disabled on HTTP-only analyst gateways (`#372`). |
| `AIM_ALLOW_SUBSCRIBER_BYOK` | `false` | Blocks client-supplied `X-Joshua-BYOK-Key` headers from bypassing monthly `ql` query quotas (`#371`). |
| `AIM_JOSHUA_SQL_TIMEOUT_MS` | `2500` | Aborts runaway SQLite joins via `conn.set_progress_handler` (`#370`). |
| `AIM_JOSHUA_HIDE_INTERNAL_TOOL_EVENTS` | `false` | Scrubs internal tool-call telemetry payloads on public multi-tenant SSE streams (`#379`). |
| `AIM_REQUIRE_JWT_PURPOSE` | `false` | Rejects gateway JWTs missing an explicit `"p"` purpose claim when set to `true` (`#374`). |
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
- `User=aim-analyst` + `Group=aim-analyst` + `UMask=0007`: Runs under an unprivileged non-login UID and ensures newly created runtime files carry zero world-readable bits (`o=---`).
- `ProtectHome=tmpfs` + `InaccessiblePaths=`: Hides `/home/*` (or explicitly masks sibling ETL `.env`, `.ssh`, `.cloudflared`, and `.config` paths when co-hosted under a shared parent directory).
- `ProtectSystem=strict` + `ReadOnlyPaths=` / `ReadWritePaths=`: Mounts the OS root, virtualenv, and `backend/` code read-only, granting write access exclusively to `agent_workspaces/` and `auth_data/`.
- `KillMode=process`, `MemoryMax=2G`, & `CPUQuota=150%`: Prevents `:8000` restarts from killing detached helper scopes (`#362`) and bounds memory/CPU usage so co-hosted tunnels or ETL jobs are never starved.
- `NoNewPrivileges=true`, `PrivateTmp=true`, `RestrictSUIDSGID=true`, `LockPersonality=true`: Blocks setuid escalation and shared `/tmp` side channels.
