import logging
import os
import re
import secrets
import time
import urllib.parse
from pydantic import BaseModel
from fastapi import APIRouter, Request, HTTPException, Header, Depends
import bcrypt
import main
from main import (
    verify_token, _get_user_from_token, _get_token_identity, WEBAUTHN_RP_ID, users_db,
    VALID_API_TOKENS, MAX_TOKENS, TOKEN_TTL, save_tokens, get_frontend_build_id,
    admin_passphrase_hash,
)
from webauthn_manager import webauthn_mgr


router = APIRouter()
logger = logging.getLogger("aim-connect")
_HOSTNAME_RE = re.compile(r"^[a-zA-Z0-9.-]{1,253}$")
_INIT_ADMIN_PASSPHRASE_HASH = admin_passphrase_hash
_INIT_USERS_DB = users_db


def _effective_request_host(request: Request) -> str:
    peer_host = request.client.host if request.client else ""
    eff_host = ""
    if main.is_trusted_proxy_peer(peer_host):
        eff_host = (request.headers.get("x-forwarded-host") or "").split(",")[0].strip()
    if not eff_host:
        eff_host = (request.headers.get("host") or (request.url.netloc if request.url else "") or "localhost").strip()
    return eff_host or "localhost"


def _resolve_rp_id(request: Request) -> str:
    """Return configured WEBAUTHN_RP_ID or validated hostname from Request (#205, #349)."""
    env_rp = (os.environ.get("WEBAUTHN_RP_ID") or WEBAUTHN_RP_ID or "").strip().lower()
    if env_rp:
        return env_rp
    raw_host = _effective_request_host(request)
    hostname = raw_host.split(":")[0].strip("[]").strip().lower() or "localhost"
    if not _HOSTNAME_RE.fullmatch(hostname):
        raise HTTPException(status_code=400, detail="Invalid WebAuthn host")
    has_explicit_lock = bool(
        (os.environ.get("AIM_WEBAUTHN_ORIGINS") or "").strip()
        or (os.environ.get("AIM_ALLOWED_ORIGINS") or "").strip()
    )
    if has_explicit_lock:
        _, trusted_hosts = main.get_trusted_origins(None, allow_hosted_rp=False)
        if trusted_hosts and hostname not in trusted_hosts:
            raise HTTPException(status_code=403, detail="Untrusted WebAuthn host")
    return hostname


def _resolve_origin(request: Request, rp_id: str | None = None) -> str:
    """Validate WebAuthn origin against configured server origins & peer_servers (#338, #344, #349)."""
    resolved_rp = (rp_id or _resolve_rp_id(request)).strip().lower()
    peer_host = request.client.host if request.client else ""
    eff_host = _effective_request_host(request)
    eff_hostname = eff_host.split(":")[0].strip("[]").strip().lower()
    xfp = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    scheme = (
        "https"
        if (request.url.scheme == "https" or (main.is_trusted_proxy_peer(peer_host) and xfp == "https"))
        else request.url.scheme
    )
    self_origin = f"{scheme.lower()}://{eff_host.lower()}".rstrip("/")

    explicit_origins, _ = main.get_trusted_origins(None, allow_hosted_rp=False)
    allowed_origins = set(explicit_origins)
    has_explicit_lock = bool(
        (os.environ.get("AIM_WEBAUTHN_ORIGINS") or "").strip()
        or (os.environ.get("AIM_ALLOWED_ORIGINS") or "").strip()
    )

    if resolved_rp:
        allowed_origins.add(f"https://{resolved_rp}")
    if not has_explicit_lock:
        if not resolved_rp or eff_hostname == resolved_rp or eff_hostname.endswith("." + resolved_rp):
            allowed_origins.add(self_origin)
        if peer_host in main._LOOPBACK_PEERS and not (request.headers.get("cf-connecting-ip") or "").strip():
            allowed_origins.update({f"{scheme.lower()}://localhost", f"{scheme.lower()}://127.0.0.1", self_origin})
    elif eff_hostname and (eff_hostname == resolved_rp or eff_hostname.endswith("." + resolved_rp)):
        # If self_origin matches a configured peer_servers or explicit origin, it is already in allowed_origins
        pass

    raw_origin = (request.headers.get("origin") or "").strip().rstrip("/")
    if raw_origin:
        if raw_origin.lower() == "null":
            raise HTTPException(status_code=403, detail="Origin not allowed for WebAuthn ceremony")
        parsed = urllib.parse.urlsplit(raw_origin)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc or not parsed.hostname:
            raise HTTPException(status_code=403, detail="Invalid Origin header")
        norm_origin = f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"
        origin_host = parsed.hostname.lower()
        if norm_origin not in allowed_origins:
            raise HTTPException(status_code=403, detail="Origin not allowed for WebAuthn ceremony")
        if resolved_rp and origin_host != resolved_rp and not origin_host.endswith("." + resolved_rp):
            raise HTTPException(status_code=403, detail="Origin does not match WebAuthn RP ID")
        return norm_origin

    if has_explicit_lock and self_origin not in allowed_origins:
        raise HTTPException(status_code=403, detail="Origin not allowed for WebAuthn ceremony")
    return self_origin


def _enforce_ip_and_lockout(request: Request) -> tuple[str, float]:
    client_ip = main.resolve_client_ip(request)
    if not main.is_ip_allowed(client_ip):
        raise HTTPException(status_code=403, detail="IP not allowed")
    now = time.time()
    if main.check_auth_lockout(client_ip, now):
        raise HTTPException(status_code=429, detail="Too many attempts. Try again later.")
    return client_ip, now


class WebAuthnVerifyReq(BaseModel):
    response: dict


class WebAuthnAuthReq(BaseModel):
    username: str = "admin"
    passphrase: str = ""


class WebAuthnAuthVerifyReq(BaseModel):
    username: str = "admin"
    passphrase: str = ""
    response: dict


def _check_bcrypt_secret(secret: str, hashed: str) -> bool:
    if not secret or not hashed:
        return False
    try:
        return bcrypt.checkpw(secret.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:
        return False


def _is_single_user_passphrase_required() -> bool:
    return (os.environ.get("AIM_WEBAUTHN_REQUIRE_PASSPHRASE") or "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def _resolve_authenticated_webauthn_user(
    raw_username: str,
    raw_passphrase: str,
    client_ip: str,
    now: float,
) -> tuple[str, dict]:
    """Resolve multi-user WebAuthn identity (with passphrase check) or single-user passwordless Passkey (#374, #380)."""
    active_users = users_db if users_db is not _INIT_USERS_DB else main.users_db
    uname = (raw_username or "").strip()
    pphrase = (raw_passphrase or "").strip()

    def _reject() -> None:
        attempts = main.record_auth_failure(client_ip, now)
        logger.warning("WebAuthn pre-auth failed for IP %s (attempt %d)", client_ip, attempts)
        raise HTTPException(status_code=401, detail="Invalid credentials")

    if active_users:
        if uname in active_users and isinstance(active_users[uname], dict):
            user_cfg = active_users[uname]
            expected_pp = str(user_cfg.get("passphrase_hash") or "").strip()
            if expected_pp:
                candidate = pphrase or uname
                if not _check_bcrypt_secret(candidate, expected_pp):
                    _reject()
            return uname, user_cfg

        # AuthScreen sends the Stealth Passphrase in `username` when logging in with a passkey
        secret_candidate = pphrase or uname
        if secret_candidate:
            for cand_name, cand_cfg in active_users.items():
                if not isinstance(cand_cfg, dict):
                    continue
                expected_pp = str(cand_cfg.get("passphrase_hash") or "").strip()
                if expected_pp and _check_bcrypt_secret(secret_candidate, expected_pp):
                    return cand_name, cand_cfg
        _reject()

    if _is_single_user_passphrase_required():
        eff_pp_hash = (
            admin_passphrase_hash
            if admin_passphrase_hash != _INIT_ADMIN_PASSPHRASE_HASH
            else main.admin_passphrase_hash
        )
        eff_pp_hash = (eff_pp_hash or "").strip()
        if eff_pp_hash:
            candidate = pphrase or (uname if uname != "admin" else "") or uname
            if not _check_bcrypt_secret(candidate, eff_pp_hash):
                _reject()

    return "admin", {"role": "admin", "prefix": ""}


def _resolve_registered_token_username(x_api_token: str | None) -> str:
    role, _prefix, username = _get_token_identity(x_api_token)
    if username:
        return username
    active_users = users_db if users_db is not _INIT_USERS_DB else main.users_db
    if role == "admin" and not active_users:
        return "admin"
    raise HTTPException(status_code=401, detail="Token missing bound username")


@router.get("/api/webauthn/register/options", dependencies=[Depends(verify_token)])
def webauthn_register_options(request: Request, x_api_token: str = Header(None)):
    _enforce_ip_and_lockout(request)
    user_key = _resolve_registered_token_username(x_api_token)
    rp_id = _resolve_rp_id(request)
    options = webauthn_mgr.generate_registration(user_key, rp_id=rp_id)
    return {"options": options}


@router.post("/api/webauthn/register/verify", dependencies=[Depends(verify_token)])
def webauthn_register_verify(req: WebAuthnVerifyReq, request: Request, x_api_token: str = Header(None)):
    _enforce_ip_and_lockout(request)
    user_key = _resolve_registered_token_username(x_api_token)
    rp_id = _resolve_rp_id(request)
    origin = _resolve_origin(request, rp_id=rp_id)
    success = webauthn_mgr.verify_registration(user_key, req.response, rp_id=rp_id, origin=origin)
    if not success:
        raise HTTPException(status_code=400, detail="Registration failed")
    return {"status": "success"}


@router.post("/api/webauthn/authenticate/options")
def webauthn_auth_options(req: WebAuthnAuthReq, request: Request):
    client_ip, now = _enforce_ip_and_lockout(request)
    user_name, _user_cfg = _resolve_authenticated_webauthn_user(
        req.username, req.passphrase, client_ip, now
    )

    rp_id = _resolve_rp_id(request)
    options = webauthn_mgr.generate_authentication(user_name, rp_id=rp_id)
    if not options:
        raise HTTPException(status_code=404, detail="No credentials found")
    return {"options": options}


@router.post("/api/webauthn/authenticate/verify")
def webauthn_auth_verify(req: WebAuthnAuthVerifyReq, request: Request):
    client_ip, now = _enforce_ip_and_lockout(request)
    rp_id = _resolve_rp_id(request)
    origin = _resolve_origin(request, rp_id=rp_id)
    user_name, user_cfg = _resolve_authenticated_webauthn_user(
        req.username, req.passphrase, client_ip, now
    )
    active_users = users_db if users_db is not _INIT_USERS_DB else main.users_db
    success = webauthn_mgr.verify_authentication(user_name, req.response, rp_id=rp_id, origin=origin)
    if not success:
        attempts = main.record_auth_failure(client_ip, now)
        logger.warning("WebAuthn auth failed for IP %s (attempt %d)", client_ip, attempts)
        raise HTTPException(status_code=401, detail="Authentication failed")

    main.reset_auth_failures(client_ip)
    new_token = secrets.token_hex(32)
    eff_max_tokens = main.MAX_TOKENS if main.MAX_TOKENS != MAX_TOKENS else MAX_TOKENS
    token_store = main.VALID_API_TOKENS
    while len(token_store) >= eff_max_tokens and token_store:
        oldest_token = min(
            token_store.keys(),
            key=lambda k: (
                token_store[k]
                if isinstance(token_store[k], (int, float))
                else token_store[k].get("expires", 0)
            ),
        )
        del token_store[oldest_token]

    role = "admin" if not active_users else user_cfg.get("role", "user")
    prefix = "" if role == "admin" else (user_cfg.get("prefix") or user_cfg.get("sessions_prefix") or "")
    issued_at = time.time()
    token_store[new_token] = {
        "expires": issued_at + TOKEN_TTL,
        "created_at": issued_at,
        "user": user_name,
        "username": user_name,
        "role": role,
        "prefix": prefix,
    }
    save_tokens()
    return {"token": new_token, "role": role, "build_id": get_frontend_build_id()}
