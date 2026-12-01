"""Loopback HMAC email relay token & gateway secret helpers for customer bwrap sandboxes (#233, #238).

Host SMTP credentials (`AIM_SMTP_*` or legacy `LEADDEED_SMTP_*`) remain strictly in the host
`aim-connect` process environment and are NEVER injected into customer `bwrap`
command lines or sandbox environments. Instead, each customer sandbox receives
`AIM_EMAIL_RELAY_URL` / `LEADDEED_EMAIL_RELAY_URL` and an HMAC-SHA256 relay bearer token
cryptographically bound to that seat's verified operator email.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import os
import re
import shlex
import socket
import time
from typing import Iterable, Mapping

DEFAULT_SANDBOX_EMAIL_RELAY_URL = "http://127.0.0.1:8000/api/sandbox/email-relay"
SANDBOX_RELAY_TOKEN_PURPOSE = "sandbox-email-relay"
DEFAULT_RELAY_TOKEN_TTL_S = 86400

SMTP_ENV_ALIASES: tuple[tuple[str, str], ...] = (
    ("AIM_SMTP_HOST", "LEADDEED_SMTP_HOST"),
    ("AIM_SMTP_PORT", "LEADDEED_SMTP_PORT"),
    ("AIM_SMTP_USER", "LEADDEED_SMTP_USER"),
    ("AIM_SMTP_PASS", "LEADDEED_SMTP_PASS"),
    ("AIM_SMTP_SECURE", "LEADDEED_SMTP_SECURE"),
    ("AIM_MAIL_FROM", "LEADDEED_MAIL_FROM"),
)

SMTP_ENV_KEYS = tuple(legacy for _, legacy in SMTP_ENV_ALIASES)

_REDACT_KEYS = frozenset(
    {
        "AIM_SMTP_PASS",
        "AIM_SMTP_USER",
        "AIM_EMAIL_RELAY_TOKEN",
        "LEADDEED_SMTP_PASS",
        "LEADDEED_SMTP_USER",
        "LEADDEED_EMAIL_RELAY_TOKEN",
        "GEMINI_API_KEY",
        "GOOGLE_GENERATIVE_AI_API_KEY",
        "XAI_API_KEY",
    }
)

_RELAY_TOKEN_FLAG_RE = re.compile(
    r"(--setenv\s+(?:'(?:AIM|LEADDEED)_EMAIL_RELAY_TOKEN'|\"(?:AIM|LEADDEED)_EMAIL_RELAY_TOKEN\"|(?:AIM|LEADDEED)_EMAIL_RELAY_TOKEN)\s+)(\S+)"
)


from feature_flags import PLACEHOLDER_GATEWAY_SECRETS


def get_gateway_signing_secret(environ: Mapping[str, str] | None = None) -> str:
    """Resolve vendor-neutral AIM_GATEWAY_SIGNING_SECRET with LEADDEED_DOWNLOAD_SIGNING_SECRET fallback (#238, #346)."""
    src = os.environ if environ is None else environ
    primary = (src.get("AIM_GATEWAY_SIGNING_SECRET") or "").strip()
    if primary and primary not in PLACEHOLDER_GATEWAY_SECRETS:
        return primary
    legacy = (src.get("LEADDEED_DOWNLOAD_SIGNING_SECRET") or "").strip()
    if legacy and legacy not in PLACEHOLDER_GATEWAY_SECRETS:
        return legacy
    return ""


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64url_decode(data: str) -> bytes:
    padded = data + "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def mint_sandbox_relay_token(
    operator_email: str,
    signing_secret: str,
    workspace_id: str = "",
    ttl_s: int | None = None,
) -> str:
    """Mint expiring HMAC-SHA256 bearer token locking email relay to operator_email & optional workspace (#233, #353)."""
    norm_email = (operator_email or "").strip().lower()
    sec = (signing_secret or "").strip()
    if not norm_email or not sec or "@" not in norm_email or "\r" in norm_email or "\n" in norm_email:
        return ""
    eff_ttl = DEFAULT_RELAY_TOKEN_TTL_S if ttl_s is None else max(1, int(ttl_s))
    payload_obj: dict[str, object] = {
        "p": SANDBOX_RELAY_TOKEN_PURPOSE,
        "e": norm_email,
        "exp": int(time.time()) + eff_ttl,
    }
    clean_wid = (workspace_id or "").strip()
    if clean_wid:
        payload_obj["w"] = clean_wid
    payload_bytes = json.dumps(
        payload_obj,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    body_b64 = _b64url_encode(payload_bytes)
    mac = hmac.new(sec.encode("utf-8"), body_b64.encode("ascii"), hashlib.sha256).digest()
    sig_b64 = _b64url_encode(mac)
    return f"{body_b64}.{sig_b64}"


def verify_sandbox_relay_token(
    token: str,
    signing_secret: str,
    expected_workspace_id: str = "",
) -> str | None:
    """Verify sandbox relay HMAC token, TTL expiry, and optional workspace binding (#233, #353)."""
    tok = (token or "").strip()
    sec = (signing_secret or "").strip()
    if not tok or not sec or "." not in tok:
        return None
    parts = tok.split(".")
    if len(parts) != 2:
        return None
    body_b64, sig_b64 = parts
    if not body_b64 or not sig_b64:
        return None
    try:
        expected_mac = hmac.new(
            sec.encode("utf-8"), body_b64.encode("ascii"), hashlib.sha256
        ).digest()
        expected_sig = _b64url_encode(expected_mac)
        if not hmac.compare_digest(sig_b64.rstrip("="), expected_sig):
            return None
        payload = json.loads(_b64url_decode(body_b64).decode("utf-8"))
        if not isinstance(payload, dict):
            return None
        if payload.get("p") != SANDBOX_RELAY_TOKEN_PURPOSE:
            return None
        exp = payload.get("exp")
        if exp is None or time.time() > float(exp):
            return None
        clean_expected_wid = (expected_workspace_id or "").strip()
        token_wid = str(payload.get("w") or "").strip()
        if clean_expected_wid and token_wid != clean_expected_wid:
            return None
        email = (payload.get("e") or "").strip().lower()
        if not email or "@" not in email or "\r" in email or "\n" in email:
            return None
        return email
    except Exception:
        return None


def _resolve_san_safe_smtp_host(host_val: str) -> str:
    """Resolve raw IPv4/IPv6 SMTP literals to their reverse PTR hostname so strict STARTTLS SAN checks succeed (#341)."""
    candidate = (host_val or "").strip()
    if not candidate or candidate in ("127.0.0.1", "::1"):
        return candidate
    try:
        ipaddress.ip_address(candidate)
    except ValueError:
        return candidate
    try:
        ptr_host = (socket.gethostbyaddr(candidate)[0] or "").strip().rstrip(".")
        if ptr_host and "." in ptr_host:
            return ptr_host
    except Exception:
        pass
    return candidate


def smtp_values(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return resolved SMTP configuration supporting AIM_SMTP_* primary keys and LEADDEED_SMTP_* fallback."""
    src = os.environ if environ is None else environ
    out: dict[str, str] = {}
    for neutral_key, legacy_key in SMTP_ENV_ALIASES:
        val = (src.get(neutral_key) or src.get(legacy_key) or "").strip()
        if val:
            if neutral_key == "AIM_SMTP_HOST":
                val = _resolve_san_safe_smtp_host(val)
            out[neutral_key] = val
            out[legacy_key] = val
    return out


def smtp_configured(environ: Mapping[str, str] | None = None) -> bool:
    vals = smtp_values(environ)
    return all(
        k in vals
        for k in (
            "LEADDEED_SMTP_HOST",
            "LEADDEED_SMTP_PORT",
            "LEADDEED_SMTP_USER",
            "LEADDEED_SMTP_PASS",
        )
    )


def bwrap_smtp_setenv_args(
    operator_email: str = "",
    environ: Mapping[str, str] | None = None,
    relay_url: str = DEFAULT_SANDBOX_EMAIL_RELAY_URL,
    workspace_id: str = "",
) -> list[str]:
    """Return explicit argv tokens (`['--setenv', KEY, VALUE, ...]`) for bwrap without shell quoting (#347)."""
    src = os.environ if environ is None else environ
    if not smtp_configured(src):
        return []
    signing_secret = get_gateway_signing_secret(src)
    relay_token = mint_sandbox_relay_token(operator_email, signing_secret, workspace_id=workspace_id)
    effective_url = (
        src.get("AIM_EMAIL_RELAY_URL")
        or src.get("LEADDEED_EMAIL_RELAY_URL")
        or relay_url
        or ""
    ).strip()
    if not relay_token or not effective_url:
        return []
    return [
        "--setenv", "AIM_EMAIL_RELAY_URL", effective_url,
        "--setenv", "AIM_EMAIL_RELAY_TOKEN", relay_token,
        "--setenv", "LEADDEED_EMAIL_RELAY_URL", effective_url,
        "--setenv", "LEADDEED_EMAIL_RELAY_TOKEN", relay_token,
    ]


def bwrap_smtp_setenv(
    operator_email: str = "",
    environ: Mapping[str, str] | None = None,
    relay_url: str = DEFAULT_SANDBOX_EMAIL_RELAY_URL,
) -> str:
    """Emit ONLY non-secret loopback relay flags (`--setenv KEY VALUE `) for bwrap."""
    src = os.environ if environ is None else environ
    if not smtp_configured(src):
        return ""
    signing_secret = get_gateway_signing_secret(src)
    relay_token = mint_sandbox_relay_token(operator_email, signing_secret)
    effective_url = (
        src.get("AIM_EMAIL_RELAY_URL")
        or src.get("LEADDEED_EMAIL_RELAY_URL")
        or relay_url
        or ""
    ).strip()
    if not relay_token or not effective_url:
        return ""

    q_url = shlex.quote(effective_url)
    q_tok = shlex.quote(relay_token)
    parts: list[str] = [
        f"--setenv AIM_EMAIL_RELAY_URL {q_url}",
        f"--setenv AIM_EMAIL_RELAY_TOKEN {q_tok}",
        f"--setenv LEADDEED_EMAIL_RELAY_URL {q_url}",
        f"--setenv LEADDEED_EMAIL_RELAY_TOKEN {q_tok}",
    ]
    mail_from = (src.get("AIM_MAIL_FROM") or src.get("LEADDEED_MAIL_FROM") or "").strip()
    if mail_from:
        q_from = shlex.quote(mail_from)
        parts.append(f"--setenv AIM_MAIL_FROM {q_from}")
        parts.append(f"--setenv LEADDEED_MAIL_FROM {q_from}")
    return " ".join(parts) + " "


def redact_bwrap_cmd(cmd: str, secrets: Iterable[str] = ()) -> str:
    """Strip known secret values and relay tokens from a bwrap command string before logging."""
    redacted = _RELAY_TOKEN_FLAG_RE.sub(r"\1***", cmd)
    extra = [s for s in secrets if s]
    env = smtp_values()
    extra.extend(env.get(k, "") for k in _REDACT_KEYS if env.get(k))
    for secret in extra:
        if secret:
            redacted = redacted.replace(secret, "***")
    return redacted
