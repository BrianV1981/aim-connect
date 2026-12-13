"""Opt-in feature flag gating for hosted-seat and LeadDeeds/JOSHUA business modules (#337).

Default posture for standalone personal cockpit self-hosters:
- OFF (`AIM_ENABLE_HOSTED_MODULES=false` in `.env.example` and unconfigured clones).
- Backward-compatible auto-enable when neither explicit flag is set AND a real
  non-placeholder `AIM_GATEWAY_SIGNING_SECRET` or legacy `LEADDEED_DOWNLOAD_SIGNING_SECRET`
  is configured in `.env`.
- Explicit `AIM_ENABLE_HOSTED_MODULES=false` (or `AIM_ENABLE_ANALYST_MODULES=false` /
  `AIM_ENABLE_LEADDEED_MODULES=false`) always forces hosted/business routes OFF (`HTTP 404`).
"""

from __future__ import annotations

import os
from typing import Mapping

from fastapi import HTTPException

PLACEHOLDER_GATEWAY_SECRETS = frozenset({
    "",
    "aim_connect_generate-a-64-char-hex-string-here",
    "generate-a-64-char-hex-string-here",
    "changeme",
    "replace_me",
    "your_secret_here",
})

_FLAG_KEYS = (
    "AIM_ENABLE_HOSTED_MODULES",
    "AIM_ENABLE_ANALYST_MODULES",
    "AIM_ENABLE_LEADDEED_MODULES",
)


def is_hosted_modules_enabled(env: Mapping[str, str] | None = None) -> bool:
    source = os.environ if env is None else env
    for key in _FLAG_KEYS:
        raw = source.get(key)
        if raw is not None and raw.strip() != "":
            val = raw.strip().lower()
            if val in ("1", "true", "yes", "on"):
                return True
            if val in ("0", "false", "no", "off"):
                return False

    # Backward-compatible fallback for existing gateway/LeadDeeds deployments with real secrets
    gw_secret = (source.get("AIM_GATEWAY_SIGNING_SECRET") or "").strip()
    if gw_secret and gw_secret not in PLACEHOLDER_GATEWAY_SECRETS:
        return True
    legacy_secret = (source.get("LEADDEED_DOWNLOAD_SIGNING_SECRET") or "").strip()
    if legacy_secret and legacy_secret not in PLACEHOLDER_GATEWAY_SECRETS:
        return True
    return False


ALLOWED_PUBLIC_TUI_PURPOSES = frozenset({"web-session", "tui-session"})


def is_public_tui_ws_enabled(env: Mapping[str, str] | None = None) -> bool:
    """Return True only when legacy Mode B TUI WebSocket / Grok OAuth / Fleet sub-sessions are explicitly enabled (#372 / CONN-028)."""
    source = os.environ if env is None else env
    if not is_hosted_modules_enabled(source):
        return False
    raw = (source.get("AIM_ENABLE_PUBLIC_TUI_WS") or "").strip().lower()
    return raw in ("1", "true", "yes", "on")


def is_bwrap_unshare_net_enabled(env: Mapping[str, str] | None = None) -> bool:
    """Return True when AIM_BWRAP_UNSHARE_NET=true isolates sandbox network namespaces (#372 / CONN-028)."""
    source = os.environ if env is None else env
    raw = (source.get("AIM_BWRAP_UNSHARE_NET") or "").strip().lower()
    return raw in ("1", "true", "yes", "on")


def is_jwt_purpose_required(env: Mapping[str, str] | None = None) -> bool:
    """Return True when AIM_REQUIRE_JWT_PURPOSE=true rejects gateway JWTs missing a `p` claim (#374)."""
    source = os.environ if env is None else env
    raw = (source.get("AIM_REQUIRE_JWT_PURPOSE") or "").strip().lower()
    return raw in ("1", "true", "yes", "on")


def require_hosted_modules_enabled() -> None:
    if not is_hosted_modules_enabled():
        raise HTTPException(
            status_code=404,
            detail="Hosted/business modules are disabled by default (set AIM_ENABLE_HOSTED_MODULES=true to enable).",
        )
