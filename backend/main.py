import glob
import ipaddress
import subprocess
import sys

import pty
import os
from dotenv import load_dotenv

# Force load .env from the parent directory so we don't rely on tmux inheritance
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env"))


# --- Portable path constants (#167) ---
AIM_CONNECT_ROOT = os.environ.get(
    "AIM_CONNECT_ROOT",
    os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
)
HOME_DIR = os.path.expanduser("~")
AGENT_WORKSPACES_DIR = os.path.join(AIM_CONNECT_ROOT, "agent_workspaces")
import fcntl
import termios
import struct
import json
import asyncio
import pyotp
import qrcode
import secrets
import shutil
import bcrypt
from pydantic import BaseModel
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Header, HTTPException, Depends, Request, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse, Response
from node_identity import (
    DEFAULT_APP_NAME,
    build_pwa_scope_extensions,
    build_web_app_origin_association,
    load_node_identity,
    render_custom_png_icon,
    render_custom_svg_icon,
    save_node_identity,
)
import sqlite3
import csv
from io import StringIO
import logging
import time
import re
import hmac
from e2ee import encrypt_bytes, decrypt_message

import diagnostics as _aim_diagnostics

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("aim-connect")
_aim_diagnostics.configure_logging(default_root=AIM_CONNECT_ROOT)
_aim_diagnostics.install_global_exception_hooks()



app = FastAPI()
_aim_diagnostics.install_fastapi_diagnostics(app)

import config as _aim_config

ALLOWED_IPS = os.environ.get("ALLOWED_IPS", "")
ALLOW_HTTP = os.getenv("ALLOW_HTTP", "false").lower() == "true"
ENABLE_E2EE = _aim_config.ENABLE_E2EE
E2EE_SECRET = _aim_config.E2EE_SECRET
WEBAUTHN_RP_ID = os.environ.get("WEBAUTHN_RP_ID", "").strip()
auth_attempts = {}
MAX_AUTH_ATTEMPTS = 5
MAX_AUTH_ATTEMPT_IPS = 4096
LOCKOUT_TIME = 300 # 5 minutes
SESSION_NAME_RE = re.compile(r'^[a-zA-Z0-9_-]{1,64}$')

_cors_origins_raw = os.environ.get("CORS_ORIGINS", "*").strip()
_cors_origins = [o.strip() for o in _cors_origins_raw.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=(_cors_origins != ["*"]),
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Joshua-Turn-Id", "X-Request-Id"],
)

# --- HTTPS & Trusted Proxy Transport Helpers (#338, #354) ---
_TAILSCALE_IPV4_NET = ipaddress.ip_network("100.64.0.0/10")
_TAILSCALE_IPV6_NET = ipaddress.ip_network("fd7a:115c:a1e0::/48")
_LOOPBACK_PEERS = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})


def is_tailscale_client_ip(host: str) -> bool:
    """Return True iff host is inside Tailscale's WireGuard CGNAT (100.64.0.0/10) or ULA (fd7a:115c:a1e0::/48) ranges (#338)."""
    if not host:
        return False
    try:
        addr = ipaddress.ip_address(host.strip())
    except ValueError:
        return False
    if addr.version == 4:
        return addr in _TAILSCALE_IPV4_NET
    return addr in _TAILSCALE_IPV6_NET


def is_tailscale_mode_enabled() -> bool:
    return (os.environ.get("AIM_TAILSCALE_MODE") or "").strip().lower() in ("1", "true", "yes", "on")


def _ip_matches_spec(ip_str: str, spec_csv: str) -> bool:
    if not ip_str or not spec_csv:
        return False
    candidate = ip_str.strip()
    try:
        addr = ipaddress.ip_address(candidate)
    except ValueError:
        addr = None
    for raw_entry in spec_csv.split(","):
        entry = raw_entry.strip()
        if not entry:
            continue
        if candidate == entry:
            return True
        if addr is not None:
            try:
                if "/" in entry:
                    if addr in ipaddress.ip_network(entry, strict=False):
                        return True
                elif addr == ipaddress.ip_address(entry):
                    return True
            except ValueError:
                continue
    return False


def is_trusted_proxy_peer(peer_host: str) -> bool:
    """Return True iff peer_host is loopback or listed in AIM_TRUSTED_PROXIES (#354)."""
    peer = (peer_host or "").strip()
    if peer in _LOOPBACK_PEERS:
        return True
    trusted_raw = (os.environ.get("AIM_TRUSTED_PROXIES") or "").strip()
    return _ip_matches_spec(peer, trusted_raw)


def resolve_client_ip(req_or_ws) -> str:
    """Resolve effective client IP, honoring CF-Connecting-IP / X-Forwarded-For ONLY from trusted proxies (#354)."""
    peer_host = ""
    if getattr(req_or_ws, "client", None) is not None:
        peer_host = (req_or_ws.client.host or "").strip()
    if not is_trusted_proxy_peer(peer_host):
        return peer_host
    headers = getattr(req_or_ws, "headers", None) or {}
    cf_ip = (headers.get("cf-connecting-ip") or "").strip()
    if cf_ip:
        try:
            return str(ipaddress.ip_address(cf_ip))
        except ValueError:
            pass
    xff = (headers.get("x-forwarded-for") or "").strip()
    if xff:
        first_hop = xff.split(",")[0].strip()
        if first_hop:
            try:
                return str(ipaddress.ip_address(first_hop))
            except ValueError:
                pass
    return peer_host


def is_secure_transport(req_or_ws, allow_http: bool | None = None) -> bool:
    """Verify TLS/WSS or trusted-proxy HTTPS forwarding; reject spoofed X-Forwarded-Proto from untrusted peers (#354)."""
    effective_allow_http = ALLOW_HTTP if allow_http is None else allow_http
    if effective_allow_http:
        return True
    scope = getattr(req_or_ws, "scope", None) or {}
    scheme = (scope.get("scheme") or "").lower()
    if scheme in ("https", "wss"):
        return True
    peer_host = ""
    if getattr(req_or_ws, "client", None) is not None:
        peer_host = (req_or_ws.client.host or "").strip()
    headers = getattr(req_or_ws, "headers", None) or {}
    xfp = (headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if peer_host in _LOOPBACK_PEERS:
        return xfp != "http"
    if is_tailscale_mode_enabled() and is_tailscale_client_ip(peer_host):
        return True
    if is_trusted_proxy_peer(peer_host):
        return xfp == "https"
    return False


def is_ip_allowed(client_ip: str, allowed_ips_csv: str | None = None) -> bool:
    """Enforce ALLOWED_IPS allowlist (exact IP or CIDR) against resolved client IP (#354)."""
    spec = ALLOWED_IPS if allowed_ips_csv is None else allowed_ips_csv
    if not spec or not spec.strip():
        return True
    return _ip_matches_spec(client_ip, spec)


def check_auth_lockout(client_ip: str, now: float | None = None) -> bool:
    """Evict expired lockouts and return True if client_ip is currently rate-limited (#354)."""
    ts = time.time() if now is None else now
    stale_ips = [
        ip for ip, (_, lock) in list(auth_attempts.items())
        if lock and ts >= lock + LOCKOUT_TIME
    ]
    for ip in stale_ips:
        auth_attempts.pop(ip, None)
    if client_ip in auth_attempts:
        _, lock_time = auth_attempts[client_ip]
        if lock_time and ts < lock_time:
            return True
        if lock_time and ts >= lock_time:
            auth_attempts[client_ip] = (0, None)
    return False


def record_auth_failure(client_ip: str, now: float | None = None) -> int:
    """Increment failed auth counter for client_ip and engage lockout at MAX_AUTH_ATTEMPTS (#354, #355)."""
    ts = time.time() if now is None else now
    attempts, _ = auth_attempts.get(client_ip, (0, None))
    attempts += 1
    lock = ts + LOCKOUT_TIME if attempts >= MAX_AUTH_ATTEMPTS else None
    if client_ip in auth_attempts:
        auth_attempts.pop(client_ip, None)
    while len(auth_attempts) >= MAX_AUTH_ATTEMPT_IPS:
        auth_attempts.pop(next(iter(auth_attempts)), None)
    auth_attempts[client_ip] = (attempts, lock)
    return attempts


def reset_auth_failures(client_ip: str) -> None:
    auth_attempts[client_ip] = (0, None)


def get_trusted_origins(req_or_ws=None, allow_hosted_rp: bool = False) -> tuple[set[str], set[str]]:
    """Return (explicit_origins, trusted_hostnames) for Origin / WebAuthn validation (#354, #349)."""
    import urllib.parse

    origins: set[str] = set()
    hosts: set[str] = set()

    def _add_url(raw_url: str) -> None:
        u = (raw_url or "").strip().rstrip("/")
        if not u or u == "*":
            return
        parsed = urllib.parse.urlsplit(u)
        if parsed.scheme in ("http", "https") and parsed.netloc and parsed.hostname:
            origins.add(f"{parsed.scheme.lower()}://{parsed.netloc.lower()}")
            hosts.add(parsed.hostname.lower())

    for env_key in ("AIM_ALLOWED_ORIGINS", "AIM_WEBAUTHN_ORIGINS", "AIM_PUBLIC_URL", "AIM_PUBLIC_ORIGIN", "CORS_ORIGINS"):
        raw = (os.environ.get(env_key) or "").strip()
        for item in raw.split(","):
            _add_url(item)

    try:
        identity = load_node_identity(AUTH_STATE_DIR)
        for peer in identity.get("peer_servers") or []:
            if isinstance(peer, dict) and isinstance(peer.get("url"), str):
                _add_url(peer["url"])
    except Exception:
        pass

    rp_cfg = (os.environ.get("WEBAUTHN_RP_ID") or WEBAUTHN_RP_ID or "").strip().lower()
    if rp_cfg:
        hosts.add(rp_cfg)

    if req_or_ws is not None:
        headers = getattr(req_or_ws, "headers", None) or {}
        peer_host = ""
        if getattr(req_or_ws, "client", None) is not None:
            peer_host = (req_or_ws.client.host or "").strip()
        eff_host = ""
        if is_trusted_proxy_peer(peer_host):
            eff_host = (headers.get("x-forwarded-host") or "").split(",")[0].strip()
        if not eff_host:
            eff_host = (headers.get("host") or "").strip()
        if eff_host:
            eff_host_lc = eff_host.lower()
            eff_hostname = eff_host_lc.split(":")[0].strip("[]")
            hosts.add(eff_hostname)
            origins.add(f"https://{eff_host_lc}")
            if ALLOW_HTTP or eff_hostname in ("localhost", "127.0.0.1", "::1") or (
                is_tailscale_mode_enabled() and is_tailscale_client_ip(eff_hostname)
            ):
                origins.add(f"http://{eff_host_lc}")

        if peer_host in _LOOPBACK_PEERS and not (headers.get("cf-connecting-ip") or "").strip():
            hosts.update({"localhost", "127.0.0.1", "::1"})

    if allow_hosted_rp and rp_cfg and is_hosted_modules_enabled():
        origins.add(f"https://{rp_cfg}")
        origins.add(f"https://www.{rp_cfg}")

    return origins, hosts


def is_allowed_ws_origin(websocket: WebSocket, allow_hosted_rp: bool = False) -> bool:
    """Validate browser Origin header on WebSocket upgrades to block CSWSH (#354)."""
    import urllib.parse

    raw_origin = (websocket.headers.get("origin") or "").strip()
    if not raw_origin:
        return True
    if raw_origin.lower() == "null":
        return False
    parsed = urllib.parse.urlsplit(raw_origin.rstrip("/"))
    if parsed.scheme not in ("https", "http") or not parsed.netloc or not parsed.hostname:
        return False
    norm_origin = f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"
    origin_host = parsed.hostname.lower()

    if not ALLOW_HTTP and parsed.scheme.lower() == "http":
        if origin_host not in ("localhost", "127.0.0.1", "::1") and not (
            is_tailscale_mode_enabled() and is_tailscale_client_ip(origin_host)
        ):
            return False

    trusted_origins, trusted_hosts = get_trusted_origins(websocket, allow_hosted_rp=allow_hosted_rp)
    if norm_origin in trusted_origins:
        return True
    peer_host = websocket.client.host if websocket.client else ""
    if peer_host in _LOOPBACK_PEERS and not (websocket.headers.get("cf-connecting-ip") or "").strip():
        if origin_host in ("localhost", "127.0.0.1", "::1"):
            return True
    rp_cfg = (os.environ.get("WEBAUTHN_RP_ID") or WEBAUTHN_RP_ID or "").strip().lower()
    if allow_hosted_rp and rp_cfg and is_hosted_modules_enabled() and parsed.scheme.lower() == "https":
        if origin_host == rp_cfg or origin_host.endswith("." + rp_cfg):
            return True
    return False


@app.middleware("http")
async def enforce_https(request: Request, call_next):
    """Reject plaintext HTTP unless running on localhost, Tailscale mode (100.64/10), trusted HTTPS proxy, or ALLOW_HTTP."""
    # Always allow /api/health (Docker HEALTHCHECK runs over HTTP internally)
    if request.url.path == "/api/health":
        return await call_next(request)

    if is_secure_transport(request):
        return await call_next(request)

    client_host = request.client.host if request.client else ""
    proto = request.headers.get("x-forwarded-proto", "http")
    logger.warning("HTTPS enforcement: rejected %s request from %s to %s", proto, client_host, request.url.path)
    return JSONResponse(
        status_code=403,
        content={"detail": "HTTPS required. Do not expose this service over plain HTTP."}
    )

# --- Security Headers Middleware ---
@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    """Add Content-Security-Policy and other security headers to all responses."""
    req_path = request.url.path
    if is_hosted_modules_enabled():
        if not _HOSTED_ROUTERS_MOUNTED:
            _ensure_hosted_routers_mounted()
    elif req_path == "/api/v1/leads" or req_path.startswith(("/api/v1/", "/api/joshua/")):
        response = JSONResponse(
            status_code=404,
            content={
                "detail": "Hosted/business modules are disabled by default (set AIM_ENABLE_HOSTED_MODULES=true to enable)."
            },
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response

    response = await call_next(request)
    if "Content-Security-Policy" not in response.headers:
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' blob:; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "connect-src 'self' wss: ws:; "
            "img-src 'self' data: blob:; "
            "media-src 'self' blob: data:; "
            "font-src 'self' https://fonts.gstatic.com data:; "
            "worker-src 'self' blob:; "
            "object-src 'none'; "
            "base-uri 'self'"
        )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    if "Referrer-Policy" not in response.headers:
        response.headers["Referrer-Policy"] = (
            "no-referrer"
            if request.url.path.startswith("/download/")
            else "strict-origin-when-cross-origin"
        )
    if request.url.path.startswith("/api/"):
        response.headers["X-AIM-Build"] = get_frontend_build_id()
    return response


def resolve_workspace_path(raw_workspace: str | None = None, root_dir: str | None = None) -> str:
    """Resolve AIM_WORKSPACE, anchoring relative paths against AIM_CONNECT_ROOT instead of cwd (#346)."""
    anchor = os.path.abspath(root_dir or AIM_CONNECT_ROOT)
    raw = os.environ.get("AIM_WORKSPACE") if raw_workspace is None else raw_workspace
    cleaned = (raw or "").strip()
    if not cleaned:
        return os.path.abspath(os.path.join(anchor, "workspace"))
    expanded = os.path.expanduser(cleaned)
    if os.path.isabs(expanded):
        return os.path.abspath(expanded)
    return os.path.abspath(os.path.join(anchor, expanded))


DEFAULT_WORKSPACE = resolve_workspace_path()
os.makedirs(DEFAULT_WORKSPACE, exist_ok=True)

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
AUTH_STATE_DIR = os.path.abspath(os.environ.get("AIM_AUTH_DIR", "").strip() or BACKEND_DIR)
if AUTH_STATE_DIR != BACKEND_DIR:
    os.makedirs(AUTH_STATE_DIR, mode=0o700, exist_ok=True)

SECRET_FILE = os.path.join(AUTH_STATE_DIR, "totp.secret")

def _should_print_first_run_creds() -> bool:
    """Print generated secrets only on an Operator TTY (./startup.sh first launch) or container first-boot (#181, #346).

    CI, pytest, and non-TTY pipes must stay quiet (#181). File generation is unchanged.
    """
    ci = os.environ.get("CI", "").strip().lower()
    if ci in ("1", "true", "yes"):
        return False
    if os.environ.get("AIM_CONNECT_TEST", "").strip():
        return False
    if (os.environ.get("AIM_PRINT_BOOTSTRAP_CREDS") or "").strip().lower() in ("1", "true", "yes"):
        return True
    try:
        return bool(sys.stdout.isatty())
    except Exception:
        return False

def get_or_create_totp():
    if os.path.exists(SECRET_FILE):
        with open(SECRET_FILE, "r") as f:
            secret = f.read().strip()
    else:
        secret = pyotp.random_base32()
        with open(SECRET_FILE, "w") as f:
            f.write(secret)
        os.chmod(SECRET_FILE, 0o600)
        
        # Print QR Code to console for setup (Operator TTY only)
        if _should_print_first_run_creds():
            print("\n\033[92m=== aim-connect TOTP SETUP ===\033[0m")
            print("Scan this QR code with Google Authenticator or Authy:\n")
            uri = pyotp.totp.TOTP(secret).provisioning_uri(name="aim-connect", issuer_name="aim-connect")
            qr = qrcode.QRCode(version=1, box_size=2, border=1)
            qr.add_data(uri)
            qr.make(fit=True)
            # Use invert=True for dark terminals
            qr.print_ascii(invert=True)
            print("\nIf you can't scan the QR code, manually enter this secret: \033[93m" + secret + "\033[0m\n")
    
    return pyotp.TOTP(secret)

# Initialize TOTP on startup
totp_instance = get_or_create_totp()

PASSWORD_FILE = os.path.join(AUTH_STATE_DIR, "password.hash")

def get_or_create_password():
    if os.path.exists(PASSWORD_FILE):
        with open(PASSWORD_FILE, "r") as f:
            return f.read().strip()
    else:
        # Generate a secure random password (approx 12 chars)
        raw_password = secrets.token_urlsafe(9)
        hashed_password = bcrypt.hashpw(raw_password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
        with open(PASSWORD_FILE, "w") as f:
            f.write(hashed_password)
        os.chmod(PASSWORD_FILE, 0o600)
        
        if _should_print_first_run_creds():
            print("\n\033[91m=== aim-connect PASSWORD SETUP ===\033[0m")
            print("A new secure admin password has been generated for you.")
            print(f"Password: \033[93m{raw_password}\033[0m")
            print("Please save this password in your password manager immediately.\n")
        return hashed_password

# Initialize Password hash on startup
admin_password_hash = get_or_create_password()

# --- Passphrase (Stealth "Name" field — third auth factor) ---
PASSPHRASE_FILE = os.path.join(AUTH_STATE_DIR, "passphrase.hash")

def get_or_create_passphrase():
    if os.path.exists(PASSPHRASE_FILE):
        with open(PASSPHRASE_FILE, "r") as f:
            return f.read().strip()
    else:
        raw_passphrase = secrets.token_urlsafe(16)
        hashed_passphrase = bcrypt.hashpw(raw_passphrase.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
        with open(PASSPHRASE_FILE, "w") as f:
            f.write(hashed_passphrase)
        os.chmod(PASSPHRASE_FILE, 0o600)
        
        if _should_print_first_run_creds():
            print("\n\033[95m=== aim-connect PASSPHRASE SETUP ===\033[0m")
            print("A stealth passphrase has been generated (the 'Name' field on login).")
            print(f"Passphrase: \033[93m{raw_passphrase}\033[0m")
            print("This is your third auth factor. Save it in your password manager.\n")
        return hashed_passphrase

# Initialize Passphrase hash on startup
admin_passphrase_hash = get_or_create_passphrase()

# --- Host-Only Loopback Telemetry Token (#236) ---
LOOPBACK_TOKEN_FILE = os.path.join(AUTH_STATE_DIR, "loopback.token")

def get_or_create_loopback_token() -> str:
    """Return host-only loopback token (masked from bwrap sandboxes via --tmpfs HOME_DIR)."""
    env_tok = os.environ.get("AIM_LOOPBACK_TOKEN", "").strip()
    if env_tok:
        return env_tok
    if os.path.exists(LOOPBACK_TOKEN_FILE):
        with open(LOOPBACK_TOKEN_FILE, "r", encoding="utf-8") as f:
            tok = f.read().strip()
        if tok:
            return tok
    tok = secrets.token_hex(32)
    with open(LOOPBACK_TOKEN_FILE, "w", encoding="utf-8") as f:
        f.write(tok)
    os.chmod(LOOPBACK_TOKEN_FILE, 0o600)
    return tok

loopback_token = get_or_create_loopback_token()

# --- Multi-User Support (optional users.json) ---
USERS_FILE = os.path.join(AUTH_STATE_DIR, "users.json")

def load_users():
    """Load multi-user config. Returns dict of users or None for single-user mode."""
    if os.path.exists(USERS_FILE):
        try:
            with open(USERS_FILE, 'r') as f:
                users = json.load(f)
            logger.info("Multi-user mode: loaded %d users from %s", len(users), USERS_FILE)
            return users
        except Exception as e:
            logger.error("Failed to load %s: %s — falling back to single-user", USERS_FILE, e)
    return None

users_db = load_users()

import tempfile
import threading

_TOKENS_LOCK = threading.RLock()


def atomic_write_0600(path: str, content: str | bytes, lock: object = None) -> None:
    """Write text/bytes atomically via a 0600 sibling tempfile + os.replace (#374)."""
    guard = lock or _TOKENS_LOCK
    target_path = os.path.abspath(path)
    parent_dir = os.path.dirname(target_path)
    os.makedirs(parent_dir, exist_ok=True)
    raw_bytes = content.encode("utf-8") if isinstance(content, str) else bytes(content)
    with guard:
        fd, tmp_path = tempfile.mkstemp(prefix=".tmp_secret_", suffix=".tmp", dir=parent_dir)
        try:
            os.fchmod(fd, 0o600)
            os.write(fd, raw_bytes)
            try:
                os.fsync(fd)
            except OSError:
                pass
            os.close(fd)
            fd = -1
            os.replace(tmp_path, target_path)
            try:
                os.chmod(target_path, 0o600)
            except OSError:
                pass
        finally:
            if fd != -1:
                try:
                    os.close(fd)
                except OSError:
                    pass
            if os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass


def atomic_write_json_0600(path: str, payload: object, lock: object = None) -> None:
    """Write JSON atomically via a 0600 sibling tempfile + os.replace (#355)."""
    atomic_write_0600(path, json.dumps(payload).encode("utf-8"), lock=lock)


TOKEN_FILE = os.path.join(AUTH_STATE_DIR, "tokens.json")
VALID_API_TOKENS = {}  # token -> {"expires": float, "user": str, "role": str, "prefix": str}
if os.path.exists(TOKEN_FILE):
    try:
        with open(TOKEN_FILE, "r", encoding="utf-8") as f:
            raw_tokens = json.load(f)
        if isinstance(raw_tokens, dict):
            now = time.time()
            for k, v in raw_tokens.items():
                exp = v if isinstance(v, (int, float)) else (v.get("expires", 0) if isinstance(v, dict) else 0)
                if exp > now:
                    VALID_API_TOKENS[k] = v
            if len(VALID_API_TOKENS) < len(raw_tokens):
                logger.info("Pruned %d expired tokens on startup", len(raw_tokens) - len(VALID_API_TOKENS))
                atomic_write_json_0600(TOKEN_FILE, VALID_API_TOKENS, _TOKENS_LOCK)
    except Exception as exc:
        logger.warning("Ignoring unreadable or corrupt %s on startup: %s", TOKEN_FILE, exc)

TOKEN_TTL = int(os.environ.get('TOKEN_TTL', 14400))  # 4 hours sliding active-user timeout (#247)
TOKEN_SAVE_INTERVAL_S = 60.0
_LAST_TOKEN_DISK_SYNC: dict[str, float] = {}

# Background polling and teardown routes validate tokens without sliding expiry (#247, #260)
PASSIVE_TOKEN_ENDPOINTS = frozenset({
    ("GET", "/api/sessions"),
    ("GET", "/api/fleet/panes"),
    ("GET", "/api/swarm/activity"),
    ("GET", "/api/browser/status"),
    ("POST", "/api/tts"),
    ("POST", "/api/logout"),
    ("POST", "/api/diagnostics/client-error"),
})


def _is_passive_token_request(method: str, path: str) -> bool:
    m = (method or "").upper()
    p = path or ""
    if (m, p) in PASSIVE_TOKEN_ENDPOINTS:
        return True
    if m == "GET" and p.startswith("/api/sessions/") and p.endswith("/live-turns"):
        return True
    if m == "GET" and p.startswith("/api/tmux/") and p.endswith("/windows"):
        return True
    return False

def save_tokens():
    atomic_write_json_0600(TOKEN_FILE, VALID_API_TOKENS, _TOKENS_LOCK)
MAX_TOKENS = 100


def _resolve_token_dict(token: str, tokens_store: dict | None = None) -> dict | None:
    if tokens_store is not None and token in tokens_store:
        return tokens_store
    if token in VALID_API_TOKENS:
        return VALID_API_TOKENS
    return None


def is_token_valid(token: str, tokens_store: dict | None = None) -> bool:
    """Return True if token exists and has not expired; prune & persist if expired (#247)."""
    if not token:
        return False
    store = _resolve_token_dict(token, tokens_store)
    if store is None:
        return False
    token_data = store[token]
    expires = token_data if isinstance(token_data, (int, float)) else token_data.get("expires", 0)
    if time.time() > expires:
        del store[token]
        _LAST_TOKEN_DISK_SYNC.pop(token, None)
        if store is VALID_API_TOKENS:
            save_tokens()
        return False
    return True


def touch_api_token(token: str, force_save: bool = False, tokens_store: dict | None = None) -> bool:
    """Slide an active API token's expiry forward by TOKEN_TTL, throttling disk syncs (#247)."""
    if not is_token_valid(token, tokens_store=tokens_store):
        return False
    store = _resolve_token_dict(token, tokens_store)
    if store is None:
        return False
    now = time.time()
    new_expires = now + TOKEN_TTL
    token_data = store[token]
    if isinstance(token_data, dict):
        token_data["expires"] = new_expires
    else:
        store[token] = {
            "expires": new_expires,
            "created_at": now,
            "user": "admin",
            "username": "admin",
            "role": "admin",
            "prefix": "",
        }
    last_saved = _LAST_TOKEN_DISK_SYNC.get(token, 0.0)
    if force_save or (now - last_saved >= TOKEN_SAVE_INTERVAL_S):
        _LAST_TOKEN_DISK_SYNC[token] = now
        if store is VALID_API_TOKENS:
            save_tokens()
    return True


def verify_token(request: Request, x_api_token: str = Header(None)):
    if not x_api_token or x_api_token not in VALID_API_TOKENS:
        raise HTTPException(status_code=401, detail="Unauthorized API Access")
    token_data = VALID_API_TOKENS[x_api_token]
    # Support both old format (float) and new format (dict)
    expires = token_data if isinstance(token_data, (int, float)) else token_data.get("expires", 0)
    if time.time() > expires:
        del VALID_API_TOKENS[x_api_token]
        _LAST_TOKEN_DISK_SYNC.pop(x_api_token, None)
        save_tokens()
        raise HTTPException(status_code=401, detail="Token Expired")
    if not _is_passive_token_request(request.method, request.url.path):
        touch_api_token(x_api_token)

def _get_user_from_token(x_api_token: str = Header(None)):
    """Extract user info from token. Returns (role, prefix) tuple."""
    if not x_api_token or x_api_token not in VALID_API_TOKENS:
        return ("anonymous", "")
    token_data = VALID_API_TOKENS[x_api_token]
    if isinstance(token_data, (int, float)):
        return ("admin", "")  # Legacy token format
    return (token_data.get("role", "user"), token_data.get("prefix", ""))


def _get_token_identity(x_api_token: str | None = None) -> tuple[str, str, str]:
    """Extract `(role, prefix, username)` from `VALID_API_TOKENS` (#374 / P0-1)."""
    if not x_api_token or x_api_token not in VALID_API_TOKENS:
        return ("anonymous", "", "")
    token_data = VALID_API_TOKENS[x_api_token]
    if isinstance(token_data, (int, float)):
        return ("admin", "", "admin")
    role = str(token_data.get("role") or "user")
    prefix = str(token_data.get("prefix") or "")
    username = str(token_data.get("username") or token_data.get("user") or "").strip()
    if not username and role == "admin" and not users_db:
        username = "admin"
    return (role, prefix, username)

def require_admin(x_api_token: str = Header(None)):
    """Dependency that rejects non-admin users with 403."""
    role, _ = _get_user_from_token(x_api_token)
    if role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")


def is_direct_local_loopback(request: Request) -> bool:
    """Return True only for direct unproxied loopback requests from local sister services (#221)."""
    if not request or not request.client:
        return False
    if request.client.host not in ("127.0.0.1", "::1"):
        return False
    # Reject any request forwarded through Cloudflare or a reverse proxy
    if (
        request.headers.get("cf-connecting-ip")
        or request.headers.get("cf-ray")
        or request.headers.get("x-forwarded-for")
    ):
        return False
    host_hdr = (request.headers.get("host") or "").split(":")[0].strip().lower()
    return host_hdr in ("127.0.0.1", "localhost")


def is_authorized_local_loopback(request: Request) -> bool:
    """Require both unproxied loopback transport AND matching host-only X-AIM-Loopback-Token (#236)."""
    if not is_direct_local_loopback(request):
        return False
    supplied = (request.headers.get("x-aim-loopback-token") or "").strip()
    if not supplied or not loopback_token:
        return False
    return hmac.compare_digest(supplied.encode("utf-8"), loopback_token.encode("utf-8"))


def verify_token_or_loopback(request: Request, x_api_token: str = Header(None)):
    """Allow valid x-api-token OR authenticated direct local loopback read access (#221, #236)."""
    if is_authorized_local_loopback(request):
        return
    verify_token(request, x_api_token)


def require_admin_or_loopback(request: Request, x_api_token: str = Header(None)):
    """Allow admin x-api-token OR authenticated direct local loopback read access (#221, #236)."""
    if is_authorized_local_loopback(request):
        return
    require_admin(x_api_token)


FRONTEND_DIST_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "frontend", "dist"))
_FRONTEND_INDEX_SCRIPT_RE = re.compile(r"/assets/(index-[A-Za-z0-9_-]+\.js)")
_FRONTEND_BUILD_CACHE: dict[str, object] = {
    "index_path": "",
    "mtime_ns": -1,
    "size": -1,
    "build_id": "",
}


def get_frontend_build_id(dist_dir: str | None = None) -> str:
    """Return stat-cached frontend bundle ID from index.html with <1us VFS overhead (#304)."""
    target_dir = os.path.abspath(dist_dir) if dist_dir else FRONTEND_DIST_PATH
    index_path = os.path.join(target_dir, "index.html")
    try:
        st = os.stat(index_path)
    except OSError:
        return "dev"

    if (
        _FRONTEND_BUILD_CACHE.get("index_path") == index_path
        and _FRONTEND_BUILD_CACHE.get("mtime_ns") == st.st_mtime_ns
        and _FRONTEND_BUILD_CACHE.get("size") == st.st_size
        and _FRONTEND_BUILD_CACHE.get("build_id")
    ):
        return str(_FRONTEND_BUILD_CACHE["build_id"])

    build_id = f"mtime-{st.st_mtime_ns}"
    try:
        with open(index_path, "r", encoding="utf-8", errors="ignore") as f:
            html_head = f.read(8192)
        match = _FRONTEND_INDEX_SCRIPT_RE.search(html_head)
        if match:
            build_id = match.group(1)
    except OSError:
        pass

    _FRONTEND_BUILD_CACHE["index_path"] = index_path
    _FRONTEND_BUILD_CACHE["mtime_ns"] = st.st_mtime_ns
    _FRONTEND_BUILD_CACHE["size"] = st.st_size
    _FRONTEND_BUILD_CACHE["build_id"] = build_id
    return build_id


from feature_flags import is_hosted_modules_enabled, require_hosted_modules_enabled
from routes_auth import router as auth_router
from routes_sessions import router as sessions_router
from routes_files import router as files_router
from routes_agents import router as agents_router
from routes_fleet import router as fleet_router
from routes_webauthn import router as webauthn_router
from ws_handler import router as ws_router
from routes_forensics import router as forensics_router
from routes_browser import router as browser_router

_hosted_schema_default = is_hosted_modules_enabled()
_hosted_deps = [Depends(require_hosted_modules_enabled)]
_HOSTED_ROUTERS_MOUNTED = False


def _ensure_hosted_routers_mounted() -> None:
    """Lazy-import and mount Mode B routers ahead of SPA catch-all only when enabled (#346)."""
    global _HOSTED_ROUTERS_MOUNTED
    if _HOSTED_ROUTERS_MOUNTED:
        return
    from routes_api import router as api_router
    from routes_joshua_analyst import router as joshua_analyst_router

    prev_len = len(app.router.routes)
    app.include_router(api_router, dependencies=_hosted_deps, include_in_schema=_hosted_schema_default)
    app.include_router(joshua_analyst_router, dependencies=_hosted_deps, include_in_schema=_hosted_schema_default)
    new_routes = app.router.routes[prev_len:]
    if new_routes:
        del app.router.routes[prev_len:]
        catchall_idx = next(
            (i for i, r in enumerate(app.router.routes) if getattr(r, "path", None) == "/{catchall:path}"),
            len(app.router.routes),
        )
        app.router.routes[catchall_idx:catchall_idx] = new_routes
    _HOSTED_ROUTERS_MOUNTED = True


diagnostics_router = _aim_diagnostics.build_diagnostics_router(
    verify_token_dep=verify_token,
    verify_token_or_loopback_dep=verify_token_or_loopback,
    require_admin_or_loopback_dep=require_admin_or_loopback,
    resolve_client_ip_fn=resolve_client_ip,
    get_token_identity_fn=_get_token_identity,
)

app.include_router(auth_router)
app.include_router(sessions_router)
app.include_router(files_router)
app.include_router(agents_router)
app.include_router(fleet_router, dependencies=_hosted_deps, include_in_schema=_hosted_schema_default)
app.include_router(webauthn_router)
app.include_router(ws_router)
app.include_router(forensics_router)
app.include_router(browser_router)
app.include_router(diagnostics_router)
if _hosted_schema_default:
    _ensure_hosted_routers_mounted()

frontend_path = os.path.join(os.path.dirname(__file__), "../frontend/dist")

_NO_STORE_HEADERS = {
    "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
    "Pragma": "no-cache",
    "Expires": "0",
}


class NodeIdentityPatchRequest(BaseModel):
    app_name: str | None = None
    node_label: str | None = None
    monogram: str | None = None
    app_color: str | None = None
    peer_servers: list[dict] | None = None


@app.get("/api/node-info")
def get_node_info(request: Request) -> dict:
    """Return safe public server identity & peer fleet directory for the 3FA login gate (#306, #357)."""
    host_hdr = request.headers.get("host") or (request.url.netloc if request.url else "")
    info = load_node_identity(AUTH_STATE_DIR, request_host=host_hdr)
    info["build_id"] = get_frontend_build_id()
    info["hosted_modules_enabled"] = is_hosted_modules_enabled()
    return info


@app.put("/api/node-info", dependencies=[Depends(verify_token), Depends(require_admin)])
def update_node_info(req: NodeIdentityPatchRequest, request: Request) -> dict:
    """Update this server's display label, icon monogram/color, and peer server list (#306, #357)."""
    patch = req.model_dump(exclude_none=True)
    try:
        save_node_identity(AUTH_STATE_DIR, patch)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    host_hdr = request.headers.get("host") or (request.url.netloc if request.url else "")
    info = load_node_identity(AUTH_STATE_DIR, request_host=host_hdr)
    info["build_id"] = get_frontend_build_id()
    info["hosted_modules_enabled"] = is_hosted_modules_enabled()
    return info


_CUSTOMIZABLE_PNG_ICONS = frozenset({
    "icon-192.png",
    "icon-512.png",
    "icon-maskable-512.png",
    "apple-touch-icon.png",
})


def _render_frontend_file(dist_dir: str, catchall: str, request_host: str = ""):
    """Resolve and render a SPA static asset, manifest.json, badged PWA icon, or dynamic-titled index.html (#237, #306, #344)."""
    import html as _html
    from fastapi.responses import HTMLResponse

    base = os.path.realpath(dist_dir)
    file_path = os.path.realpath(os.path.join(base, catchall))
    if file_path != base and not file_path.startswith(base + os.sep):
        file_path = os.path.join(base, "index.html")
    elif not os.path.exists(file_path) or not os.path.isfile(file_path):
        file_path = os.path.join(base, "index.html")

    identity = load_node_identity(AUTH_STATE_DIR, request_host=request_host)
    is_custom = bool(identity.get("is_customized"))
    app_name = identity.get("app_name") or DEFAULT_APP_NAME
    node_label = identity.get("node_label") or ""
    app_color = identity.get("app_color") or ""
    monogram = identity.get("monogram") or "AIM"
    badge_tag = identity.get("badge_tag") or "4"
    basename = os.path.basename(file_path)

    if basename == "manifest.json":
        with open(file_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)
        manifest["id"] = "/"
        manifest["start_url"] = "/"
        manifest["scope"] = "/"
        scope_exts = build_pwa_scope_extensions(identity.get("peer_servers"), current_host=request_host)
        if scope_exts:
            manifest["scope_extensions"] = scope_exts
        if is_custom:
            display_name = app_name if app_name != DEFAULT_APP_NAME else f"AIM // {node_label}"
            short_name = node_label or app_name
            manifest["name"] = display_name
            manifest["short_name"] = short_name[:24]
            if isinstance(manifest.get("icons"), list):
                for icon_item in manifest["icons"]:
                    if isinstance(icon_item, dict) and isinstance(icon_item.get("src"), str):
                        base_src = icon_item["src"].split("?")[0]
                        icon_item["src"] = f"{base_src}?v={badge_tag}"
        return JSONResponse(manifest, headers=_NO_STORE_HEADERS)

    if basename == "sw.js":
        return FileResponse(
            file_path,
            media_type="application/javascript",
            headers={**_NO_STORE_HEADERS, "Service-Worker-Allowed": "/"},
        )

    if is_custom and basename == "icon.svg":
        with open(file_path, "r", encoding="utf-8") as f:
            raw_svg = f.read()
        rendered_svg = render_custom_svg_icon(raw_svg, app_color, monogram)
        return Response(content=rendered_svg, media_type="image/svg+xml", headers=_NO_STORE_HEADERS)

    if is_custom and basename in _CUSTOMIZABLE_PNG_ICONS:
        png_bytes = render_custom_png_icon(file_path, basename, app_color, monogram)
        if png_bytes is not None:
            return Response(content=png_bytes, media_type="image/png", headers=_NO_STORE_HEADERS)

    if basename == "index.html":
        if is_custom:
            with open(file_path, "r", encoding="utf-8") as f:
                raw_html = f.read()
            title_str = app_name if app_name != DEFAULT_APP_NAME else f"AIM Connect — {node_label}"
            escaped_title = _html.escape(title_str)
            escaped_short = _html.escape((node_label or app_name)[:24])
            rendered = raw_html.replace("<title>A.I.M. Connect</title>", f"<title>{escaped_title}</title>")
            rendered = rendered.replace('content="AIM Connect"', f'content="{escaped_short}"')
            rendered = rendered.replace("?v=4", f"?v={badge_tag}")
            return HTMLResponse(content=rendered, headers=_NO_STORE_HEADERS)
        return FileResponse(file_path, headers=_NO_STORE_HEADERS)

    return FileResponse(file_path)


@app.get("/.well-known/web-app-origin-association")
def get_web_app_origin_association(request: Request):
    """Serve mutual Chromium PWA origin association JSON so multi-server switches never show the out-of-scope bar (#344)."""
    host_hdr = request.headers.get("host") or (request.url.netloc if request.url else "")
    identity = load_node_identity(AUTH_STATE_DIR, request_host=host_hdr)
    assoc = build_web_app_origin_association(identity.get("peer_servers"), current_host=host_hdr)
    return JSONResponse(assoc, headers=_NO_STORE_HEADERS)


if os.path.exists(frontend_path):
    # Mount Vite static assets
    app.mount("/assets", StaticFiles(directory=os.path.join(frontend_path, "assets")), name="assets")

    # Catch-all for SPA routing (never mask unmatched /api/* routes with 200 index.html)
    @app.get("/{catchall:path}")
    def serve_frontend(catchall: str, request: Request):
        if catchall == "api" or catchall.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")
        host_hdr = request.headers.get("host") or (request.url.netloc if request.url else "")
        return _render_frontend_file(frontend_path, catchall, request_host=host_hdr)
else:
    @app.get("/")
    def read_root():
        return {"status": "aim-connect backend running! (Frontend not built in ../frontend/dist)"}
