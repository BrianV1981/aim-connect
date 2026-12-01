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

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("aim-connect")



app = FastAPI()

ALLOWED_IPS = os.environ.get("ALLOWED_IPS", "")
ALLOW_HTTP = os.getenv("ALLOW_HTTP", "false").lower() == "true"
ENABLE_E2EE = os.getenv("ENABLE_E2EE", "false").lower() == "true"
E2EE_SECRET = os.getenv("E2EE_SECRET", "")
WEBAUTHN_RP_ID = os.environ.get("WEBAUTHN_RP_ID", "").strip()
auth_attempts = {}
MAX_AUTH_ATTEMPTS = 5
LOCKOUT_TIME = 300 # 5 minutes
SESSION_NAME_RE = re.compile(r'^[a-zA-Z0-9_-]{1,64}$')
_last_used_totp = None  # TOTP replay protection

_cors_origins_raw = os.environ.get("CORS_ORIGINS", "*").strip()
_cors_origins = [o.strip() for o in _cors_origins_raw.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=(_cors_origins != ["*"]),
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- HTTPS Enforcement Middleware ---
_TAILSCALE_IPV4_NET = ipaddress.ip_network("100.64.0.0/10")
_TAILSCALE_IPV6_NET = ipaddress.ip_network("fd7a:115c:a1e0::/48")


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


@app.middleware("http")
async def enforce_https(request: Request, call_next):
    """Reject plaintext HTTP unless running on localhost, Tailscale mode (100.64/10), or ALLOW_HTTP is set."""
    if ALLOW_HTTP:
        return await call_next(request)

    # Always allow localhost and test clients (dev mode)
    client_host = request.client.host if request.client else ""
    if client_host in ("127.0.0.1", "::1", "localhost", "testclient"):
        return await call_next(request)

    # Opt-in zero-domain Tailscale mode trusts WireGuard-encrypted tailnet peers while still blocking plain LAN/WAN HTTP (#338)
    if is_tailscale_mode_enabled() and is_tailscale_client_ip(client_host):
        return await call_next(request)

    # Always allow /api/health (Docker HEALTHCHECK runs over HTTP internally)
    if request.url.path == "/api/health":
        return await call_next(request)

    # Check X-Forwarded-Proto header (set by ngrok, cloudflare, nginx)
    proto = request.headers.get("x-forwarded-proto", "http")
    if proto != "https":
        logger.warning("HTTPS enforcement: rejected %s request from %s to %s", proto, client_host, request.url.path)
        return JSONResponse(
            status_code=403,
            content={"detail": "HTTPS required. Do not expose this service over plain HTTP."}
        )

    return await call_next(request)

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
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self' https://cdn.jsdelivr.net blob:; "
        "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
        "connect-src 'self' wss: ws:; "
        "img-src 'self' data: blob:; "
        "media-src 'self' blob: data:; "
        "font-src 'self' https://cdn.jsdelivr.net https://fonts.gstatic.com data:; "
        "worker-src 'self' blob:; "
        "object-src 'none'; "
        "base-uri 'self'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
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

TOKEN_FILE = os.path.join(AUTH_STATE_DIR, "tokens.json")
VALID_API_TOKENS = {}  # token -> {"expires": float, "user": str, "role": str, "prefix": str}
if os.path.exists(TOKEN_FILE):
    try:
        with open(TOKEN_FILE, 'r') as f:
            raw_tokens = json.load(f)
        # Prune expired tokens on startup
        now = time.time()
        for k, v in raw_tokens.items():
            exp = v if isinstance(v, (int, float)) else v.get("expires", 0)
            if exp > now:
                VALID_API_TOKENS[k] = v
        if len(VALID_API_TOKENS) < len(raw_tokens):
            logger.info("Pruned %d expired tokens on startup", len(raw_tokens) - len(VALID_API_TOKENS))
            with open(TOKEN_FILE, 'w') as f:
                json.dump(VALID_API_TOKENS, f)
    except Exception:
        pass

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
    with open(TOKEN_FILE, 'w') as f:
        json.dump(VALID_API_TOKENS, f)
    try:
        os.chmod(TOKEN_FILE, 0o600)
    except OSError:
        pass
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
            "user": "admin",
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


app.include_router(auth_router)
app.include_router(sessions_router)
app.include_router(files_router)
app.include_router(agents_router)
app.include_router(fleet_router, dependencies=_hosted_deps, include_in_schema=_hosted_schema_default)
app.include_router(webauthn_router)
app.include_router(ws_router)
app.include_router(forensics_router)
app.include_router(browser_router)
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
    """Return safe public server identity & peer fleet directory for the 3FA login gate (#306)."""
    host_hdr = request.headers.get("host") or (request.url.netloc if request.url else "")
    info = load_node_identity(AUTH_STATE_DIR, request_host=host_hdr)
    info["build_id"] = get_frontend_build_id()
    return info


@app.put("/api/node-info", dependencies=[Depends(verify_token), Depends(require_admin)])
def update_node_info(req: NodeIdentityPatchRequest, request: Request) -> dict:
    """Update this server's display label, icon monogram/color, and peer server list (#306)."""
    patch = req.model_dump(exclude_none=True)
    try:
        save_node_identity(AUTH_STATE_DIR, patch)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    host_hdr = request.headers.get("host") or (request.url.netloc if request.url else "")
    info = load_node_identity(AUTH_STATE_DIR, request_host=host_hdr)
    info["build_id"] = get_frontend_build_id()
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

import os
import re
import json
import base64
import hmac
import hashlib
from fastapi.responses import HTMLResponse, FileResponse
from fastapi import Query
