import json
import os
import sys
import re
import time
import asyncio
import concurrent.futures
import base64
import hashlib
import hmac
import struct
import fcntl
import termios
import subprocess
import pty
import signal
import errno
import hashlib
import select
import uuid
from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
import config as _aim_config
import main
from main import (
    AIM_CONNECT_ROOT, BACKEND_DIR, ENABLE_E2EE, E2EE_SECRET, ALLOWED_IPS, 
    auth_attempts, LOCKOUT_TIME, MAX_AUTH_ATTEMPTS, VALID_API_TOKENS,
    AGENT_WORKSPACES_DIR, HOME_DIR, is_token_valid, touch_api_token
)

_INIT_WS_ALLOWED_IPS = ALLOWED_IPS
_INIT_WS_ENABLE_E2EE = ENABLE_E2EE
_INIT_WS_E2EE_SECRET = E2EE_SECRET


def _get_plane_a_e2ee() -> tuple[bool, str]:
    """Resolve live Plane A E2EE settings from config while honoring test monkeypatches on ws_handler (#352)."""
    if ENABLE_E2EE != _INIT_WS_ENABLE_E2EE or E2EE_SECRET != _INIT_WS_E2EE_SECRET:
        return bool(ENABLE_E2EE), str(E2EE_SECRET or "")
    return bool(_aim_config.ENABLE_E2EE), str(_aim_config.E2EE_SECRET or "")


def _resolve_ws_role_and_prefix(token: str, tokens_store: dict) -> tuple[str, str]:
    token_data = tokens_store.get(token)
    if token_data is None and tokens_store is not main.VALID_API_TOKENS:
        token_data = main.VALID_API_TOKENS.get(token)
    if token_data is None:
        return ("anonymous", "")
    if isinstance(token_data, (int, float)):
        return ("admin", "")
    return (str(token_data.get("role") or "user"), str(token_data.get("prefix") or ""))


def _is_ws_session_authorized(session_name: str, role: str, prefix: str) -> bool:
    if role == "admin":
        return True
    if not prefix or not session_name:
        return False
    return session_name.startswith(prefix)
from e2ee import encrypt_bytes, encrypt_message, decrypt_message, derive_session_transport_key
from harness_transcript import (
    extract_live_agent_text,
    iter_new_opencode_assistant_texts,
    opencode_max_part_ts,
)
from sandbox_smtp import (
    bwrap_smtp_setenv,
    bwrap_smtp_setenv_args,
    get_gateway_signing_secret,
    redact_bwrap_cmd,
    smtp_configured,
)
from dashboard_jwt import verify_dashboard_jwt
from feature_flags import is_hosted_modules_enabled
from opencode_providers import (
    _SAFE_CLI_MODEL_RE,
    map_opencode_cli_model,
    opencode_env_pairs,
    resolve_opencode_auth,
    write_opencode_auth_json,
    write_opencode_user_config,
)
from opencode_skills import (
    ainspect_tmux_pane_context,
    build_opencode_bwrap_skill_bind_args,
    build_opencode_bwrap_skill_binds,
    translate_opencode_skill_slash,
)
import logging

router = APIRouter()
logger = logging.getLogger("aim-connect")

ALLOWED_PUBLIC_HARNESSES = frozenset({
    "opencode",
    "grok",
    "admin-cli",
    "chat",
    "google-ai",
    "google-news",
    "google-web",
})
ALLOWED_GROK_THINKING = frozenset({"low", "medium", "high"})

_ONESHOT_ENV_EXEC_SNIPPET = (
    "import json,os,sys; p=sys.argv[1]; "
    "f=open(p,'r',encoding='utf-8'); e=json.load(f); f.close(); "
    "os.unlink(p); os.environ.update(e); os.execv(sys.argv[2], sys.argv[2:])"
)


def is_admin_cli_email_allowed(email: str) -> bool:
    """Server-side operator email allowlist for 'admin-cli' sandbox seats (#347)."""
    norm = (email or "").strip().lower()
    if not norm:
        return False
    raw = (os.environ.get("AIM_ADMIN_CLI_EMAILS") or "").strip()
    if not raw:
        return False
    allowed = {item.strip().lower() for item in raw.split(",") if item.strip()}
    return norm in allowed


def _write_oneshot_seat_env_file(agent_brain_dir: str, env_vars: dict[str, str]) -> str:
    """Write secret API keys to a 0600 one-shot file inside agent_brain_dir so they never appear in argv/ps (#347)."""
    filtered = {str(k): str(v) for k, v in (env_vars or {}).items() if k and v}
    if not filtered:
        return ""
    os.makedirs(agent_brain_dir, exist_ok=True)
    path = os.path.join(agent_brain_dir, f".seat_env_{uuid.uuid4().hex[:12]}.json")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(filtered, fh)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return path


def _wrap_cli_with_oneshot_env(sandbox_env_file: str, cli_argv: list[str]) -> list[str]:
    if not sandbox_env_file:
        return list(cli_argv)
    return ["/usr/bin/python3", "-c", _ONESHOT_ENV_EXEC_SNIPPET, sandbox_env_file, *cli_argv]


def _scoped_local_ro_binds(home_dir: str) -> list[str]:
    """Mount only safe read-only runtime subdirs under ~/.local without exposing ~/.local/share/opencode/auth.json (#347)."""
    args: list[str] = [
        "--dir", f"{home_dir}/.local",
        "--dir", f"{home_dir}/.local/share",
    ]
    for rel in (".local/bin", ".local/lib", ".local/pipx", ".local/share/aim-voices"):
        src = os.path.join(home_dir, rel)
        if os.path.exists(src):
            args.extend(["--ro-bind-try", src, src])
    return args


def _scoped_gemini_ro_binds(home_dir: str) -> list[str]:
    """Mount an empty ~/.gemini directory and bind only required runtime binaries/configs (#797 P0-05)."""
    return [
        "--dir", f"{home_dir}/.gemini",
        "--dir", f"{home_dir}/.gemini/antigravity-cli",
        "--ro-bind-try", f"{home_dir}/.gemini/antigravity-cli/bin", f"{home_dir}/.gemini/antigravity-cli/bin",
        "--ro-bind-try", f"{home_dir}/.gemini/antigravity-cli/builtin", f"{home_dir}/.gemini/antigravity-cli/builtin",
        "--ro-bind-try", f"{home_dir}/.gemini/trustedFolders.json", f"{home_dir}/.gemini/trustedFolders.json",
    ]


def build_public_sandbox_bwrap_argv(
    *,
    harness: str,
    home_dir: str,
    workspace_dir: str,
    shared_data_dir: str,
    agent_brain_dir: str,
    agent_conv_dir: str,
    smtp_setenv_args: list[str],
    api_key: str = "",
    gemini_model: str | None = None,
    opencode_provider: str = "google",
    opencode_cli_model: str | None = None,
    opencode_variant: str | None = None,
    grok_thinking: str | None = None,
) -> list[str]:
    """Construct explicit shell-free bwrap argv list for Mode B subscriber sandboxes (#347, #797 P0-05)."""
    import glob as _glob

    from feature_flags import is_bwrap_unshare_net_enabled

    clean_harness = (harness or "opencode").strip().lower()
    if clean_harness not in ALLOWED_PUBLIC_HARNESSES:
        raise ValueError(f"Unsupported public harness: {clean_harness!r}")

    net_flags = ["--unshare-net"] if is_bwrap_unshare_net_enabled() else []
    # Mask /tmp, HOME_DIR, AIM_CONNECT_ROOT, AUTH_STATE_DIR, and AGENT_WORKSPACES_DIR
    # (even on /opt, /srv, or /var non-$HOME installs) ordered shallow-to-deep (#374 / #797 P0-05).
    raw_tmpfs_targets: list[str] = ["/tmp", os.path.abspath(home_dir)]
    for extra_mask in (AIM_CONNECT_ROOT, getattr(main, "AUTH_STATE_DIR", ""), AGENT_WORKSPACES_DIR):
        if extra_mask:
            mask_abs = os.path.abspath(str(extra_mask))
            if mask_abs != "/":
                raw_tmpfs_targets.append(mask_abs)
    ws_abs = os.path.abspath(workspace_dir)
    if os.path.basename(ws_abs).startswith("agent-"):
        ws_parent = os.path.dirname(ws_abs)
        if ws_parent and ws_parent != "/":
            raw_tmpfs_targets.append(ws_parent)
    ordered_tmpfs = sorted(dict.fromkeys(raw_tmpfs_targets), key=lambda p: (p.count("/"), len(p)))
    tmpfs_args: list[str] = []
    for t_dir in ordered_tmpfs:
        tmpfs_args.extend(["--tmpfs", t_dir])

    base_bwrap: list[str] = [
        "bwrap",
        "--unshare-pid",
        "--die-with-parent",
        *net_flags,
        "--ro-bind", "/", "/",
        "--dev", "/dev",
        "--proc", "/proc",
        *tmpfs_args,
        "--setenv", "AIM_VESSEL_CLI", clean_harness,
        *smtp_setenv_args,
    ]

    secret_env: dict[str, str] = {}
    extra_mounts: list[str] = []
    cli_argv: list[str] = []

    if clean_harness == "opencode":
        cli_model = opencode_cli_model or map_opencode_cli_model(opencode_provider, gemini_model)
        if cli_model and not _SAFE_CLI_MODEL_RE.fullmatch(cli_model):
            cli_model = map_opencode_cli_model(opencode_provider, None)
        oc_data_dir = os.path.join(workspace_dir, "opencode_data")
        oc_cfg_dir = os.path.join(oc_data_dir, "joshua_config")
        oc_state_dir = os.path.join(oc_data_dir, "joshua_state")
        os.makedirs(oc_state_dir, exist_ok=True)
        write_opencode_user_config(oc_cfg_dir, cli_model, opencode_variant)
        write_opencode_auth_json(oc_data_dir, opencode_provider, api_key or "")
        for env_k, env_v in opencode_env_pairs(opencode_provider, api_key or ""):
            secret_env[env_k] = env_v

        extra_mounts.extend([
            "--dir", f"{home_dir}/.config",
            "--bind", oc_cfg_dir, f"{home_dir}/.config/opencode",
            *build_opencode_bwrap_skill_bind_args(home_dir, oc_cfg_dir),
            *_scoped_local_ro_binds(home_dir),
            "--dir", f"{home_dir}/.local/state",
            "--bind", oc_state_dir, f"{home_dir}/.local/state/opencode",
            *_scoped_gemini_ro_binds(home_dir),
            "--ro-bind-try", f"{home_dir}/.opencode", f"{home_dir}/.opencode",
            "--bind", oc_data_dir, f"{home_dir}/.local/share/opencode",
            "--bind", workspace_dir, workspace_dir,
            "--ro-bind", shared_data_dir, f"{workspace_dir}/shared_database",
            "--bind", agent_brain_dir, f"{home_dir}/.gemini/antigravity-cli/brain",
            "--bind", agent_conv_dir, f"{home_dir}/.gemini/antigravity-cli/conversations",
            "--bind", f"{agent_brain_dir}/.system_generated/logs", f"{home_dir}/.gemini/antigravity-cli/log",
            "--bind", f"{agent_brain_dir}/.system_generated/crashes", f"{home_dir}/.gemini/antigravity-cli/crashes",
            "--bind", f"{agent_brain_dir}/.system_generated/implicit", f"{home_dir}/.gemini/antigravity-cli/implicit",
            "--bind", f"{agent_brain_dir}/summary_store.db", f"{home_dir}/.gemini/antigravity-cli/summary_store.db",
            "--bind", f"{agent_brain_dir}/antigravity-oauth-token", f"{home_dir}/.gemini/antigravity-cli/antigravity-oauth-token",
            "--bind", f"{agent_brain_dir}/antigravity-oauth-token", f"{home_dir}/.opencode/opencode-oauth-token",
        ])
        cli_argv = [f"{home_dir}/.opencode/bin/opencode", "--auto"]
        if cli_model:
            cli_argv.extend(["--model", cli_model])

    elif clean_harness == "grok":
        cli_argv = [f"{home_dir}/.grok/bin/grok", "--always-approve", "--disallowed-tools", "ask_question"]
        if gemini_model:
            grok_models = {
                "grok-4.6": "grok-4.6",
                "grok-4.5": "grok-4.6",
                "grok-4.3": "grok-4.3",
                "grok-beta": "grok-beta",
            }
            mapped = grok_models.get(gemini_model.strip())
            if mapped:
                cli_argv.extend(["--model", mapped])
        clean_thinking = (grok_thinking or "").strip().lower()
        if clean_thinking in ALLOWED_GROK_THINKING:
            cli_argv.extend(["--reasoning-effort", clean_thinking])
        if api_key:
            secret_env["XAI_API_KEY"] = api_key

        extra_mounts.extend([
            *_scoped_local_ro_binds(home_dir),
            "--bind", f"{workspace_dir}/grok_data", f"{home_dir}/.grok",
            "--ro-bind-try", f"{home_dir}/.grok/bin", f"{home_dir}/.grok/bin",
            "--ro-bind-try", f"{home_dir}/.grok/downloads", f"{home_dir}/.grok/downloads",
            "--bind", workspace_dir, workspace_dir,
            "--ro-bind", shared_data_dir, f"{workspace_dir}/shared_database",
        ])

    else:
        # admin-cli (operator allowlisted) or other AGY-backed harnesses
        has_conv_db = bool(_glob.glob(os.path.join(agent_conv_dir, "*.db")))
        cli_argv = [f"{home_dir}/.local/bin/agy"]
        if clean_harness == "admin-cli":
            cli_argv.append("--dangerously-skip-permissions")
        if has_conv_db:
            cli_argv.append("-c")
        cli_argv.extend(["--log-file", "/dev/null"])

        if gemini_model:
            agy_models = {
                "gemini-3.5-flash-lite": "gemini-3.8-flash-low",
                "gemini-3.5-flash": "gemini-3.8-flash-medium",
                "gemini-3.1-pro": "gemini-4-argon-high",
                "gemini-3.8-flash-low": "gemini-3.8-flash-low",
                "gemini-3.8-flash-medium": "gemini-3.8-flash-medium",
                "gemini-3.8-flash-high": "gemini-3.8-flash-high",
                "gemini-4-argon-low": "gemini-4-argon-low",
                "gemini-4-argon-medium": "gemini-4-argon-medium",
                "gemini-4-argon-high": "gemini-4-argon-high",
            }
            mapped_agy = agy_models.get(gemini_model.strip())
            if mapped_agy:
                cli_argv.extend(["--model", mapped_agy])

        if api_key:
            secret_env["GEMINI_API_KEY"] = api_key
            if clean_harness == "admin-cli":
                secret_env["GOOGLE_GENERATIVE_AI_API_KEY"] = api_key

        extra_mounts.extend([
            *_scoped_local_ro_binds(home_dir),
            *_scoped_gemini_ro_binds(home_dir),
            "--bind", workspace_dir, workspace_dir,
            "--ro-bind", shared_data_dir, f"{workspace_dir}/shared_database",
            "--bind", agent_brain_dir, f"{home_dir}/.gemini/antigravity-cli/brain",
            "--bind", agent_conv_dir, f"{home_dir}/.gemini/antigravity-cli/conversations",
            "--bind", f"{agent_brain_dir}/.system_generated/logs", f"{home_dir}/.gemini/antigravity-cli/log",
            "--bind", f"{agent_brain_dir}/.system_generated/crashes", f"{home_dir}/.gemini/antigravity-cli/crashes",
            "--bind", f"{agent_brain_dir}/.system_generated/implicit", f"{home_dir}/.gemini/antigravity-cli/implicit",
            "--bind", f"{agent_brain_dir}/summary_store.db", f"{home_dir}/.gemini/antigravity-cli/summary_store.db",
        ])
        if clean_harness != "admin-cli":
            extra_mounts.extend([
                "--bind",
                f"{agent_brain_dir}/antigravity-oauth-token",
                f"{home_dir}/.gemini/antigravity-cli/antigravity-oauth-token",
            ])

    ws_env_path = os.path.join(workspace_dir, ".env")
    if os.path.isfile(ws_env_path):
        extra_mounts.extend(["--ro-bind", ws_env_path, ws_env_path])

    host_env_file = _write_oneshot_seat_env_file(agent_brain_dir, secret_env)
    sandbox_env_file = (
        f"{home_dir}/.gemini/antigravity-cli/brain/{os.path.basename(host_env_file)}"
        if host_env_file and clean_harness != "grok"
        else host_env_file
    )
    if host_env_file and clean_harness == "grok":
        # agent_brain_dir is inside workspace_dir which is bound 1:1 in grok
        sandbox_env_file = host_env_file

    wrapped_cli = _wrap_cli_with_oneshot_env(sandbox_env_file, cli_argv)
    return [*base_bwrap, *extra_mounts, "--chdir", workspace_dir, "--", *wrapped_cli]
# Boot matches the existing trust-folder wait; settle matches the admin
# PTY is_new_session pause. Do not emit auth_success before both finish.
# Public ingest must not paste until the CLI can accept it (#191).
PUBLIC_HARNESS_BOOT_S = 5
PUBLIC_HARNESS_SETTLE_S = 4
ADMIN_KEEPALIVE_INTERVAL_S = 20.0
PTY_READ_CHUNK_BYTES = 16384
PTY_MAX_COALESCED_BYTES = 65536
PTY_COALESCE_WINDOW_S = 0.008

# Track active Plane A PTY children by (api_token, client_id) so same-tab reconnects
# immediately evict and reap their stale zombie tmux client without affecting other tabs (#244).
_ACTIVE_ADMIN_PTY_CLIENTS: dict[tuple[str, str], dict] = {}


def _cleanup_admin_pty_entry(entry: dict) -> None:
    """Idempotently signal eviction, close PTY master fd once, and reap child tmux client (#244)."""
    if not entry or entry.get("cleaned_up"):
        return
    entry["cleaned_up"] = True
    ev = entry.get("evict_event")
    if ev is not None:
        ev.set()
    try:
        os.close(entry["fd"])
    except Exception:
        pass
    try:
        os.kill(entry["pid"], signal.SIGKILL)
        os.waitpid(entry["pid"], 0)
    except Exception:
        pass


# Dedicated PTY reader executor isolated from loop._default_executor so HTTP polling
# or subprocess calls can never starve live WebSocket terminal output (#429).
_PTY_READ_EXECUTOR = concurrent.futures.ThreadPoolExecutor(
    max_workers=max(16, int(os.environ.get("AIM_PTY_READ_WORKERS", "64") or 64)),
    thread_name_prefix="aim-pty-read",
)


def _read_pty_coalesced(
    fd: int,
    chunk_bytes: int = PTY_READ_CHUNK_BYTES,
    max_bytes: int = PTY_MAX_COALESCED_BYTES,
    coalesce_s: float = PTY_COALESCE_WINDOW_S,
) -> bytes:
    """Read and coalesce PTY output bursts while keeping interactive echoes instant (#245).

    - Small echoes (<512B) with no follow-up bytes queued return immediately (0ms delay).
    - Full-screen TUI redraws / scroll bursts coalesce up to `coalesce_s` (8ms) and `max_bytes` (64KB).
    """
    try:
        first = os.read(fd, chunk_bytes)
    except OSError as e:
        if e.errno in (errno.EIO, errno.EBADF):
            return b""
        raise
    if not first:
        return b""

    if len(first) < 512:
        try:
            rlist, _, _ = select.select([fd], [], [], 0.0)
        except (OSError, ValueError):
            return first
        if not rlist:
            return first

    chunks = [first]
    total = len(first)
    deadline = time.monotonic() + coalesce_s
    while total < max_bytes:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            rlist, _, _ = select.select([fd], [], [], min(0.002, remaining))
        except (OSError, ValueError):
            break
        if not rlist:
            break
        try:
            more = os.read(fd, min(chunk_bytes, max_bytes - total))
        except OSError as e:
            if e.errno in (errno.EIO, errno.EBADF):
                break
            raise
        if not more:
            break
        chunks.append(more)
        total += len(more)

    return b"".join(chunks) if len(chunks) > 1 else first

def resolve_workspace_id_for_email(email: str) -> str:
    """Map login email → agent_workspaces/agent-{id}/ (#184, #797 P1-21 Pt 1).

    Rejects decommissioned `legacy_emails` and inactive operators before falling back.
    """
    from subscriber_billing_guard import resolve_operator_seat_context

    _, is_inactive_or_legacy = resolve_operator_seat_context(email)
    if is_inactive_or_legacy:
        raise HTTPException(status_code=403, detail="This operator seat has been deactivated or replaced.")

    aim_ld_scripts = os.environ.get(
        "AIM_LD_SCRIPTS",
        os.path.join(os.path.dirname(AIM_CONNECT_ROOT), "aim-ld", "scripts"),
    )
    if os.path.isdir(aim_ld_scripts):
        try:
            if aim_ld_scripts not in sys.path:
                sys.path.insert(0, aim_ld_scripts)
            from core.identity import resolve_workspace_id_for_email as _resolve

            return _resolve(email)
        except Exception as e:
            logger.warning(f"operator registry resolve failed for {email!r}: {e}; using sanitize fallback")
    return re.sub(r"[^a-zA-Z0-9]", "_", (email or "").strip().lower())


def build_admin_initial_command(
    client_harness: str,
    home_dir: str = HOME_DIR,
    which_fn=None,
) -> str | None:
    """Return initial command to send to a newly created admin tmux session, or None (#205)."""
    import shutil as _shutil

    custom_cmd = os.environ.get("AIM_ADMIN_DEFAULT_CMD", "").strip()
    if custom_cmd:
        return custom_cmd
    checker = which_fn or _shutil.which
    if checker("agy") or os.path.isfile(os.path.join(home_dir, ".local", "bin", "agy")):
        return f"export AIM_VESSEL_CLI={client_harness} && agy --log-file /dev/null"
    return None


def legacy_sanitize_email(email: str) -> str:
    """Pre-#184 path form used by the dashboard for agent IDs (email slug)."""
    return re.sub(r"[^a-zA-Z0-9]", "_", (email or "").strip().lower())


async def ws_send_app_text(
    websocket: WebSocket, text: str, e2ee_secret: str | None = None
) -> bool:
    """Send application text (optionally E2EE). Returns False if the socket is dead."""
    eff_enable, eff_secret = _get_plane_a_e2ee()
    active_secret = eff_secret if e2ee_secret is None else e2ee_secret
    frame_ver = "v2" if e2ee_secret is None else "v1"
    try:
        if eff_enable and active_secret:
            await websocket.send_bytes(encrypt_bytes(text.encode("utf-8"), active_secret, version=frame_ver))
        else:
            await websocket.send_text(text)
        return True
    except Exception as e:
        logger.warning(f"ws_send_app_text failed: {e}")
        return False


async def ws_send_control_json(
    websocket: WebSocket, payload: dict, e2ee_secret: str | None = None
) -> bool:
    """Send JSON control message (e.g. pong, error) as a text WebSocket frame (#244, #352)."""
    eff_enable, eff_secret = _get_plane_a_e2ee()
    active_secret = eff_secret if e2ee_secret is None else e2ee_secret
    frame_ver = "v2" if e2ee_secret is None else "v1"
    raw = json.dumps(payload, separators=(",", ":"))
    try:
        if eff_enable and active_secret:
            await websocket.send_text(encrypt_message(raw, active_secret, version=frame_ver))
        else:
            await websocket.send_text(raw)
        return True
    except Exception as e:
        logger.debug(f"ws_send_control_json failed: {e}")
        return False

async def ws_drain_client_or_sleep(
    websocket: WebSocket, timeout: float = 2.0, e2ee_secret: str | None = None
):
    """Await inbound client frame up to timeout so pings are drained during long waits."""
    eff_enable, eff_secret = _get_plane_a_e2ee()
    active_secret = eff_secret if e2ee_secret is None else e2ee_secret
    try:
        message = await asyncio.wait_for(websocket.receive_text(), timeout=timeout)
    except asyncio.TimeoutError:
        return None
    try:
        if eff_enable and active_secret and not str(message).strip().startswith("{"):
            message = decrypt_message(message, active_secret)
        data = json.loads(message)
        if isinstance(data, dict) and data.get("type") == "ping":
            return None
        return data if isinstance(data, dict) else None
    except WebSocketDisconnect:
        raise
    except Exception:
        return None


def set_pty_size(fd: int, rows: int, cols: int) -> None:
    """Resizes the underlying pseudo-terminal using an ioctl syscall."""
    winsize = struct.pack("HHHH", rows, cols, 0, 0)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, winsize)


_SINGLE_SLASH_CMD_RE = re.compile(r"^/[A-Za-z0-9_.:-]+$")
_AMAIL_AGENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")


def resolve_amail_mailbox_dir(explicit_dir: str | None = None) -> str:
    """Resolve the A-Mail Maildir root ($AIM_MAILBOX_DIR or ~/.aim/mailbox) (#319)."""
    if explicit_dir and str(explicit_dir).strip():
        return os.path.abspath(os.path.expanduser(str(explicit_dir).strip()))
    env_dir = os.environ.get("AIM_MAILBOX_DIR", "").strip()
    if env_dir:
        return os.path.abspath(os.path.expanduser(env_dir))
    return os.path.abspath(os.path.join(HOME_DIR, ".aim", "mailbox"))


def resolve_amail_binary(explicit_bin: str | None = None) -> str | None:
    """Locate the installed `amail` / `aim-mail` CLI binary, or None if unavailable (#319)."""
    import shutil as _shutil

    override = (explicit_bin or os.environ.get("AIM_MAIL_BIN", "")).strip()
    if override:
        expanded = os.path.expanduser(override)
        return expanded if (os.path.isfile(expanded) and os.access(expanded, os.X_OK)) else None

    for name in ("amail", "aim-mail"):
        found = _shutil.which(name)
        if found:
            return found
        local_cand = os.path.join(HOME_DIR, ".local", "bin", name)
        if os.path.isfile(local_cand) and os.access(local_cand, os.X_OK):
            return local_cand
    return None


async def execute_amail_submit(
    session_name: str,
    msg_text: str,
    *,
    sender: str | None = None,
    reply_to: str | None = None,
    subject: str | None = None,
    is_new_session: bool = False,
    mailbox_dir: str | None = None,
    amail_bin: str | None = None,
) -> bool:
    """Dispatch a submit message via A-Mail (`amail` --driver tmux, Enter-only, zero Escape) (#319).

    Falls back to exact `=session:` bracketed paste + Enter-only when `amail` is not installed
    on standalone open-source installations.
    """
    clean_sess = (session_name or "").strip().lstrip("=").rstrip(":")
    clean_text = (msg_text or "").strip()
    if not clean_sess or not clean_text or not _AMAIL_AGENT_ID_RE.match(clean_sess):
        return False

    if is_new_session:
        await asyncio.sleep(4)

    raw_sender = (sender or "aim-connect").strip().lstrip("@")
    from_agent = raw_sender.lower() if _AMAIL_AGENT_ID_RE.match(raw_sender) else "aim-connect"
    raw_reply = (reply_to or from_agent).strip().lstrip("@")
    reply_to_agent = raw_reply.lower() if _AMAIL_AGENT_ID_RE.match(raw_reply) else from_agent
    subj = (subject or "Operator WebSocket Dispatch").strip()[:140]

    bin_path = resolve_amail_binary(amail_bin)
    if not bin_path:
        return await execute_bracketed_paste(f"={clean_sess}:", clean_text, submit_enter=True)

    mb_dir = resolve_amail_mailbox_dir(mailbox_dir)
    target_agent = clean_sess.lower()
    agents_file = os.path.join(mb_dir, "agents.json")
    registered_agents: dict = {}
    if os.path.isfile(agents_file):
        try:
            with open(agents_file, "r", encoding="utf-8") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, dict):
                registered_agents = loaded
        except (OSError, ValueError):
            registered_agents = {}

    if target_agent not in registered_agents:
        reg_proc = await asyncio.create_subprocess_exec(
            bin_path,
            "--mailbox-dir",
            mb_dir,
            "register",
            target_agent,
            "--driver",
            "tmux",
            "--tmux-session",
            clean_sess,
            "--json",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await reg_proc.communicate()

    send_proc = await asyncio.create_subprocess_exec(
        bin_path,
        "--mailbox-dir",
        mb_dir,
        "send",
        "--from",
        from_agent,
        "--to",
        target_agent,
        "--reply-to",
        reply_to_agent,
        "--subject",
        subj,
        "--body",
        clean_text,
        "--operator-approved",
        "--wake",
        "--allow-deferred",
        "--json",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, send_err = await send_proc.communicate()
    if send_proc.returncode != 0:
        logger.warning(
            f"A-Mail send failed for {target_agent} (rc={send_proc.returncode}): "
            f"{(send_err or b'').decode('utf-8', errors='replace').strip()}"
        )
        return False
    return True


def is_single_slash_command(text: str) -> bool:
    """Return True for single-token /slash commands or skills (no arguments)."""
    return bool(_SINGLE_SLASH_CMD_RE.match((text or "").strip()))


_PANE_BOX_PREFIX_CHARS = "┃│║|"
_PANE_PROMPT_PREFIX_CHARS = ">›❯$#"
_PANE_TRAILING_GLYPHS = " \t┃│║|█▌▍▎▏▋▊▉▐▔▁▂▃▄▅▆▇░▒▓"
_PANE_PASTE_PLACEHOLDER_RE = re.compile(r"\s*\[Pasted[^\]]*\]\s*$")
_PANE_HORIZONTAL_RULE_RE = re.compile(r"^[\s─━═_—\-]{12,}$")
_AT_MENTION_RE = re.compile(r'(?:^|\s)@(?:"([^"\r\n]+)"|(\S+))')


def _extract_at_mention_targets(text: str) -> list[str]:
    targets: list[str] = []
    for match in _AT_MENTION_RE.finditer(text or ""):
        tok = (match.group(1) or match.group(2) or "").strip()
        if tok:
            targets.append(tok)
    return targets


def prompt_has_at_mention(text: str) -> bool:
    """Return True when a prompt contains an @file / @image mention that may trigger CLI autocomplete (#418)."""
    return bool(_extract_at_mention_targets(text))


def _extract_active_composer_lines(pane_text: str) -> list[str]:
    """Isolate lines inside the active bottom CLI composer box (preventing false positives from history above) (#418)."""
    lines = [ln for ln in (pane_text or "").splitlines() if ln.strip()]
    if not lines:
        return []
    tail = lines[-24:]

    rule_indices = [idx for idx, ln in enumerate(tail) if _PANE_HORIZONTAL_RULE_RE.match(ln)]
    if len(rule_indices) >= 2 and rule_indices[-1] >= len(tail) - 5:
        box_slice = tail[rule_indices[-2] + 1 : rule_indices[-1]]
        cleaned_box: list[str] = []
        for ln in box_slice:
            content = _clean_pane_composer_content(ln)
            if content:
                cleaned_box.append(content)
        return cleaned_box

    composer_contents: list[str] = []
    for ln in tail[-12:]:
        if not _is_composer_prefixed_line(ln):
            continue
        content = _clean_pane_composer_content(ln)
        if content:
            composer_contents.append(content)
    return composer_contents


def _strip_pane_line_prefix(line: str) -> str:
    s = (line or "").strip()
    strip_chars = " \t" + _PANE_BOX_PREFIX_CHARS + _PANE_PROMPT_PREFIX_CHARS
    prev = None
    while prev != s:
        prev = s
        s = s.lstrip(strip_chars)
    return s


def _clean_pane_composer_content(line: str) -> str:
    return _strip_pane_line_prefix(line).rstrip(_PANE_TRAILING_GLYPHS)


def _is_composer_prefixed_line(line: str) -> bool:
    raw = (line or "").lstrip()
    return bool(raw) and raw[0] in (_PANE_BOX_PREFIX_CHARS + _PANE_PROMPT_PREFIX_CHARS)


def _matches_unsubmitted_slash(content: str, cmd: str) -> bool:
    if content == cmd:
        return True
    without_placeholder = _PANE_PASTE_PLACEHOLDER_RE.sub("", content).rstrip()
    return without_placeholder == cmd


def pane_still_holds_slash_command(pane_text: str, slash_cmd: str) -> bool:
    """Return True if the CLI prompt still holds the unsubmitted /slash command after Enter 1 (#288, #386)."""
    clean_cmd = (slash_cmd or "").strip()
    if not clean_cmd:
        return False
    lines = [ln.rstrip() for ln in (pane_text or "").splitlines() if ln.strip()]
    tail = lines[-8:]
    for ln in tail:
        if _matches_unsubmitted_slash(_clean_pane_composer_content(ln), clean_cmd):
            return True
    return False


def pane_still_holds_prompt(pane_text: str, sent_text: str) -> bool:
    """Return True if the pasted command, skill prompt, or @-mention prompt still sits unsubmitted (#386, #418)."""
    clean = (sent_text or "").strip()
    if not clean:
        return False
    if is_single_slash_command(clean):
        return pane_still_holds_slash_command(pane_text, clean)

    composer_contents = _extract_active_composer_lines(pane_text)
    if not composer_contents:
        return False

    joined = " ".join(" ".join(composer_contents).split())
    target = " ".join(clean.split())
    if target in joined:
        return True
    prefix_len = min(len(target), 32)
    if prefix_len >= 12 and target[:prefix_len] in joined:
        return True
    if len(clean) > 40 and re.search(r"\[Pasted[^\]]*\]", joined):
        return True

    for tok in _extract_at_mention_targets(clean):
        if f"@{tok}" in joined:
            return True
        base = os.path.basename(tok.rstrip("/"))
        if base and (f"@[{base}]" in joined or f"@{base}" in joined or base in joined):
            return True

    return False


def read_jsonl_lines_from_offset(file_path: str, start_offset: int) -> tuple[int, list[str]]:
    """Read complete newline-terminated UTF-8 lines in binary mode, advancing exact byte offsets (#355)."""
    try:
        file_size = os.path.getsize(file_path)
    except OSError:
        return start_offset, []
    offset = 0 if start_offset < 0 or start_offset > file_size else start_offset
    lines: list[str] = []
    try:
        with open(file_path, "rb") as f:
            f.seek(offset)
            while True:
                raw_line = f.readline()
                if not raw_line or not raw_line.endswith(b"\n"):
                    break
                offset += len(raw_line)
                lines.append(raw_line.decode("utf-8", errors="replace"))
    except OSError:
        return offset, lines
    return offset, lines


async def execute_bracketed_paste(
    session_name: str,
    paste_text: str,
    *,
    submit_enter: bool = False,
    settle_s: float = 0.25,
) -> bool:
    """Load text into an isolated named tmux buffer (-b) via stdin and paste with -p -r -d (#288, #355)."""
    normalized = (paste_text or "").replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")
    if not normalized or not session_name:
        return False

    if not submit_enter:
        proc_exit_mode = await asyncio.create_subprocess_exec(
            "tmux",
            "copy-mode",
            "-q",
            "-t",
            session_name,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await proc_exit_mode.wait()

        buf_name = f"aim_ws_{uuid.uuid4().hex[:10]}"
        proc1 = await asyncio.create_subprocess_exec(
            "tmux",
            "load-buffer",
            "-b",
            buf_name,
            "-",
            stdin=asyncio.subprocess.PIPE,
        )
        await proc1.communicate(input=normalized.encode("utf-8"))
        if proc1.returncode != 0:
            return False
        proc2 = await asyncio.create_subprocess_exec(
            "tmux",
            "paste-buffer",
            "-p",
            "-r",
            "-d",
            "-b",
            buf_name,
            "-t",
            session_name,
        )
        await proc2.wait()
        return proc2.returncode == 0

    translated_skill_prompt = False
    if normalized.startswith("/"):
        det_vessel, pane_cwd, proc_start_ts = await ainspect_tmux_pane_context(session_name)
        if det_vessel == "opencode":
            original = normalized
            normalized = translate_opencode_skill_slash(
                normalized,
                vessel="opencode",
                home_dir=HOME_DIR,
                cwd_path=pane_cwd,
                proc_start_ts=proc_start_ts,
            )
            translated_skill_prompt = normalized != original and not is_single_slash_command(normalized)

    # Exit tmux copy-mode/view-mode if active so Enter submits to the CLI instead of dismissing copy-mode (#418)
    proc_exit_mode = await asyncio.create_subprocess_exec(
        "tmux",
        "copy-mode",
        "-q",
        "-t",
        session_name,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    await proc_exit_mode.wait()

    buf_name = f"aim_ws_{uuid.uuid4().hex[:10]}"
    proc1 = await asyncio.create_subprocess_exec(
        "tmux",
        "load-buffer",
        "-b",
        buf_name,
        "-",
        stdin=asyncio.subprocess.PIPE,
    )
    await proc1.communicate(input=normalized.encode("utf-8"))
    if proc1.returncode != 0:
        return False

    proc2 = await asyncio.create_subprocess_exec(
        "tmux",
        "paste-buffer",
        "-p",
        "-r",
        "-d",
        "-b",
        buf_name,
        "-t",
        session_name,
    )
    await proc2.wait()
    if proc2.returncode != 0:
        return False

    await asyncio.sleep(settle_s)
    proc_enter = await asyncio.create_subprocess_exec(
        "tmux",
        "send-keys",
        "-t",
        session_name,
        "Enter",
    )
    await proc_enter.wait()
    if proc_enter.returncode != 0:
        return False

    if is_single_slash_command(normalized) or translated_skill_prompt or prompt_has_at_mention(normalized):
        await asyncio.sleep(0.18)
        proc_cap = await asyncio.create_subprocess_exec(
            "tmux",
            "capture-pane",
            "-t",
            session_name,
            "-S",
            "-24",
            "-p",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        cap_out, _ = await proc_cap.communicate()
        if proc_cap.returncode == 0 and pane_still_holds_prompt(
            (cap_out or b"").decode("utf-8", errors="replace"),
            normalized,
        ):
            proc_enter2 = await asyncio.create_subprocess_exec(
                "tmux",
                "send-keys",
                "-t",
                session_name,
                "Enter",
            )
            await proc_enter2.wait()

    return True


async def _run_tmux_cmd(*tmux_args: str) -> tuple[int, str, str]:
    """Run a short tmux query/control command asynchronously without blocking Uvicorn (#243)."""
    proc = await asyncio.create_subprocess_exec(
        "tmux",
        *tmux_args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout_b, stderr_b = await proc.communicate()
    rc = proc.returncode if proc.returncode is not None else 0
    return (
        rc,
        (stdout_b or b"").decode("utf-8", errors="replace"),
        (stderr_b or b"").decode("utf-8", errors="replace"),
    )


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    try:
        await _websocket_endpoint(websocket)
    except Exception as e:
        logger.error("Unhandled error in websocket_endpoint: %s", e, exc_info=True)
        raise
    finally:
        logger.debug("websocket_endpoint exited")

async def _websocket_endpoint(websocket: WebSocket) -> None:
    """
    Primary WebSocket handler for streaming terminal I/O.
    Enforces a strict 10-second API Token authentication window on connection.
    If the client does not send a valid token within 10s, the socket is dropped.
    Spawns a PTY (pseudo-terminal) via os.fork() to bridge the WebSocket 
    into a native tmux session, allowing persistent background execution.
    """
    if not main.is_secure_transport(websocket):
        logger.warning("Rejected plaintext WS connection from %s", websocket.client.host if websocket.client else "")
        await websocket.close(code=1008, reason="HTTPS/WSS required")
        return

    if not main.is_allowed_ws_origin(websocket, allow_hosted_rp=True):
        logger.warning("Rejected WS connection with untrusted Origin: %s", websocket.headers.get("origin"))
        await websocket.close(code=1008, reason="Origin not allowed")
        return

    client_ip = main.resolve_client_ip(websocket)
    eff_allowed = ALLOWED_IPS if ALLOWED_IPS != _INIT_WS_ALLOWED_IPS else main.ALLOWED_IPS
    if not main.is_ip_allowed(client_ip, eff_allowed):
        logger.warning(f"Rejected connection from unauthorized IP: {client_ip}")
        await websocket.close(code=1008, reason="IP not allowed")
        return

    # Rate limiting check
    now = time.time()
    if main.check_auth_lockout(client_ip, now):
        logger.warning(f"Rate limited IP: {client_ip}")
        await websocket.close(code=1008, reason="Too many attempts. Try again later.")
        return

    await websocket.accept()

    # Step 1: Enforce authentication
    authenticated = False
    ws_role = "admin"
    ws_prefix = ""
    target_session_override = None
    requested_admin_session = None
    client_instance_id = ""
    client_gemini_api_key = None
    client_gemini_model = None
    client_grok_thinking = None
    client_harness = "opencode"
    client_byok_fingerprint = ""
    client_opencode_cli_model = None
    client_opencode_provider = "google"
    client_opencode_variant = None
    public_session_e2ee_secret = ""
    jwt_operator_email = ""
    try:
        auth_message = await asyncio.wait_for(websocket.receive_text(), timeout=10.0)
        data = json.loads(auth_message)
        if data.get("type") == "auth":
            token = data.get("token", "")
            sub_session_id = data.get("sub_session_id")
            client_gemini_api_key = data.get("gemini_api_key")
            client_gemini_model = data.get("gemini_model")
            client_grok_thinking = data.get("grok_thinking")
            client_harness = data.get("harness", "opencode")
            if client_harness == "opencode":
                resolved = resolve_opencode_auth(data)
                client_gemini_api_key = resolved.api_key
                client_gemini_model = resolved.ui_model
                client_opencode_cli_model = resolved.cli_model
                client_opencode_provider = resolved.provider
                client_opencode_variant = resolved.variant
                client_byok_fingerprint = resolved.byok_fingerprint
            else:
                client_byok_fingerprint = client_gemini_api_key or ""
            
            is_stale_hex_session_token = bool(re.fullmatch(r"[0-9a-f]{64}", token or ""))
            if is_token_valid(token, tokens_store=VALID_API_TOKENS):
                ws_role, ws_prefix = _resolve_ws_role_and_prefix(token, VALID_API_TOKENS)
                req_sess = (data.get("session") or "").strip()
                if req_sess and re.match(r"^[a-zA-Z0-9_.-]+$", req_sess):
                    requested_admin_session = req_sess
                elif req_sess:
                    await websocket.close(code=1008, reason="Invalid session name")
                    return
                if ws_role != "admin":
                    if not ws_prefix:
                        logger.warning("Rejected WS connection for role=%s with empty session prefix", ws_role)
                        await websocket.close(code=1008, reason="Access denied for this session")
                        return
                    if requested_admin_session and not _is_ws_session_authorized(
                        requested_admin_session, ws_role, ws_prefix
                    ):
                        logger.warning(
                            "Rejected WS session escalation attempt: role=%s prefix=%s requested=%s",
                            ws_role,
                            ws_prefix,
                            requested_admin_session,
                        )
                        await websocket.close(code=1008, reason="Access denied for this session")
                        return
                authenticated = True
                auth_attempts[client_ip] = (0, None)
                raw_cid = str(data.get("client_id") or "").strip()
                if raw_cid and re.match(r"^[a-zA-Z0-9_.:-]{1,128}$", raw_cid):
                    client_instance_id = raw_cid
                    stale_entry = _ACTIVE_ADMIN_PTY_CLIENTS.pop((token, client_instance_id), None)
                    if stale_entry:
                        logger.info(
                            f"Evicting stale admin PTY pid={stale_entry['pid']} on same-tab reconnect"
                        )
                        _cleanup_admin_pty_entry(stale_entry)
            elif "." in token:
                from feature_flags import ALLOWED_PUBLIC_TUI_PURPOSES, is_public_tui_ws_enabled

                if not is_hosted_modules_enabled() or not is_public_tui_ws_enabled():
                    logger.warning("Rejected gateway JWT on /ws because AIM_ENABLE_PUBLIC_TUI_WS is disabled")
                    await websocket.close(code=4003, reason="Public TUI WebSocket disabled")
                    return
                clean_harness_req = str(client_harness or "opencode").strip().lower()
                if clean_harness_req not in ALLOWED_PUBLIC_HARNESSES:
                    await websocket.close(code=1008, reason="Invalid harness")
                    return
                client_harness = clean_harness_req
                try:
                    payload = verify_dashboard_jwt(token)
                    tok_purpose = str(payload.get("p") or "").strip()
                    if tok_purpose and tok_purpose not in ALLOWED_PUBLIC_TUI_PURPOSES:
                        logger.warning("Rejected non-TUI purpose=%r JWT on /ws", tok_purpose)
                        await websocket.close(code=4003, reason="Token purpose not permitted on TUI WebSocket")
                        return
                    if payload.get("ro") is True or str(payload.get("ro") or "").strip().lower() in ("1", "true", "yes"):
                        await websocket.close(code=4003, reason="Read-only token not permitted on TUI WebSocket")
                        return
                    email = payload["e"]
                    jwt_operator_email = str(email).strip().lower()
                    if (
                        client_harness == "admin-cli"
                        or (sub_session_id and "admin-cli" in str(sub_session_id).lower())
                    ) and not is_admin_cli_email_allowed(jwt_operator_email):
                        logger.warning("Rejected unallowlisted admin-cli WS request for %s", jwt_operator_email)
                        await websocket.close(code=4003, reason="admin-cli harness requires operator allowlist")
                        return
                    from subscriber_billing_guard import aenforce_subscriber_entitlement

                    try:
                        await aenforce_subscriber_entitlement(jwt_operator_email, read_only=False)
                    except HTTPException as billing_exc:
                        reason_txt = str(billing_exc.detail or "Billing entitlement required")[:120]
                        logger.warning("Rejected /ws Mode B JWT for %s: %s", jwt_operator_email, reason_txt)
                        await websocket.close(code=4003, reason=reason_txt)
                        return
                    secret = get_gateway_signing_secret()
                    authenticated = True
                    auth_attempts[client_ip] = (0, None)
                    public_session_e2ee_secret = derive_session_transport_key(token, secret)
                    sanitized_email = resolve_workspace_id_for_email(email)
                    if sub_session_id and re.match(r'^[a-zA-Z0-9_-]+$', sub_session_id):
                        target_session_override = f"agent-{sanitized_email}-{sub_session_id}"
                    else:
                        target_session_override = f"agent-{sanitized_email}-{client_harness}"
                except HTTPException as exc:
                    if exc.detail == "Token Missing Expiry":
                        logger.warning("WS magic-link JWT missing exp")
                    else:
                        logger.debug(f"WS magic-link JWT rejected: {exc.detail}")
            
            if not authenticated and not is_stale_hex_session_token:
                attempts, _ = auth_attempts.get(client_ip, (0, None))
                attempts += 1
                lock = now + LOCKOUT_TIME if attempts >= MAX_AUTH_ATTEMPTS else None
                auth_attempts[client_ip] = (attempts, lock)
                
        if not authenticated:
            await websocket.close(code=1008, reason="Invalid API Token")
            return

        # Public Joshua seats must not unlock on JWT alone (#191).
        # auth_success is emitted after the harness can accept paste.
        is_public_agent = bool(
            target_session_override and str(target_session_override).startswith("agent-")
        )
        if not is_public_agent:
            eff_en, eff_sec = _get_plane_a_e2ee()
            await websocket.send_text(
                json.dumps({"type": "auth_success", "e2ee_enabled": bool(eff_en and eff_sec)})
            )
    except Exception as e:
        logger.error(f"Auth failed: {e}")
        await websocket.close(code=1008, reason="Auth Timeout or Error")
        return

    is_admin_connection = (token in VALID_API_TOKENS) or (token in main.VALID_API_TOKENS)

    if target_session_override and target_session_override.startswith("agent-"):
        # =====================================================================
        # PUBLIC AGENT CONNECTIONS (HEADLESS CHAT API MODE)
        # =====================================================================
        import tempfile
        import shlex
        
        parts = target_session_override.split('-')
        base_agent_name = parts[1] # The sanitized email part
        
        remainder = "-".join(parts[2:]) if len(parts) > 2 else "opencode"
        current_harness = "opencode"
        is_sub_session = False
        sub_id = ""
        
        if remainder in ["opencode", "chat", "google-ai", "google-news", "google-web", "admin-cli"]:
            current_harness = remainder
        else:
            for h in ["opencode", "chat", "google-ai", "google-news", "google-web", "admin-cli"]:
                if remainder.startswith(h + "-"):
                    current_harness = h
                    is_sub_session = True
                    sub_id = remainder[len(h)+1:]
                    break
            if not is_sub_session:
                current_harness = remainder
        
        user_root_dir = f"{AGENT_WORKSPACES_DIR}/agent-{base_agent_name}"
        if not os.path.exists(user_root_dir):
            logger.error(f"User root {user_root_dir} does not exist. Rejecting connection.")
            await websocket.send_text("**System Error:** Your Sovereign Workspace has not been provisioned by the Administrator.")
            await websocket.close()
            return

        shared_data_dir = os.path.join(user_root_dir, "shared_database")
        os.makedirs(shared_data_dir, exist_ok=True)
        
        if is_sub_session:
            # ── UNIFIED FLEET MODEL ──────────────────────────────────────
            # Fleet sub-agents SHARE the primary workspace. They get their
            # own conversation isolation under fleet_sessions/ but access
            # the same shared_database/, AGENTS.md, memory-wiki, etc.
            workspace_dir = user_root_dir  # Same workspace as primary
            fleet_session_dir = os.path.join(user_root_dir, "fleet_sessions", f"{current_harness}-{sub_id}")
            os.makedirs(fleet_session_dir, exist_ok=True)
            
            # Fleet sub-agents use the primary workspace's brain and conversations
            agent_brain_dir = os.path.join(user_root_dir, "brain")
            agent_conv_dir = os.path.join(user_root_dir, "conversations")
        else:
            # ── UNIFIED WORKSPACE (1-per-customer) ───────────────────────
            # No more harness-{harness} subdirs. workspace_dir IS user_root_dir.
            workspace_dir = user_root_dir
            agent_brain_dir = os.path.join(workspace_dir, "brain")
            agent_conv_dir = os.path.join(workspace_dir, "conversations")

        os.makedirs(agent_brain_dir, exist_ok=True)
        os.makedirs(agent_conv_dir, exist_ok=True)
        os.makedirs(os.path.join(workspace_dir, "opencode_data"), exist_ok=True)
        grok_data_dir = os.path.join(workspace_dir, "grok_data")
        os.makedirs(grok_data_dir, exist_ok=True)
        os.makedirs(os.path.join(grok_data_dir, "bin"), exist_ok=True)
        os.makedirs(os.path.join(grok_data_dir, "downloads"), exist_ok=True)
        if not os.path.exists(os.path.join(grok_data_dir, "config.toml")):
            open(os.path.join(grok_data_dir, "config.toml"), 'a').close()
        # Do not create a 0-byte auth.json. Grok treats that stub as "need login"
        # and Joshua never shows the device code (#189).
        os.makedirs(os.path.join(agent_brain_dir, ".system_generated", "logs"), exist_ok=True)
        os.makedirs(os.path.join(agent_brain_dir, ".system_generated", "crashes"), exist_ok=True)
        os.makedirs(os.path.join(agent_brain_dir, ".system_generated", "implicit"), exist_ok=True)
        open(os.path.join(agent_brain_dir, "summary_store.db"), "a").close()
        # CRITICAL SECURITY FIX: Never copy the master OAuth token!
        # Write a dummy valid JSON payload to bypass the agy interactive login prompt when using BYOK API keys
        if client_harness != "admin-cli":
            with open(os.path.join(agent_brain_dir, "antigravity-oauth-token"), "w") as f:
                f.write('{"access_token": "ya29.dummy", "token_type": "Bearer", "refresh_token": "1//dummy", "expiry": "2099-01-01T00:00:00Z"}')
        
        # ── HARNESS SWITCH SAFETY NET ──────────────────────────────────
        # Enforce 1-email-1-session: kill ALL existing sessions for this
        # email before checking/spawning. This prevents ghost sessions
        # from harness switches, browser crashes, or failed DELETE calls.
        # The new session (target_session_override) will be created fresh.
        from routes_sessions import kill_all_user_sessions
        await kill_all_user_sessions(base_agent_name, exclude_session=target_session_override)
        # ──────────────────────────────────────────────────────────────────

        proc = await asyncio.create_subprocess_exec(
            "tmux", "has-session", "-t", target_session_override,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        await proc.wait()
        
        needs_reboot = False
        if proc.returncode == 0:
            pane_proc = await asyncio.create_subprocess_exec(
                "tmux", "list-panes", "-t", target_session_override, "-F", "#{pane_current_command}",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            pane_stdout, _ = await pane_proc.communicate()
            pane_cmd = pane_stdout.decode().strip().splitlines()[0].strip() if pane_stdout else ""
            if pane_cmd in ("bash", "-bash", "sh", "-sh", "zsh", "-zsh"):
                logger.warning(
                    f"Session {target_session_override} has bare shell pane ({pane_cmd!r}); killing zombie session to respawn bwrap."
                )
                kill_proc = await asyncio.create_subprocess_exec(
                    "tmux", "kill-session", "-t", target_session_override,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                await kill_proc.wait()
                needs_reboot = True

        byok_fp_hash = (
            hashlib.sha256(client_byok_fingerprint.encode("utf-8")).hexdigest()
            if client_byok_fingerprint
            else ""
        )
        if proc.returncode == 0 and not needs_reboot and byok_fp_hash:
            env_proc = await asyncio.create_subprocess_exec(
                "tmux", "show-environment", "-t", target_session_override, "BYOK_FP_SHA256",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            stdout, _ = await env_proc.communicate()
            existing_key = stdout.decode().strip()
            if existing_key != f"BYOK_FP_SHA256={byok_fp_hash}":
                logger.info(f"API key changed for {target_session_override}. Killing old session.")
                kill_old = await asyncio.create_subprocess_exec("tmux", "kill-session", "-t", target_session_override)
                await kill_old.wait()
                needs_reboot = True
                
        if proc.returncode != 0 or needs_reboot:
            logger.info(f"Starting TMUX session for {target_session_override}...")
            smtp_setenv_args = bwrap_smtp_setenv_args(
                operator_email=jwt_operator_email,
                workspace_id=base_agent_name,
            )
            if smtp_configured():
                logger.info(
                    "Injecting loopback sandbox email relay token into bwrap (SMTP credentials kept on host)."
                )
            else:
                logger.warning("AIM_SMTP_* / LEADDEED_SMTP_* missing on host — customer agents cannot send mail.")

            bwrap_argv = build_public_sandbox_bwrap_argv(
                harness=client_harness,
                home_dir=HOME_DIR,
                workspace_dir=workspace_dir,
                shared_data_dir=shared_data_dir,
                agent_brain_dir=agent_brain_dir,
                agent_conv_dir=agent_conv_dir,
                smtp_setenv_args=smtp_setenv_args,
                api_key=client_gemini_api_key or "",
                gemini_model=client_gemini_model,
                opencode_provider=client_opencode_provider,
                opencode_cli_model=client_opencode_cli_model,
                opencode_variant=client_opencode_variant,
                grok_thinking=client_grok_thinking,
            )

            bwrap_log_path = os.path.join(BACKEND_DIR, "bwrap_cmd.log")
            os.makedirs(BACKEND_DIR, exist_ok=True)
            log_fd = os.open(bwrap_log_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(log_fd, "w", encoding="utf-8") as f:
                f.write(redact_bwrap_cmd(shlex.join(bwrap_argv), secrets=[client_gemini_api_key or ""]))
            try:
                os.chmod(bwrap_log_path, 0o600)
            except OSError:
                pass

            start_proc = await asyncio.create_subprocess_exec(
                "tmux", "new-session", "-d", "-s", target_session_override, "--", *bwrap_argv,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
            )
            stdout, stderr = await start_proc.communicate()
            if start_proc.returncode != 0:
                logger.error(f"Failed to create TMUX session. stdout: {stdout.decode()} stderr: {stderr.decode()}")
                await websocket.send_text(json.dumps({
                    "type": "ingest_error",
                    "message": "Failed to start the harness session. The CLI is not ready.",
                }))
                await websocket.close(code=1011, reason="Harness spawn failed")
                return
            logger.info(f"TMUX session {target_session_override} created successfully.")
            if byok_fp_hash:
                set_fp = await asyncio.create_subprocess_exec(
                    "tmux", "set-environment", "-t", target_session_override, "BYOK_FP_SHA256", byok_fp_hash,
                )
                await set_fp.wait()

            # Trust-folder splash, then the same settle the admin PTY uses on
            # is_new_session. Only then is paste safe (#191).
            await asyncio.sleep(PUBLIC_HARNESS_BOOT_S)
            boot_enter = await asyncio.create_subprocess_exec(
                "tmux", "send-keys", "-t", target_session_override, "Enter",
            )
            await boot_enter.wait()
            await asyncio.sleep(PUBLIC_HARNESS_SETTLE_S)

        # JWT is already verified. Unlock Joshua only now that tmux can take paste.
        await websocket.send_text(json.dumps({"type": "auth_success"}))

        import watchfiles
            
        async def ingest_task():
            while True:
                try:
                    message = await websocket.receive_text()
                    eff_pub_e2ee, _ = _get_plane_a_e2ee()
                    if eff_pub_e2ee and public_session_e2ee_secret and not message.strip().startswith("{"):
                        try:
                            message = decrypt_message(message, public_session_e2ee_secret)
                        except Exception as dec_err:
                            logger.warning(
                                f"Public E2EE session key mismatch for {target_session_override}: {dec_err}"
                            )
                            await websocket.send_text(json.dumps({
                                "type": "ingest_error",
                                "message": "E2EE session key mismatch — please refresh.",
                            }))
                            continue

                    data = json.loads(message)
                    if data.get("type") in ("input", "submit"):
                        prompt = data["payload"].strip()
                        if not prompt:
                            continue

                        buf_name = f"aim_pub_{uuid.uuid4().hex[:10]}"
                        load_proc = await asyncio.create_subprocess_exec(
                            "tmux", "load-buffer", "-b", buf_name, "-",
                            stdin=asyncio.subprocess.PIPE,
                        )
                        await load_proc.communicate(input=prompt.encode("utf-8"))
                        paste_proc = await asyncio.create_subprocess_exec(
                            "tmux", "paste-buffer", "-p", "-d", "-b", buf_name, "-t", target_session_override,
                        )
                        await paste_proc.wait()
                        if load_proc.returncode != 0 or paste_proc.returncode != 0:
                            logger.error(
                                f"tmux paste-buffer failed for {target_session_override} rc={paste_proc.returncode}"
                            )
                            await websocket.send_text(json.dumps({
                                "type": "ingest_error",
                                "message": "Failed to deliver the message to the harness. The CLI was not ready to accept input.",
                            }))
                            continue
                        sleep_time = max(0.5, len(prompt) / 20000.0)
                        await asyncio.sleep(sleep_time)
                        enter_proc = await asyncio.create_subprocess_exec(
                            "tmux", "send-keys", "-t", target_session_override, "Enter",
                        )
                        await enter_proc.wait()
                except WebSocketDisconnect:
                    logger.info(f"WebSocket disconnected ({client_harness} ingest)")
                    break
                except Exception as e:
                    logger.warning("Ingest loop error: %s", e)
                    break

        async def egress_task():
            try:
                log_dir = os.path.join(agent_brain_dir)
                last_pos_map = {}
                
                # Pre-populate last_pos_map so we don't stream old history
                import glob
                current_log_files = glob.glob(os.path.join(agent_brain_dir, "*", ".system_generated", "logs", "transcript.jsonl"))
                grok_sessions_root = os.path.join(workspace_dir, "grok_data", "sessions")
                if client_harness == "grok":
                    os.makedirs(grok_sessions_root, exist_ok=True)
                    current_log_files.extend(
                        glob.glob(os.path.join(grok_sessions_root, "*", "*", "chat_history.jsonl"))
                    )
                for lf in current_log_files:
                    if os.path.exists(lf):
                        try:
                            last_pos_map[lf] = os.path.getsize(lf)
                        except OSError:
                            last_pos_map[lf] = 0
                
                last_keepalive = time.time()
                watch_roots = [log_dir]
                if client_harness == "grok":
                    watch_roots.append(grok_sessions_root)
                opencode_db_path = os.path.join(workspace_dir, "opencode_data", "opencode.db")
                opencode_data_dir = os.path.join(workspace_dir, "opencode_data")
                opencode_last_ts = 0
                if client_harness == "opencode":
                    os.makedirs(opencode_data_dir, exist_ok=True)
                    watch_roots.append(opencode_data_dir)
                    if os.path.exists(opencode_db_path):
                        try:
                            opencode_last_ts = await asyncio.to_thread(opencode_max_part_ts, opencode_db_path)
                        except Exception as e:
                            logger.warning(f"OpenCode cursor seed failed: {e}")
            except Exception as e:
                logger.error(f"Egress task setup error: {e}", exc_info=True)
                return
            try:
                async def drain_opencode():
                    nonlocal opencode_last_ts
                    if client_harness != "opencode" or not os.path.exists(opencode_db_path):
                        return
                    try:
                        new_bits = await asyncio.to_thread(
                            iter_new_opencode_assistant_texts, opencode_db_path, opencode_last_ts
                        )
                    except Exception as e:
                        logger.warning(f"OpenCode live scrape failed: {e}")
                        return
                    for ts, clean_output in new_bits:
                        opencode_last_ts = max(opencode_last_ts, ts)
                        eff_pub_en, _ = _get_plane_a_e2ee()
                        if eff_pub_en and public_session_e2ee_secret:
                            encrypted = encrypt_bytes(clean_output.encode("utf-8"), public_session_e2ee_secret, version="v1")
                            logger.info(f"Sending E2EE bytes back to frontend: {clean_output[:100]}...")
                            await websocket.send_bytes(encrypted)
                        else:
                            logger.info(f"Sending response back to frontend: {clean_output}")
                            await websocket.send_text(clean_output)

                async for changes in watchfiles.awatch(*watch_roots, rust_timeout=15000, yield_on_timeout=True):
                    now = time.time()
                    if now - last_keepalive >= 15.0:
                        last_keepalive = now
                        if not await ws_send_app_text(
                            websocket,
                            "keepalive_ping",
                            e2ee_secret=public_session_e2ee_secret,
                        ):
                            break

                    db_touched = False
                    if changes:
                        for change_type, path in changes:
                            if path.endswith("opencode.db") or path.endswith("opencode.db-wal") or path.endswith("opencode.db-shm"):
                                db_touched = True
                    if client_harness == "opencode" and (db_touched or not changes):
                        await drain_opencode()
                    
                    if not changes:
                        continue
                        
                    modified_transcripts = set()
                    for change_type, path in changes:
                        if path.endswith("transcript.jsonl") or path.endswith("chat_history.jsonl"):
                            modified_transcripts.add(path)
                            
                    for lf in modified_transcripts:
                        if not os.path.exists(lf):
                            continue
                        if lf not in last_pos_map:
                            last_pos_map[lf] = 0

                        new_pos, log_lines = read_jsonl_lines_from_offset(lf, last_pos_map[lf])
                        last_pos_map[lf] = new_pos

                        for line in log_lines:
                            try:
                                log_data = json.loads(line)
                                clean_output = extract_live_agent_text(log_data)
                                if clean_output:
                                    eff_pub_en2, _ = _get_plane_a_e2ee()
                                    if eff_pub_en2 and public_session_e2ee_secret:
                                        encrypted = encrypt_bytes(clean_output.encode("utf-8"), public_session_e2ee_secret, version="v1")
                                        logger.info(f"Sending E2EE bytes back to frontend: {clean_output[:100]}...")
                                        await websocket.send_bytes(encrypted)
                                    else:
                                        logger.info(f"Sending response back to frontend: {clean_output}")
                                        await websocket.send_text(clean_output)
                            except Exception:
                                pass
            except asyncio.CancelledError:
                pass
            except Exception as e:
                logger.error(f"Egress loop error: {e}", exc_info=True)
            logger.debug("Egress task finished")

        ingest = asyncio.create_task(ingest_task())
        egress = asyncio.create_task(egress_task())
        
        done, pending = await asyncio.wait([ingest, egress], return_when=asyncio.FIRST_COMPLETED)
        logger.debug("WS tasks finished: %s", [t.get_name() for t in done])
        for t in done:
            try:
                t.result()
            except Exception as e:
                logger.warning("WS background task failed: %s", e)
        
        for p in pending:
            p.cancel()
        return

    # ADMIN CONNECTIONS (RAW PTY & TMUX MODE)
    # =====================================================================
    # Resolve target_session BEFORE forking so both parent and child processes know the session name (#243)
    target_session = target_session_override or requested_admin_session
    if not target_session:
        ls_rc, ls_stdout, _ = await _run_tmux_cmd("ls", "-F", "#{session_name}")
        if ls_rc == 0:
            sessions_found = [s.strip() for s in ls_stdout.splitlines() if s.strip()]
            for line in sessions_found:
                if ws_role != "admin":
                    if _is_ws_session_authorized(line, ws_role, ws_prefix):
                        target_session = line
                        break
                elif line != "aim-connect-workspace" and not line.startswith("agent-"):
                    target_session = line
                    break
        if not target_session:
            if ws_role != "admin":
                target_session = f"{ws_prefix}main" if ws_prefix.endswith("-") else f"{ws_prefix}-main"
            else:
                target_session = "aim-connect-main"

    is_new_session = False
    has_rc, _, _ = await _run_tmux_cmd("has-session", "-t", target_session)
    if has_rc != 0:
        # Never auto-spawn a ghost admin or non-admin host tmux session via /ws (#362, #376).
        logger.info(
            "WS role=%r requested missing tmux session %r; declining implicit host tmux spawn",
            ws_role,
            target_session,
        )
        await ws_send_control_json(
            websocket,
            {
                "type": "session_missing",
                "session": target_session,
                "message": (
                    f"Session '{target_session}' is not running. "
                    "Use Safe-Boot Restore or + New Session to launch it in its workspace."
                ),
            },
        )
        try:
            await websocket.close(code=4004, reason="Session not running")
        except Exception:
            pass
        return
        
    pid, fd = pty.fork()
    if pid == 0:
        
        # Ensure a valid terminal type for tmux
        os.environ["TERM"] = "xterm-256color"
        
        # Unset TMUX to avoid nesting errors
        if "TMUX" in os.environ:
            del os.environ["TMUX"]
        
        # Set standard terminal size
        def set_winsize(fd, row, col):
            winsize = struct.pack("HHHH", row, col, 0, 0)
            fcntl.ioctl(fd, termios.TIOCSWINSZ, winsize)
        
        set_winsize(sys.stdout.fileno(), 24, 80)
            
        # Ensure mouse support is enabled globally for mobile scroll sync
        subprocess.run(["tmux", "set-option", "-g", "mouse", "on"])

        if is_new_session:
            result = subprocess.run(["tmux", "new-session", "-d", "-s", target_session], capture_output=True)
            if result.returncode == 0:
                admin_cli = build_admin_initial_command(client_harness)
                if admin_cli:
                    subprocess.run(["tmux", "send-keys", "-t", target_session, admin_cli, "Enter"])
        os.execvp("tmux", ["tmux", "attach", "-t", target_session])
    
    # Parent process
    pty_entry = {
        "pid": pid,
        "fd": fd,
        "evict_event": asyncio.Event(),
        "cleaned_up": False,
    }
    pty_client_key = (token, client_instance_id) if client_instance_id else None
    if pty_client_key:
        prev_entry = _ACTIVE_ADMIN_PTY_CLIENTS.get(pty_client_key)
        if prev_entry is not None and prev_entry is not pty_entry:
            _cleanup_admin_pty_entry(prev_entry)
        _ACTIVE_ADMIN_PTY_CLIENTS[pty_client_key] = pty_entry

    last_activity = time.time()
    last_outbound = time.time()
    INACTIVITY_TIMEOUT = 86400  # 24 hours

    async def read_from_pty():
        nonlocal last_outbound
        loop = asyncio.get_running_loop()
        while not pty_entry["evict_event"].is_set():
            try:
                data = await loop.run_in_executor(_PTY_READ_EXECUTOR, _read_pty_coalesced, fd)
                if not data:
                    break
                eff_pty_en, eff_pty_sec = _get_plane_a_e2ee()
                if eff_pty_en and eff_pty_sec:
                    data = encrypt_bytes(data, eff_pty_sec, version="v2")
                await websocket.send_bytes(data)
                last_outbound = time.time()
            except Exception as e:
                if not pty_entry["cleaned_up"]:
                    logger.error(f"PTY read error: {e}")
                break

    async def write_to_pty():
        nonlocal last_activity, last_outbound, target_session
        while not pty_entry["evict_event"].is_set():
            try:
                message = await websocket.receive_text()
                try:
                    eff_in_en, eff_in_sec = _get_plane_a_e2ee()
                    if eff_in_en and eff_in_sec and not message.strip().startswith("{"):
                        try:
                            message = decrypt_message(message, eff_in_sec)
                        except Exception as dec_err:
                            logger.warning(f"E2EE Decryption failed (Invalid Secret?): {dec_err}")
                            await ws_send_control_json(
                                websocket,
                                {"type": "error", "message": "E2EE Decryption Failed. Check your E2EE Secret."},
                            )
                            continue
                    data = json.loads(message)
                    msg_type = data.get("type")
                    if msg_type in ("ping", "resize"):
                        if not is_token_valid(token, tokens_store=VALID_API_TOKENS):
                            await websocket.close(code=1008, reason="Token Expired")
                            break
                        if msg_type == "ping":
                            pong_payload = {"type": "pong"}
                            if "ts" in data:
                                pong_payload["ts"] = data["ts"]
                            if await ws_send_control_json(websocket, pong_payload):
                                last_outbound = time.time()
                            else:
                                break
                        else:
                            set_pty_size(fd, data["rows"], data["cols"])
                        continue

                    # Active user interaction: validate & slide 4h token TTL forward (#247)
                    if not touch_api_token(token, tokens_store=VALID_API_TOKENS):
                        await websocket.close(code=1008, reason="Token Expired")
                        break
                    last_activity = time.time()

                    if msg_type == "input":
                        os.write(fd, data["payload"].encode("utf-8"))
                    elif msg_type == "paste":
                        text = data.get("payload", "")
                        paste_session = (data.get("session") or target_session or "").strip()
                        submit_after = bool(data.get("submit"))
                        if not _is_ws_session_authorized(paste_session, ws_role, ws_prefix):
                            await ws_send_control_json(
                                websocket,
                                {"type": "error", "message": "Access denied for this session."},
                            )
                            continue
                        if text and paste_session:
                            asyncio.create_task(
                                execute_bracketed_paste(
                                    paste_session,
                                    text,
                                    submit_enter=submit_after,
                                )
                            )
                    elif msg_type == "submit":
                        text = data.get("payload", "")
                        submit_target = (data.get("to") or data.get("session") or target_session or "").strip()
                        if not _is_ws_session_authorized(submit_target, ws_role, ws_prefix):
                            await ws_send_control_json(
                                websocket,
                                {"type": "error", "message": "Access denied for this session."},
                            )
                            continue
                        submit_sender = data.get("from")
                        submit_reply_to = data.get("reply_to")
                        submit_subject = data.get("subject")
                        wait_for_boot = is_new_session
                        is_new_session = False
                        logger.info(f"Executing A-Mail submit for {submit_target}")
                        asyncio.create_task(
                            execute_amail_submit(
                                submit_target,
                                text,
                                sender=submit_sender,
                                reply_to=submit_reply_to,
                                subject=submit_subject,
                                is_new_session=wait_for_boot,
                            )
                        )
                    elif msg_type == "switch_session":
                        next_sess = (data.get("session") or "").strip()
                        if not next_sess or not re.match(r"^[a-zA-Z0-9_.-]+$", next_sess):
                            continue
                        if not _is_ws_session_authorized(next_sess, ws_role, ws_prefix):
                            await ws_send_control_json(
                                websocket,
                                {"type": "error", "message": "Access denied for this session."},
                            )
                            continue
                        target_session = next_sess
                        # Find the client tty attached to this specific pid asynchronously (#243)
                        _, clients_out, _ = await _run_tmux_cmd(
                            "list-clients", "-F", "#{client_tty} #{client_pid}"
                        )
                        client_tty = None
                        for line in clients_out.strip().split("\n"):
                            if line:
                                parts = line.split()
                                if len(parts) >= 2 and parts[1] == str(pid):
                                    client_tty = parts[0]
                                    break

                        if client_tty:
                            sw_rc, _, sw_err = await _run_tmux_cmd(
                                "switch-client", "-c", client_tty, "-t", next_sess
                            )
                            if sw_rc != 0:
                                logger.warning(f"[SWITCH_SESSION] Switch failed ({sw_rc}): {sw_err.strip()}")
                        else:
                            logger.warning(f"Could not find tmux client for pid {pid}")
                except json.JSONDecodeError:
                    if not touch_api_token(token, tokens_store=VALID_API_TOKENS):
                        await websocket.close(code=1008, reason="Token Expired")
                        break
                    last_activity = time.time()
                    os.write(fd, message.encode("utf-8"))
            except WebSocketDisconnect:
                logger.info("WebSocket disconnected")
                break
            except Exception as e:
                if not pty_entry["cleaned_up"]:
                    logger.error(f"PTY write error: {e}", exc_info=True)
                break

    async def inactivity_monitor():
        nonlocal last_outbound
        while not pty_entry["evict_event"].is_set():
            sleep_step = min(5.0, max(0.02, float(ADMIN_KEEPALIVE_INTERVAL_S)))
            await asyncio.sleep(sleep_step)
            if not is_token_valid(token, tokens_store=VALID_API_TOKENS):
                logger.info("Closing admin websocket due to expired or revoked API token")
                await websocket.close(code=1008, reason="Token Expired")
                break
            now_ts = time.time()
            if now_ts - last_activity > INACTIVITY_TIMEOUT:
                logger.warning(f"Closing websocket due to inactivity timeout ({INACTIVITY_TIMEOUT}s)")
                await websocket.close(code=1008, reason="Inactivity timeout")
                break
            if now_ts - last_outbound >= float(ADMIN_KEEPALIVE_INTERVAL_S):
                if not await ws_send_control_json(websocket, {"type": "pong", "keepalive": True}):
                    break
                last_outbound = time.time()

    task1 = asyncio.create_task(read_from_pty())
    task2 = asyncio.create_task(write_to_pty())
    task3 = asyncio.create_task(inactivity_monitor())
    task4 = asyncio.create_task(pty_entry["evict_event"].wait())

    try:
        done, pending = await asyncio.wait(
            [task1, task2, task3, task4],
            return_when=asyncio.FIRST_COMPLETED,
        )
        for task in pending:
            task.cancel()
    finally:
        if pty_client_key and _ACTIVE_ADMIN_PTY_CLIENTS.get(pty_client_key) is pty_entry:
            _ACTIVE_ADMIN_PTY_CLIENTS.pop(pty_client_key, None)
        _cleanup_admin_pty_entry(pty_entry)
        if pty_entry["evict_event"].is_set():
            try:
                await websocket.close(code=1000, reason="Replaced by reconnected tab")
            except Exception:
                pass

