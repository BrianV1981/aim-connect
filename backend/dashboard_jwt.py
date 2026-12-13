"""Shared dashboard & analyst gateway HMAC-SHA256 JWT verification (#325, #357, #374)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from typing import Collection

from fastapi import HTTPException

from feature_flags import is_jwt_purpose_required
from sandbox_smtp import get_gateway_signing_secret

_DOWNLOAD_TICKET_LOCK = threading.Lock()
_USED_DOWNLOAD_TICKETS: dict[str, float] = {}
MAX_USED_DOWNLOAD_TICKETS = 4096
SINGLE_PURPOSE_ONLY_CLAIMS = frozenset({"sandbox-email-relay", "file-download"})


def _pad_b64(data: str) -> str:
    return data + "=" * (-len(data) % 4)


def extract_bearer_or_query_token(token: str = "", authorization: str | None = None) -> str:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    if token:
        return token.strip()
    return ""


def mint_file_download_ticket(
    email: str,
    filepath: str,
    *,
    agent_id: str = "",
    ttl_seconds: int = 300,
) -> str:
    """Mint a short-lived (default 300s) single-use file-bound download ticket (#374 / P0-3)."""
    clean_email = (email or "").strip().lower()
    norm_fp = (filepath or "").replace("\\", "/").strip().lstrip("/")
    if not clean_email or not norm_fp:
        raise ValueError("email and filepath are required to mint a download ticket")
    secret = get_gateway_signing_secret()
    if not secret:
        return f"dl_{secrets.token_urlsafe(24)}"
    now = int(time.time())
    payload: dict[str, object] = {
        "p": "file-download",
        "e": clean_email,
        "fp": norm_fp,
        "jti": secrets.token_urlsafe(18),
        "exp": now + max(1, int(ttl_seconds)),
    }
    if agent_id:
        payload["aid"] = agent_id.strip()
    payload_b64 = (
        base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
        .decode("ascii")
        .rstrip("=")
    )
    mac = hmac.new(secret.encode("utf-8"), payload_b64.encode("utf-8"), hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(mac).decode("ascii").rstrip("=")
    return f"{payload_b64}.{sig_b64}"


def consume_download_ticket_jti(jti: str, exp_ts: float) -> bool:
    """Atomically mark a download ticket `jti` as used; return False if missing, expired, or replayed (#374)."""
    clean_jti = (jti or "").strip()
    if not clean_jti:
        return False
    now = time.time()
    if now > exp_ts:
        return False
    with _DOWNLOAD_TICKET_LOCK:
        expired = [k for k, ts in list(_USED_DOWNLOAD_TICKETS.items()) if now >= ts]
        for k in expired:
            _USED_DOWNLOAD_TICKETS.pop(k, None)
        if clean_jti in _USED_DOWNLOAD_TICKETS:
            return False
        while len(_USED_DOWNLOAD_TICKETS) >= MAX_USED_DOWNLOAD_TICKETS:
            _USED_DOWNLOAD_TICKETS.pop(next(iter(_USED_DOWNLOAD_TICKETS)), None)
        _USED_DOWNLOAD_TICKETS[clean_jti] = exp_ts + 30.0
        return True


def verify_gateway_jwt(
    token: str = "",
    authorization: str | None = None,
    allowed_purposes: Collection[str] | None = None,
    require_purpose: bool = False,
) -> tuple[dict, str]:
    """Verify an HMAC-SHA256 gateway/dashboard JWT and return `(payload_dict, raw_token)` (#357, #374)."""
    raw_tok = extract_bearer_or_query_token(token=token, authorization=authorization)
    if not raw_tok:
        raise HTTPException(status_code=401, detail="Unauthorized")

    parts = raw_tok.split(".")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise HTTPException(status_code=401, detail="Invalid Token Format")
    payload_b64, signature_b64 = parts

    secret = get_gateway_signing_secret()
    if not secret:
        raise HTTPException(status_code=500, detail="Missing Secret")

    expected_mac = hmac.new(
        secret.encode("utf-8"), payload_b64.encode("utf-8"), hashlib.sha256
    ).digest()
    expected_b64 = base64.urlsafe_b64encode(expected_mac).decode("ascii").rstrip("=")
    if not hmac.compare_digest(signature_b64.rstrip("="), expected_b64):
        raise HTTPException(status_code=401, detail="Unauthorized")

    try:
        payload_json = base64.urlsafe_b64decode(_pad_b64(payload_b64)).decode("utf-8")
        payload_data = json.loads(payload_json)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Token Verification Failed") from exc

    if not isinstance(payload_data, dict):
        raise HTTPException(status_code=401, detail="Token Verification Failed")

    purpose = str(payload_data.get("p") or "").strip()
    if purpose in SINGLE_PURPOSE_ONLY_CLAIMS and (
        allowed_purposes is None or purpose not in allowed_purposes
    ):
        raise HTTPException(status_code=401, detail="Invalid token purpose")
    eff_require_purpose = require_purpose or is_jwt_purpose_required()
    if eff_require_purpose and not purpose:
        raise HTTPException(status_code=401, detail="Invalid token purpose")
    if allowed_purposes is not None and purpose and purpose not in allowed_purposes:
        raise HTTPException(status_code=401, detail="Invalid token purpose")

    email = str(payload_data.get("e") or "").strip()
    if not email:
        raise HTTPException(status_code=401, detail="Missing Email")
    exp = payload_data.get("exp")
    if exp is None:
        raise HTTPException(status_code=401, detail="Token Missing Expiry")
    try:
        exp_ts = float(exp)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=401, detail="Token Verification Failed") from exc
    if time.time() > exp_ts:
        raise HTTPException(status_code=401, detail="Token Expired")

    return payload_data, raw_tok


def verify_dashboard_jwt(
    token: str,
    *,
    allowed_purposes: Collection[str] | None = None,
    require_purpose: bool = False,
) -> dict:
    """Verify a dashboard magic-link HMAC-SHA256 JWT."""
    payload_data, _ = verify_gateway_jwt(
        token=token,
        allowed_purposes=allowed_purposes,
        require_purpose=require_purpose,
    )
    return payload_data
