"""Shared dashboard & analyst gateway HMAC-SHA256 JWT verification (#325, #357)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Collection

from fastapi import HTTPException

from sandbox_smtp import get_gateway_signing_secret


def _pad_b64(data: str) -> str:
    return data + "=" * (-len(data) % 4)


def extract_bearer_or_query_token(token: str = "", authorization: str | None = None) -> str:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    if token:
        return token.strip()
    return ""


def verify_gateway_jwt(
    token: str = "",
    authorization: str | None = None,
    allowed_purposes: Collection[str] | None = None,
    require_purpose: bool = False,
) -> tuple[dict, str]:
    """Verify an HMAC-SHA256 gateway/dashboard JWT and return `(payload_dict, raw_token)` (#357)."""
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
    if purpose == "sandbox-email-relay" and (
        allowed_purposes is None or "sandbox-email-relay" not in allowed_purposes
    ):
        raise HTTPException(status_code=401, detail="Invalid token purpose")
    if require_purpose and not purpose:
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
