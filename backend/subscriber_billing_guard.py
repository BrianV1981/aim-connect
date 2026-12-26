"""Layer-2 Subscriber Billing, Active-Registry & ToS Entitlement Guard for aim-connect (Issue #797 / LD-107).

Enforces 1:1 lockstep with `aim-ld/scripts/core/billing_entitlement.py` and `aim-mcp/billing_guard.py`:
- Rejects expired `PILOT_FREE`, `CANCELED` (past `current_period_end`), `PAST_DUE` (past `grace_until`),
  `PAUSED`, and `SUSPENDED` (`402`), even on 365-day `ai-database` tokens or inbound `@agents` emails.
- Hard `SUSPENDED` strictly overrides `admin_comp_override` and `admin_extension_until`.
- Child seats inherit parent billing lockouts via `registry.json` (`0` `LEGACY_ACTIVE` bypass).
- Decommissioned `legacy_emails` and inactive operators fail closed (`403`).
- Verifies current Terms of Service (`2026-12-11-v2.3-mtm`) in `public.users` (`403`).
- Preserves Read-Safe Admin Mirror (`ro=true`) for read-only inspection.
- Fails closed (`503`) if `SUPABASE_URL` / `SUPABASE_SERVICE_ROLE_KEY` is missing or unreachable.
"""
from __future__ import annotations

import json
import math
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import httpx
from fastapi import HTTPException

DEFAULT_ADMIN_EMAILS: frozenset[str] = frozenset()
INACTIVE_OPERATOR_STATUSES = frozenset(
    {"paused", "disabled", "archived", "suspended", "decommissioned", "revoked"}
)
CURRENT_TOS_VERSION = "2026-12-11-v2.3-mtm"
JOSHUA_STANDARD_MONTHLY_QUOTA = 250
JOSHUA_POWER_PACK_MONTHLY_QUOTA = 2000
DEFAULT_CACHE_TTL_SEC = 60.0

_BILLING_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_REGISTRY_CACHE: dict[str, Any] | None = None
_REGISTRY_MTIME: float | None = None
_DEFAULT_ROW_FETCHER: Callable[[str], Any] | None = None


def clear_billing_cache() -> None:
    global _REGISTRY_CACHE, _REGISTRY_MTIME
    _BILLING_CACHE.clear()
    _REGISTRY_CACHE = None
    _REGISTRY_MTIME = None


def set_default_row_fetcher_for_tests(fetcher: Callable[[str], Any] | None) -> None:
    """Hermetic unit-test hook (never configured in production runtime)."""
    global _DEFAULT_ROW_FETCHER
    _DEFAULT_ROW_FETCHER = fetcher


def _admin_email_set() -> set[str]:
    admins = set(DEFAULT_ADMIN_EMAILS)
    for env_key in ("LEADDEED_ADMIN_EMAILS", "AIM_ADMIN_CLI_EMAILS"):
        raw = os.environ.get(env_key) or ""
        for part in raw.split(","):
            cleaned = part.strip().lower()
            if cleaned:
                admins.add(cleaned)
    return admins


def is_truthy_ro_claim(payload: dict[str, Any] | None) -> bool:
    if not isinstance(payload, dict):
        return False
    raw = payload.get("ro")
    if raw is True:
        return True
    if isinstance(raw, (int, float)) and raw == 1:
        return True
    if isinstance(raw, str) and raw.strip().lower() in ("1", "true", "yes"):
        return True
    return False


def _is_inactive_operator_status(status: Any) -> bool:
    return str(status or "").strip().lower() in INACTIVE_OPERATOR_STATUSES


def _resolve_default_registry_path() -> Path | None:
    env_ld = (os.environ.get("AIM_LD_ROOT") or "").strip()
    candidates: list[Path] = []
    if env_ld:
        candidates.append(Path(env_ld) / "data" / "operators" / "registry.json")
    env_scripts = (os.environ.get("AIM_LD_SCRIPTS") or "").strip()
    if env_scripts:
        candidates.append(Path(env_scripts).resolve().parent / "data" / "operators" / "registry.json")
    connect_root = Path(__file__).resolve().parents[1]
    candidates.append(connect_root.parent / "aim-ld" / "data" / "operators" / "registry.json")
    candidates.append(Path.home() / "aim-ld" / "data" / "operators" / "registry.json")
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def load_operators_registry(path: Path | None = None) -> dict[str, Any]:
    global _REGISTRY_CACHE, _REGISTRY_MTIME
    reg_path = path if path is not None else _resolve_default_registry_path()
    if reg_path is None or not reg_path.is_file():
        return {"operators": {}}
    try:
        mtime = reg_path.stat().st_mtime
        if path is None and _REGISTRY_CACHE is not None and _REGISTRY_MTIME == mtime:
            return _REGISTRY_CACHE
        data = json.loads(reg_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {"operators": {}}
        data.setdefault("operators", {})
        if path is None:
            _REGISTRY_CACHE = data
            _REGISTRY_MTIME = mtime
        return data
    except Exception:
        return {"operators": {}}


def resolve_operator_seat_context(
    email: str,
    *,
    registry: dict[str, Any] | None = None,
) -> tuple[list[str], bool]:
    """Return `(parent_emails, is_inactive_or_legacy)` for `email`."""
    clean_email = (email or "").strip().lower()
    if not clean_email:
        return [], False

    reg = registry if registry is not None else load_operators_registry()
    operators = (reg or {}).get("operators") or {}
    if not isinstance(operators, dict):
        return [], False

    matched_meta: dict[str, Any] | None = None
    matched_oid = ""
    matched_inactive_or_legacy = False

    for oid, meta in operators.items():
        if not isinstance(meta, dict):
            continue
        active_emails = [
            str(e or "").strip().lower()
            for e in (meta.get("emails") or [])
            if str(e or "").strip()
        ]
        if clean_email in active_emails:
            if _is_inactive_operator_status(meta.get("status")):
                matched_inactive_or_legacy = True
                continue
            matched_oid = str(oid)
            matched_meta = meta
            break

    if matched_meta is None:
        for meta in operators.values():
            if not isinstance(meta, dict):
                continue
            legacy_emails = [
                str(e or "").strip().lower()
                for e in (meta.get("legacy_emails") or [])
                if str(e or "").strip()
            ]
            if clean_email in legacy_emails:
                matched_inactive_or_legacy = True
                break
        return [], matched_inactive_or_legacy

    parent_id = str(matched_meta.get("parent_operator_id") or matched_oid).strip()
    parent_meta = operators.get(parent_id) if isinstance(operators.get(parent_id), dict) else None
    if parent_meta and _is_inactive_operator_status(parent_meta.get("status")):
        return [], True

    parent_emails: list[str] = []
    if parent_meta:
        for pe in parent_meta.get("emails") or []:
            clean_pe = str(pe or "").strip().lower()
            if clean_pe and clean_pe != clean_email and clean_pe not in parent_emails:
                parent_emails.append(clean_pe)
    elif matched_oid == parent_id:
        for pe in matched_meta.get("emails") or []:
            clean_pe = str(pe or "").strip().lower()
            if clean_pe and clean_pe != clean_email and clean_pe not in parent_emails:
                parent_emails.append(clean_pe)

    return parent_emails, False


def compute_joshua_monthly_quota(
    *,
    power_pack_active: bool = False,
    bonus_queries: int = 0,
    seat_count: int = 1,
) -> int:
    seats = max(1, int(seat_count or 1))
    base = JOSHUA_POWER_PACK_MONTHLY_QUOTA if power_pack_active else JOSHUA_STANDARD_MONTHLY_QUOTA
    return (base * seats) + max(0, int(bonus_queries or 0))


def _parse_iso_utc(raw: Any) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    s = str(raw).strip()
    if not s:
        return None
    try:
        dt_val = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt_val if dt_val.tzinfo else dt_val.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def evaluate_billing_row(
    email: str,
    row: dict[str, Any] | None,
    *,
    now: datetime | None = None,
    parent_row: dict[str, Any] | None = None,
    billing_rows: dict[str, dict[str, Any]] | None = None,
    registry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    clean_email = (email or "").strip().lower()
    ts_now = now or datetime.now(timezone.utc)
    admins = _admin_email_set()

    effective_parent_row = parent_row
    is_inactive_or_legacy = False
    if clean_email and clean_email not in admins:
        parent_emails, is_inactive_or_legacy = resolve_operator_seat_context(
            clean_email, registry=registry
        )
        if not is_inactive_or_legacy and effective_parent_row is None and billing_rows:
            for pe in parent_emails:
                cand = billing_rows.get(pe)
                if not cand:
                    continue
                if effective_parent_row is None:
                    effective_parent_row = cand
                else:
                    cand_ent = evaluate_billing_row(clean_email, cand, now=ts_now, registry={"operators": {}})
                    if not cand_ent.get("has_active_data_access"):
                        effective_parent_row = cand
                        break

    if clean_email not in admins and is_inactive_or_legacy:
        return {
            "email": clean_email,
            "status": "PAUSED",
            "has_active_data_access": False,
            "can_access_billing": True,
            "is_pilot_pending_first_login": False,
            "reason": "operator_inactive_or_legacy",
            "http_status": 403,
            "joshua_power_pack_active": False,
            "joshua_bonus_queries": 0,
            "joshua_monthly_quota": JOSHUA_STANDARD_MONTHLY_QUOTA,
        }

    if clean_email not in admins and effective_parent_row is not None:
        if row is not None and str(row.get("billing_status") or "").strip().upper() == "SUSPENDED":
            pass
        else:
            parent_ent = evaluate_billing_row(
                clean_email,
                effective_parent_row,
                now=ts_now,
                registry={"operators": {}},
            )
            if row is None or not parent_ent.get("has_active_data_access"):
                return parent_ent

    power_pack = bool((row or {}).get("joshua_power_pack_active"))
    bonus_queries = max(0, int((row or {}).get("joshua_bonus_queries") or 0))
    seat_count = max(1, int((row or {}).get("seat_count") or 1))
    quota_limit = compute_joshua_monthly_quota(
        power_pack_active=power_pack,
        bonus_queries=bonus_queries,
        seat_count=seat_count,
    )
    quota_fields = {
        "joshua_power_pack_active": power_pack,
        "joshua_bonus_queries": bonus_queries,
        "joshua_monthly_quota": quota_limit,
    }

    if clean_email in admins:
        return {
            "email": clean_email,
            "status": "ADMIN",
            "has_active_data_access": True,
            "can_access_billing": True,
            "is_pilot_pending_first_login": False,
            "reason": "admin_account",
            **quota_fields,
        }

    if not row:
        return {
            "email": clean_email,
            "status": "LEGACY_ACTIVE",
            "has_active_data_access": True,
            "can_access_billing": True,
            "is_pilot_pending_first_login": False,
            "reason": "grandfathered_no_billing_row",
            **quota_fields,
        }

    status = str(row.get("billing_status") or "PAUSED").strip().upper()

    if status == "SUSPENDED":
        return {
            "email": clean_email,
            "status": "SUSPENDED",
            "has_active_data_access": False,
            "can_access_billing": True,
            "is_pilot_pending_first_login": False,
            "reason": "account_suspended",
            "http_status": 402,
            **quota_fields,
        }

    if bool(row.get("admin_comp_override")) or status == "ADMIN_COMP":
        return {
            "email": clean_email,
            "status": "ADMIN_COMP" if status == "ADMIN_COMP" else status,
            "has_active_data_access": True,
            "can_access_billing": True,
            "is_pilot_pending_first_login": False,
            "reason": "admin_comp_override",
            **quota_fields,
        }

    pilot_started = _parse_iso_utc(row.get("pilot_started_at"))
    pilot_exp = _parse_iso_utc(row.get("pilot_expires_at"))
    pilot_duration_days = row.get("pilot_duration_days")
    period_end = _parse_iso_utc(row.get("current_period_end"))
    grace_until = _parse_iso_utc(row.get("grace_until"))
    admin_ext_until = _parse_iso_utc(row.get("admin_extension_until"))
    is_pilot_pending = status == "PILOT_FREE" and pilot_started is None and pilot_exp is None

    if status != "SUSPENDED" and admin_ext_until is not None and admin_ext_until > ts_now:
        return {
            "email": clean_email,
            "status": status,
            "has_active_data_access": True,
            "can_access_billing": True,
            "is_pilot_pending_first_login": is_pilot_pending,
            "admin_extension_until": admin_ext_until.isoformat(),
            "reason": "admin_extension_active",
            **quota_fields,
        }

    if status == "ACTIVE":
        return {
            "email": clean_email,
            "status": "ACTIVE",
            "has_active_data_access": True,
            "can_access_billing": True,
            "is_pilot_pending_first_login": False,
            "reason": "subscription_active",
            **quota_fields,
        }

    if status == "PILOT_FREE":
        raw_pilot_exp = row.get("pilot_expires_at")
        has_raw_pilot_exp = raw_pilot_exp is not None and str(raw_pilot_exp).strip() != ""
        if has_raw_pilot_exp and pilot_exp is None:
            return {
                "email": clean_email,
                "status": "PAUSED",
                "has_active_data_access": False,
                "can_access_billing": True,
                "is_pilot_pending_first_login": False,
                "reason": "pilot_expired",
                "http_status": 402,
                **quota_fields,
            }
        if is_pilot_pending:
            return {
                "email": clean_email,
                "status": "PILOT_FREE",
                "has_active_data_access": True,
                "can_access_billing": True,
                "is_pilot_pending_first_login": True,
                "pilot_duration_days": int(pilot_duration_days) if pilot_duration_days else 30,
                "reason": "pilot_pending_first_login",
                **quota_fields,
            }
        if pilot_exp is None or pilot_exp > ts_now:
            return {
                "email": clean_email,
                "status": "PILOT_FREE",
                "has_active_data_access": True,
                "can_access_billing": True,
                "is_pilot_pending_first_login": False,
                "reason": "pilot_active",
                **quota_fields,
            }
        return {
            "email": clean_email,
            "status": "PAUSED",
            "has_active_data_access": False,
            "can_access_billing": True,
            "is_pilot_pending_first_login": False,
            "reason": "pilot_expired",
            "http_status": 402,
            **quota_fields,
        }

    if status == "CANCELED":
        if period_end is not None and period_end > ts_now:
            return {
                "email": clean_email,
                "status": "CANCELED",
                "has_active_data_access": True,
                "can_access_billing": True,
                "is_pilot_pending_first_login": False,
                "reason": "canceled_active_through_period_end",
                **quota_fields,
            }
        return {
            "email": clean_email,
            "status": "CANCELED",
            "has_active_data_access": False,
            "can_access_billing": True,
            "is_pilot_pending_first_login": False,
            "reason": "subscription_canceled",
            "http_status": 402,
            **quota_fields,
        }

    if status == "PAST_DUE":
        if grace_until is not None and grace_until > ts_now:
            return {
                "email": clean_email,
                "status": "PAST_DUE",
                "has_active_data_access": True,
                "can_access_billing": True,
                "is_pilot_pending_first_login": False,
                "reason": "past_due_within_grace",
                **quota_fields,
            }
        return {
            "email": clean_email,
            "status": "PAST_DUE",
            "has_active_data_access": False,
            "can_access_billing": True,
            "is_pilot_pending_first_login": False,
            "reason": "payment_past_due",
            "http_status": 402,
            **quota_fields,
        }

    return {
        "email": clean_email,
        "status": status if status in ("PAUSED", "SUSPENDED") else "PAUSED",
        "has_active_data_access": False,
        "can_access_billing": True,
        "is_pilot_pending_first_login": False,
        "reason": "account_suspended" if status == "SUSPENDED" else "account_paused",
        "http_status": 402,
        **quota_fields,
    }


def _supabase_credentials() -> tuple[str, str]:
    url = (
        os.environ.get("SUPABASE_URL")
        or os.environ.get("NEXT_PUBLIC_SUPABASE_URL")
        or ""
    ).strip().rstrip("/")
    key = (
        os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
        or os.environ.get("SUPABASE_SECRET_KEY")
        or ""
    ).strip()
    return url, key


def _fetch_billing_row_sync(clean_email: str) -> dict[str, Any] | None:
    base_url, key = _supabase_credentials()
    if not base_url or not key:
        raise RuntimeError("Missing SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY")
    headers = {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }
    params = {
        "select": (
            "email,billing_status,seat_count,pilot_duration_days,pilot_started_at,pilot_expires_at,"
            "current_period_end,cancel_at_period_end,grace_until,admin_comp_override,"
            "admin_extension_until,joshua_power_pack_active,joshua_bonus_queries"
        ),
        "email": f"eq.{clean_email}",
        "limit": "1",
    }
    with httpx.Client(timeout=8.0) as client:
        resp = client.get(f"{base_url}/rest/v1/subscriber_billing", params=params, headers=headers)
        resp.raise_for_status()
        rows = resp.json()
        return rows[0] if isinstance(rows, list) and rows else None


def _fetch_user_tos_accepted_sync(clean_email: str) -> bool:
    if clean_email in _admin_email_set():
        return True
    base_url, key = _supabase_credentials()
    if not base_url or not key:
        raise RuntimeError("Missing SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY")
    headers = {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }
    params = {
        "select": "email,tos_accepted_at,tos_version",
        "email": f"eq.{clean_email}",
        "order": "tos_accepted_at.desc.nullslast",
        "limit": "1",
    }
    with httpx.Client(timeout=8.0) as client:
        resp = client.get(f"{base_url}/rest/v1/users", params=params, headers=headers)
        resp.raise_for_status()
        rows = resp.json()
        if isinstance(rows, list) and rows:
            r = rows[0]
            return bool(r.get("tos_accepted_at")) and str(r.get("tos_version") or "") == CURRENT_TOS_VERSION
        return False


def check_subscriber_billing_access_sync(
    email: str,
    *,
    read_only: bool = False,
    row_fetcher: Callable[[str], Any] | None = None,
    cache_ttl_sec: float | None = None,
) -> dict[str, Any]:
    clean_email = (email or "").strip().lower()
    if not clean_email:
        return {
            "email": "",
            "status": "PAUSED",
            "has_active_data_access": False,
            "reason": "missing_email",
            "http_status": 401,
        }

    if read_only:
        return {
            "email": clean_email,
            "status": "MIRROR_RO",
            "has_active_data_access": True,
            "can_access_billing": True,
            "read_only_mirror": True,
            "reason": "admin_mirror_readonly",
            "joshua_power_pack_active": False,
            "joshua_bonus_queries": 0,
            "joshua_monthly_quota": JOSHUA_STANDARD_MONTHLY_QUOTA,
        }

    if clean_email in _admin_email_set():
        return evaluate_billing_row(clean_email, None, registry={"operators": {}})

    reg = load_operators_registry()
    parent_emails, is_inactive_or_legacy = resolve_operator_seat_context(
        clean_email, registry=reg
    )
    if is_inactive_or_legacy:
        return {
            "email": clean_email,
            "status": "PAUSED",
            "has_active_data_access": False,
            "can_access_billing": True,
            "reason": "operator_inactive_or_legacy",
            "http_status": 403,
        }

    ttl = (
        float(os.environ.get("AIM_BILLING_CACHE_TTL_SEC") or DEFAULT_CACHE_TTL_SEC)
        if cache_ttl_sec is None
        else float(cache_ttl_sec)
    )
    now_mono = time.monotonic()
    cached = _BILLING_CACHE.get(clean_email)
    if cached is not None and (now_mono - cached[0]) < ttl:
        return cached[1]

    effective_fetcher = row_fetcher or _DEFAULT_ROW_FETCHER
    base_url, key = _supabase_credentials()
    if effective_fetcher is None and (not base_url or not key):
        return {
            "email": clean_email,
            "status": "BILLING_UNAVAILABLE",
            "has_active_data_access": False,
            "can_access_billing": True,
            "reason": "billing_config_missing",
            "http_status": 503,
        }

    try:
        fetch_fn = effective_fetcher or _fetch_billing_row_sync

        def _invoke(em: str) -> tuple[dict[str, Any] | None, bool | None]:
            raw = fetch_fn(em)
            if isinstance(raw, dict) and ("row" in raw or "tos_accepted" in raw):
                return raw.get("row"), (
                    bool(raw["tos_accepted"]) if "tos_accepted" in raw else None
                )
            return raw, None

        own_row, explicit_tos = _invoke(clean_email)
        billing_rows: dict[str, dict[str, Any]] = {}
        if own_row:
            billing_rows[clean_email] = own_row
        for pe in parent_emails:
            p_row, _ = _invoke(pe)
            if p_row:
                billing_rows[pe] = p_row

        ent = evaluate_billing_row(
            clean_email,
            own_row,
            billing_rows=billing_rows,
            registry=reg,
        )
        if ent.get("has_active_data_access"):
            if explicit_tos is not None:
                tos_ok = explicit_tos
            elif effective_fetcher is None:
                tos_ok = _fetch_user_tos_accepted_sync(clean_email)
            else:
                tos_ok = True
            if not tos_ok:
                ent = {
                    **ent,
                    "status": "TOS_REQUIRED",
                    "has_active_data_access": False,
                    "tos_required": True,
                    "reason": "tos_acceptance_required",
                    "http_status": 403,
                }
        _BILLING_CACHE[clean_email] = (now_mono, ent)
        return ent
    except Exception:
        return {
            "email": clean_email,
            "status": "BILLING_UNAVAILABLE",
            "has_active_data_access": False,
            "can_access_billing": True,
            "reason": "billing_backend_unavailable",
            "http_status": 503,
        }


def _portal_base_url() -> str:
    return (os.environ.get("AIM_PORTAL_URL") or "").strip().rstrip("/")


def enforce_subscriber_entitlement_sync(
    email: str,
    *,
    read_only: bool = False,
) -> dict[str, Any]:
    ent = check_subscriber_billing_access_sync(email, read_only=read_only)
    if ent.get("has_active_data_access"):
        return ent
    reason = str(ent.get("reason") or "account_paused")
    code = int(
        ent.get("http_status")
        or (403 if reason in ("tos_acceptance_required", "operator_inactive_or_legacy") else 402)
    )
    portal_url = _portal_base_url()
    if code == 503:
        detail = "Service temporarily unavailable while verifying subscription entitlement."
    elif reason == "tos_acceptance_required":
        tos_hint = f" at {portal_url}/dashboard" if portal_url else ""
        detail = f"Terms of Service acceptance required. Sign in{tos_hint} to accept current terms."
    elif reason == "operator_inactive_or_legacy":
        detail = "This operator seat has been deactivated or replaced."
    else:
        bill_hint = f" Reactivate at {portal_url}/dashboard/account#billing" if portal_url else ""
        detail = f"Payment Required: Subscription inactive ({ent.get('status', 'PAUSED')}).{bill_hint}"
    raise HTTPException(status_code=code, detail=detail)


async def aenforce_subscriber_entitlement(
    email: str,
    *,
    read_only: bool = False,
) -> dict[str, Any]:
    import asyncio

    return await asyncio.to_thread(
        enforce_subscriber_entitlement_sync,
        email,
        read_only=read_only,
    )
