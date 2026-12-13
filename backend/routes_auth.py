import time
import secrets
import bcrypt
import pyotp
import logging
from pydantic import BaseModel
from fastapi import APIRouter, Request, HTTPException, Header, Depends
import main
from main import (
    ALLOWED_IPS, auth_attempts, MAX_AUTH_ATTEMPTS, LOCKOUT_TIME, 
    users_db, VALID_API_TOKENS, MAX_TOKENS, TOKEN_TTL, save_tokens,
    totp_instance, admin_password_hash, admin_passphrase_hash, verify_token,
    get_frontend_build_id, resolve_client_ip, is_ip_allowed,
    check_auth_lockout, record_auth_failure, reset_auth_failures,
)

router = APIRouter()
logger = logging.getLogger("aim-connect")
_last_used_totp = None
_used_totp_cache: dict[tuple[str, str], float] = {}
TOTP_REPLAY_WINDOW_SEC = 90.0
MAX_USED_TOTP_ENTRIES = 1024
_INIT_ALLOWED_IPS = ALLOWED_IPS


def _consume_totp_once(username: str, otp: str, now: float) -> bool:
    """Return True if (username, otp) has not been used within TOTP_REPLAY_WINDOW_SEC (#358)."""
    key = ((username or "admin").strip().lower(), (otp or "").strip())
    expired = [k for k, exp_ts in list(_used_totp_cache.items()) if now >= exp_ts]
    for k in expired:
        _used_totp_cache.pop(k, None)
    exp = _used_totp_cache.get(key)
    if exp is not None and now < exp:
        return False
    while len(_used_totp_cache) >= MAX_USED_TOTP_ENTRIES:
        _used_totp_cache.pop(next(iter(_used_totp_cache)), None)
    _used_totp_cache[key] = now + TOTP_REPLAY_WINDOW_SEC
    return True

class AuthRequest(BaseModel):
    token: str
    password: str
    passphrase: str = ""

@router.post("/api/auth")
def auth_api(req: AuthRequest, request: Request) -> dict:
    global _last_used_totp
    client_ip = resolve_client_ip(request)
    eff_allowed = ALLOWED_IPS if ALLOWED_IPS != _INIT_ALLOWED_IPS else main.ALLOWED_IPS
    if not is_ip_allowed(client_ip, eff_allowed):
        raise HTTPException(status_code=403, detail="IP not allowed")

    now = time.time()
    if check_auth_lockout(client_ip, now):
        raise HTTPException(status_code=429, detail="Too many attempts. Try again later.")

    def _fail_auth(client_ip, now):
        attempts = record_auth_failure(client_ip, now)
        logger.warning("Auth failed for IP %s (attempt %d)", client_ip, attempts)
        raise HTTPException(status_code=401, detail="Invalid credentials")

    # --- Multi-user auth path ---
    if users_db:
        matched_user = None
        matched_username = None
        for username, user_data in users_db.items():
            try:
                passphrase_ok = bcrypt.checkpw(req.passphrase.encode('utf-8'), user_data["passphrase_hash"].encode('utf-8'))
                password_ok = bcrypt.checkpw(req.password.encode('utf-8'), user_data["password_hash"].encode('utf-8'))
                user_totp = pyotp.TOTP(user_data["totp_secret"])
                totp_ok = user_totp.verify(req.token, valid_window=1)
                if passphrase_ok and password_ok and totp_ok:
                    matched_user = user_data
                    matched_username = username
                    break
            except Exception:
                continue
        
        if not matched_user:
            _fail_auth(client_ip, now)
        
        # Multi-slot TOTP replay protection (#358)
        if not _consume_totp_once(matched_username or "user", req.token, now):
            _fail_auth(client_ip, now)
        _last_used_totp = req.token
        
        api_token = secrets.token_hex(32)
        token_store = main.VALID_API_TOKENS
        if len(token_store) >= MAX_TOKENS and token_store:
            oldest_token = min(token_store.keys(), key=lambda k: (
                token_store[k] if isinstance(token_store[k], (int, float))
                else token_store[k].get("expires", 0)
            ))
            del token_store[oldest_token]
        issued_at = time.time()
        token_store[api_token] = {
            "expires": issued_at + TOKEN_TTL,
            "created_at": issued_at,
            "user": matched_username,
            "username": matched_username,
            "role": matched_user.get("role", "user"),
            "prefix": matched_user.get("sessions_prefix", "")
        }
        save_tokens()
        auth_attempts[client_ip] = (0, None)
        return {
            "api_token": api_token,
            "user": matched_username,
            "role": matched_user.get("role", "user"),
            "build_id": get_frontend_build_id(),
        }

    # --- Single-user auth path (legacy) ---
    # Step 1: Verify Passphrase (stealth "Name" field)
    if not req.passphrase or not bcrypt.checkpw(req.passphrase.encode('utf-8'), admin_passphrase_hash.encode('utf-8')):
        _fail_auth(client_ip, now)

    # Step 2: Verify TOTP
    if not totp_instance.verify(req.token, valid_window=1):
        _fail_auth(client_ip, now)

    # Step 3: Verify Password
    if not bcrypt.checkpw(req.password.encode('utf-8'), admin_password_hash.encode('utf-8')):
        _fail_auth(client_ip, now)

    # Step 4: Multi-slot TOTP replay protection (#358)
    if not _consume_totp_once("admin", req.token, now):
        _fail_auth(client_ip, now)
    _last_used_totp = req.token

    api_token = secrets.token_hex(32)
    token_store = main.VALID_API_TOKENS
    if len(token_store) >= MAX_TOKENS and token_store:
        oldest_token = min(token_store.keys(), key=lambda k: (
            token_store[k] if isinstance(token_store[k], (int, float))
            else token_store[k].get("expires", 0)
        ))
        del token_store[oldest_token]
    issued_at = time.time()
    token_store[api_token] = {
        "expires": issued_at + TOKEN_TTL,
        "created_at": issued_at,
        "user": "admin",
        "username": "admin",
        "role": "admin",
        "prefix": ""
    }
    save_tokens()
    auth_attempts[client_ip] = (0, None)
    return {"api_token": api_token, "build_id": get_frontend_build_id()}

@router.post("/api/logout", dependencies=[Depends(verify_token)])
def logout(x_api_token: str = Header(None)):
    if x_api_token in main.VALID_API_TOKENS:
        del main.VALID_API_TOKENS[x_api_token]
        save_tokens()
    return {"message": "Logged out"}

@router.get("/api/health")
def health_check() -> dict:
    """Health check endpoint for Docker and monitoring watchdogs."""
    from feature_flags import is_hosted_modules_enabled

    return {
        "status": "ok",
        "service": "aim-connect",
        "hosted_modules_enabled": is_hosted_modules_enabled(),
    }
