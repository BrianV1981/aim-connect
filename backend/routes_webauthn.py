import os
import time
import secrets
from pydantic import BaseModel
from fastapi import APIRouter, Request, HTTPException, Header, Depends
from main import (
    verify_token, _get_user_from_token, WEBAUTHN_RP_ID, users_db,
    VALID_API_TOKENS, TOKEN_TTL, save_tokens, get_frontend_build_id,
)
from webauthn_manager import webauthn_mgr


router = APIRouter()


def _resolve_rp_id(request: Request) -> str:
    """Return configured WEBAUTHN_RP_ID or derive hostname from incoming Request (#205)."""
    env_rp = (os.environ.get("WEBAUTHN_RP_ID") or WEBAUTHN_RP_ID or "").strip()
    if env_rp:
        return env_rp
    host = request.headers.get("host") or (request.url.hostname if request.url else "") or "localhost"
    return host.split(":")[0].strip() or "localhost"


def _resolve_origin(request: Request) -> str:
    """Resolve expected WebAuthn origin, honoring X-Forwarded-Proto: https behind tailscale serve / cloudflared (#338)."""
    explicit = (request.headers.get("origin") or "").strip()
    if explicit:
        return explicit
    host = request.headers.get("host") or request.url.netloc
    scheme = "https" if request.headers.get("x-forwarded-proto") == "https" else request.url.scheme
    return f"{scheme}://{host}"


class WebAuthnVerifyReq(BaseModel):
    response: dict

class WebAuthnAuthReq(BaseModel):
    username: str = "admin"

class WebAuthnAuthVerifyReq(BaseModel):
    username: str = "admin"
    response: dict

@router.get("/api/webauthn/register/options", dependencies=[Depends(verify_token)])
def webauthn_register_options(request: Request, x_api_token: str = Header(None)):
    role, username = _get_user_from_token(x_api_token)
    user_key = username or "admin"
    rp_id = _resolve_rp_id(request)
    options = webauthn_mgr.generate_registration(user_key, rp_id=rp_id)
    return {"options": options}

@router.post("/api/webauthn/register/verify", dependencies=[Depends(verify_token)])
def webauthn_register_verify(req: WebAuthnVerifyReq, request: Request, x_api_token: str = Header(None)):
    role, username = _get_user_from_token(x_api_token)
    user_key = username or "admin"
    rp_id = _resolve_rp_id(request)
    origin = _resolve_origin(request)
    success = webauthn_mgr.verify_registration(user_key, req.response, rp_id=rp_id, origin=origin)
    if not success:
        raise HTTPException(status_code=400, detail="Registration failed")
    return {"status": "success"}

@router.post("/api/webauthn/authenticate/options")
def webauthn_auth_options(req: WebAuthnAuthReq, request: Request):
    user_name = req.username
    if not users_db:
        user_name = "admin"
        
    rp_id = _resolve_rp_id(request)
    options = webauthn_mgr.generate_authentication(user_name, rp_id=rp_id)
    if not options:
        raise HTTPException(status_code=404, detail="No credentials found")
    return {"options": options}

@router.post("/api/webauthn/authenticate/verify")
def webauthn_auth_verify(req: WebAuthnAuthVerifyReq, request: Request):
    user_name = req.username
    if not users_db:
        user_name = "admin"
        
    rp_id = _resolve_rp_id(request)
    origin = _resolve_origin(request)
    success = webauthn_mgr.verify_authentication(user_name, req.response, rp_id=rp_id, origin=origin)
    if not success:
        raise HTTPException(status_code=401, detail="Authentication failed")
        
    # Generate token since WebAuthn succeeded
    new_token = secrets.token_hex(32)
    user_cfg = users_db.get(user_name, {}) if users_db else {}
    role = "admin" if not users_db else user_cfg.get("role", "user")
    prefix = "" if role == "admin" else (user_cfg.get("prefix") or user_cfg.get("sessions_prefix") or "")
    VALID_API_TOKENS[new_token] = {
        "expires": time.time() + TOKEN_TTL,
        "user": user_name,
        "role": role,
        "prefix": prefix,
    }
    save_tokens()
    return {"token": new_token, "role": role, "build_id": get_frontend_build_id()}
