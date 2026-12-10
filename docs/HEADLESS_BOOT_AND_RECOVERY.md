# Headless Boot, Supervised Control Plane & Break-Glass Recovery

This guide explains how **AIM-Connect** stays reachable across unattended reboots, `tmux` restarts, and heavy AI agent memory spikes—and how to recover cleanly from your phone or laptop without physical console access.

---

## 1. Architecture: Supervised Control Plane + Two-Stage Safe Boot

AIM-Connect separates its **control plane** from the **`tmux` workload multiplexer**:

1. **Stage 1 — OS-Supervised Control Plane (`systemd --user`, outside `tmux`):**
   - `aim-connect.service` runs `./startup.sh --foreground` (`:8000`) with `Restart=always`, `RestartSec=2`, `KillMode=process`, and `OOMPolicy=continue`, while initial `tmux` server bootstraps launch inside a detached `systemd-run --user --scope` (`#362`). Restarting `aim-connect.service` therefore signals only Uvicorn and never kills live `tmux` sessions.
   - `aim-mcp.service` (optional, `:8001`) and `aim-cloudflared.service` (optional Cloudflare tunnel) run as sibling supervised services.
   - Because `:8000` and `cloudflared` do **not** live inside `tmux`, a `tmux` crash or `tmux kill-server` never takes down the AIM-Connect web UI.
   - On non-`systemd` hosts (macOS, containers, minimal WSL), `./startup.sh` automatically falls back to the `aim-connect-workspace` `tmux` session.

2. **Stage 2 — Safe Boot Selective Session Restore (`auto_restore_on_boot: false` default):**
   - After a reboot, AIM-Connect comes online in ~3 seconds (~150 MB RAM) **without** immediately spawning 15+ heavy AI CLI sessions at once (and stale browser tabs reconnecting to `/ws` receive a clean `4004` `session_missing` signal instead of spawning blank ghost sessions).
   - When you sign in to the web UI, the Home screen displays the **Safe Boot Recovery Card**:
     - **RESTORE ALL (`N`):** Reopens every saved session and resumes each AI agent's exact conversation (`#313` per-pane manifest).
     - **SELECT SESSIONS...:** Lets you uncheck a specific session that triggered an out-of-memory spike or crash before restoring the rest.
   - Every `tmux-resurrect` restore runs outside synchronous `tmux run-shell` under a bounded process-group `timeout -k 5` (`AIM_RESURRECT_RESTORE_TIMEOUT_S`, default `45` seconds) with an unconditional `EXIT` trap so a stalled pane or `tmux_spinner.sh` status bar always reaps and resets cleanly (`#364`).
   - If you prefer unattended full restore on boot, enable **Auto-Restore After Restart** in **Settings → TMUX & BOOT**.

---

## 2. Linux Headless Setup (`systemd --user` + `linger`)

Install and enable the supervised `systemd --user` service suite:

```bash
./scripts/install-headless-boot.sh --install --configure-tmux --start
```

Allow user services to start at machine boot before any interactive desktop/SSH login:

```bash
sudo loginctl enable-linger "$USER"
```

### Useful Operations

```bash
# Check installed units and status
./scripts/install-headless-boot.sh --status
systemctl --user status aim-connect.service aim-cloudflared.service

# Recycle :8000 cleanly without dropping cloudflared or :8001
./backend/restart_server.sh

# Full 1-command uninstall (stops, disables, and removes all 4 user units)
./scripts/install-headless-boot.sh --uninstall
```

---

## 3. Windows 11 + WSL2 Always-On & Pre-Login `ONSTART`

By default, Windows 11 puts WSL2 to sleep a few seconds after the last terminal window closes, and only starts user startup items after interactive desktop sign-in.

### Standard Always-On (Post-Sign-In)

```bash
./scripts/wsl-keepalive.sh on
```

Sets `vmIdleTimeout=-1` in `.wslconfig`, installs a zero-window launcher in Windows `shell:startup`, and spawns the background keepalive handle immediately.

### Pre-Login Boot (`ONSTART` Scheduled Task)

To bring WSL2 + `systemd` online automatically after an overnight Windows Update reboot **even while Windows sits at the lock screen**, register the `AIM-Connect-WSL-Boot` (`ONSTART`) Scheduled Task:

```bash
# Run from an elevated terminal (or click ENABLE PRE-LOGIN BOOT in Settings -> TMUX & BOOT)
./scripts/wsl-keepalive.sh on --onstart
```

If invoked without Windows Administrator privileges, `wsl-keepalive.sh` falls back gracefully to `shell:startup` so standard Always-On keeps working. You can also register `AIM-Connect-WSL-Boot` (`ONSTART`, automatically cleaning up any legacy `AIM-WSL-Keepalive` task) once from an elevated Windows PowerShell window using the repo path:

```powershell
powershell.exe -ExecutionPolicy Bypass -File "\\wsl.localhost\Ubuntu\home\<user>\aim-connect\scripts\windows\install-wsl-keepalive.ps1" -Install
```

### Full Revert

```bash
# Stops the keepalive handle, removes Startup VBS + AIM-Connect-WSL-Boot task, and strips vmIdleTimeout=-1
./scripts/wsl-keepalive.sh off
```

---

## 4. Break-Glass Out-of-Band Recovery (Tailscale + OpenSSH)

Even with `Restart=always` and Safe Boot, keep a zero-maintenance out-of-band shell path independent of Cloudflare DNS/tunnels:

1. **Tailscale Unattended Mode + Tailscale SSH:**
   - **Linux / WSL2:** Install Tailscale and enable SSH over your private tailnet:
     ```bash
     sudo tailscale up --ssh
     ```
   - **Windows 11 Host:** Open the Tailscale tray menu → **Preferences** → enable **Run unattended** so the Windows host joins your tailnet at the lock screen before login.
2. **OpenSSH Fallback:** Enable `sshd` (`sudo systemctl enable --now ssh`) bound or firewalled to your LAN / Tailscale interface (`tailscale0`) so you can always run `journalctl --user -u aim-connect.service -n 100` or `./backend/restart_server.sh` from your phone's SSH client.

See the root [README.md](../README.md) and [SECURITY.md](../SECURITY.md) for 3FA and transport hardening details.
