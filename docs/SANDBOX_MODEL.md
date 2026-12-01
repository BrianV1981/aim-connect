# A.I.M. Connect Sandbox Model (Bubblewrap — Mode B)

**Component:** Mode B Multi-Tenant Execution Engine (`backend/ws_handler.py` · `build_public_sandbox_bwrap_argv`)  
**Gate:** Opt-in via `AIM_ENABLE_HOSTED_MODULES=true` (disabled by default in **Mode A** personal cockpit installs)

---

## 1. Dual-Use Scope: Mode A vs. Mode B

*   **Mode A — Personal / Self-Hosted AI Fleet Cockpit (`AIM_ENABLE_HOSTED_MODULES=false`, Default):** Runs your own `tmux` sessions directly as your local OS user without `bwrap` wrapping so you have full access to your host repositories, compilers, Docker daemon, and system tools.
*   **Mode B — Multi-Tenant Sandbox & Database Gateway (`AIM_ENABLE_HOSTED_MODULES=true`, Opt-In):** Provisions isolated subscriber seats authenticated via HMAC-signed gateway JWTs (`AIM_GATEWAY_SIGNING_SECRET`). Every subscriber CLI runs inside an unprivileged Linux **Bubblewrap (`bwrap`)** namespace (`agent_workspaces/agent-<id>/`) so tenants cannot inspect host dotfiles, `/tmp` sockets, or neighboring workspaces.

---

## 2. Core `bwrap` Security Mechanics (`backend/ws_handler.py`)

When Mode B spawns a subscriber `tmux` session, `ws_handler.py` constructs a shell-free argument vector via `build_public_sandbox_bwrap_argv()` and invokes `asyncio.create_subprocess_exec("tmux", "new-session", ..., "--", "bwrap", ...)` directly—never `/bin/sh -c` string interpolation:

1. **Read-Only Root Filesystem (`--ro-bind / /`):** Grants read-only access to `/usr`, `/bin`, `/lib`, Python runtimes, and system libraries while preventing modification of host OS files.
2. **Private Ephemeral `/tmp` & Masked Home (`--dev /dev --proc /proc --tmpfs /tmp --tmpfs <home_dir>`):**
   - `--tmpfs /tmp` isolates `/tmp` per seat so sandboxes **cannot** see host `/tmp/tmux-<uid>/default` sockets or temporary host artifacts.
   - `--tmpfs <home_dir>` masks the host operator's home directory (`~/.ssh`, `~/.aws`, shell history, `.env`, and other tenants' credentials).
3. **Scoped Read-Only Tooling Mounts (`--ro-bind-try` & `_scoped_local_ro_binds`):**
   - Mounts only non-secret CLI binary/runtime subtrees (`~/.local/bin`, `~/.local/lib`, `~/.local/pipx`, `~/.gemini/antigravity-cli/bin`, `~/.gemini/trustedFolders.json`, `~/.opencode`, `~/.grok/bin`) **read-only (`--ro-bind-try`)**—never writable `--bind` on host executables or `~/.local/share` credential stores.
4. **Targeted Read-Write Tenant Mounts:**
   - `--bind {workspace_dir} {workspace_dir}` (`agent_workspaces/agent-<id>`)
   - `--bind {shared_data_dir} {workspace_dir}/shared_database`
5. **One-Shot Unlinked `0600` Secret Injection (`.seat_env_*.json`):**
   - BYOK API keys (`XAI_API_KEY`, `GEMINI_API_KEY`, provider tokens) are written to a `0600` one-shot JSON file inside `agent_brain_dir` and loaded + immediately `os.unlink()`ed by a tiny Python bootstrapper inside `bwrap`, keeping secrets out of `/proc/<pid>/cmdline` and `tmux list-panes` arguments.
   - Outbound email uses expiring workspace-bound loopback tokens (`AIM_EMAIL_RELAY_TOKEN` -> `/api/sandbox/email-relay`); raw `AIM_SMTP_PASS` credentials never enter the sandbox.
6. **Privileged Harness Allowlist (`AIM_ADMIN_CLI_EMAILS`):**
   - Public harnesses are restricted to `ALLOWED_PUBLIC_HARNESSES` (`opencode`, `grok`, `agy`). Requests for `admin-cli` are rejected unless the verified JWT email is explicitly listed in `AIM_ADMIN_CLI_EMAILS` (default empty / deny-all).

---

## 3. Per-Harness Sandbox Profiles (`agent_workspaces/agent-<id>`)

### 3.1 OpenCode (`opencode`)
- Writes pure-JSON provider config and auth into `{workspace_dir}/opencode_data/` (`opencode_providers.py`).
- Mounts `{workspace_dir}/opencode_data` to `~/.local/share/opencode`, scoped read-only binaries via `_scoped_local_ro_binds`, and read-only skills via `opencode_skills.py`.

```text
bwrap --ro-bind / / --dev /dev --proc /proc --tmpfs /tmp --tmpfs /home/operator \
  --setenv AIM_VESSEL_CLI opencode \
  --dir /home/operator/.config \
  --bind .../agent_workspaces/agent-jane_doe_example_com/opencode_data/joshua_config /home/operator/.config/opencode \
  --ro-bind-try /home/operator/.local/bin /home/operator/.local/bin \
  --ro-bind-try /home/operator/.opencode /home/operator/.opencode \
  --bind .../agent_workspaces/agent-jane_doe_example_com/opencode_data /home/operator/.local/share/opencode \
  --bind .../agent_workspaces/agent-jane_doe_example_com .../agent_workspaces/agent-jane_doe_example_com \
  --bind .../shared_data .../agent_workspaces/agent-jane_doe_example_com/shared_database \
  --chdir .../agent_workspaces/agent-jane_doe_example_com -- \
  python3 -c "<loads & unlinks .seat_env_*.json, then os.execvpe opencode --auto --model ...>"
```

### 3.2 Grok (`grok`)
- Mounts `{workspace_dir}/grok_data` at `~/.grok` and overlays `~/.grok/bin` + `~/.grok/downloads` read-only (`--ro-bind-try`), validating `--model` and `--reasoning-effort` against strict allowlists.

### 3.3 Antigravity (`agy`)
- Mounts `~/.gemini` and `~/.gemini/antigravity-cli/bin` read-only (`--ro-bind-try`), while binding per-tenant `brain/`, `conversations/`, `summary_store.db`, and per-tenant `antigravity-oauth-token` inside `agent_workspaces/agent-<id>/`.

---

## 4. Security Boundaries Summary

| Boundary | Enforcement Mechanism | Protection Guaranteed |
|---|---|---|
| **Mode A Safe Default** | `AIM_ENABLE_HOSTED_MODULES=false` | Subscriber JWT `/ws` connections are rejected (`4003`) on personal cockpit nodes. |
| **Zero Host Shell Pre-Exec** | `create_subprocess_exec("tmux", ..., "--", "bwrap", ...)` | User-supplied model/provider strings never touch `/bin/sh -c` on the host OS. |
| **Inter-Tenant Isolation** | `--tmpfs <home_dir>` + `--bind .../agent-<id>` | Seat A cannot read or write Seat B's `agent_workspaces/agent-<other>` files. |
| **Host `/tmp` & Socket Isolation** | `--tmpfs /tmp` | Sandboxed processes cannot attach to host `/tmp/tmux-<uid>` sockets. |
| **Host Binary Integrity** | `--ro-bind / /` + `--ro-bind-try` CLI mounts | Sandboxed processes cannot overwrite host binaries or `trustedFolders.json`. |
| **Secret Argv Hygiene** | One-shot unlinked `0600` `.seat_env_*.json` + `sandbox_smtp.py` | API keys and SMTP passwords do not leak in `ps aux` argv or sandbox env dumps. |

---

## 5. Planned Phase 2 Hardening

1. **Network Namespace Isolation (`--unshare-net`):** Restrict sandbox egress via a local proxy to approved LLM API endpoints and loopback `/api/sandbox/email-relay`.
2. **Seccomp Syscall Filters (`--seccomp`):** Block kernel keyring, `ptrace`, and mount-namespace syscalls inside seats.
3. **Cgroup Quotas (`cgroups v2`):** Cap per-seat CPU, RSS memory, and PID counts.
