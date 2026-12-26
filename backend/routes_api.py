import logging
import os
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query

from dashboard_jwt import verify_dashboard_jwt
from main import AGENT_WORKSPACES_DIR, AIM_CONNECT_ROOT

router = APIRouter(prefix="/api/v1", tags=["api"])
logger = logging.getLogger("aim-connect")

ALLOWED_API_PURPOSES = frozenset({"ai-analyst", "mcp-access", "web-session", "ai-database"})


def verify_vercel_jwt(authorization: str = Header(None)) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Bearer token")

    token = authorization[len("Bearer "):].strip()
    payload = verify_dashboard_jwt(token)
    purpose = str(payload.get("p") or "").strip()
    if purpose and purpose not in ALLOWED_API_PURPOSES:
        raise HTTPException(status_code=401, detail="Invalid token purpose")
    from subscriber_billing_guard import enforce_subscriber_entitlement_sync, is_truthy_ro_claim

    clean_email = str(payload["e"]).strip().lower()
    enforce_subscriber_entitlement_sync(clean_email, read_only=is_truthy_ro_claim(payload))
    return clean_email


def verify_leads_jwt(authorization: str = Header(None)) -> tuple[str, bool]:
    """Strict Mode B leads endpoint verifier requiring an explicit allowed JWT 'p' purpose claim (#353, #797 P0-01)."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Bearer token")
    token = authorization[len("Bearer "):].strip()
    payload = verify_dashboard_jwt(token)
    purpose = str(payload.get("p") or "").strip()
    if not purpose or purpose not in ALLOWED_API_PURPOSES:
        raise HTTPException(status_code=401, detail="Token missing required purpose claim")
    from subscriber_billing_guard import enforce_subscriber_entitlement_sync, is_truthy_ro_claim

    clean_email = str(payload["e"]).strip().lower()
    is_ro = is_truthy_ro_claim(payload)
    enforce_subscriber_entitlement_sync(clean_email, read_only=is_ro)
    return clean_email, is_ro


def get_operator_db_path(email: str) -> str:
    from ws_handler import resolve_workspace_id_for_email

    workspace_id = resolve_workspace_id_for_email(email)
    return os.path.join(AGENT_WORKSPACES_DIR, f"agent-{workspace_id}", "shared_database", "joshua.db")


@router.get("/leads")
def get_leads(
    limit: int = Query(100, ge=1, le=150),
    priority_class: Optional[str] = Query(None, description="Filter by priority class (e.g., 'MULTI_HIT:%')"),
    auth_ctx: tuple[str, bool] = Depends(verify_leads_jwt),
):
    """Return subscriber-safe leads enforcing Layer-2 billing/ToS, SAFE_MASTER_COLUMNS, muted!='1', and monthly metering (#353, #797)."""
    from routes_joshua_analyst import (
        _get_table_columns,
        execute_safe_joshua_sql,
        reserve_or_increment_turn,
    )
    from ws_handler import resolve_workspace_id_for_email

    operator_email, is_ro = auth_ctx if isinstance(auth_ctx, tuple) else (str(auth_ctx), False)
    workspace_id = resolve_workspace_id_for_email(operator_email)
    ws_dir = Path(AGENT_WORKSPACES_DIR) / f"agent-{workspace_id}"
    db_path = ws_dir / "shared_database" / "joshua.db"
    if not db_path.is_file():
        raise HTTPException(status_code=404, detail="Database not found for this operator")

    # Enforce the seat's monthly query budget before returning lead rows (#353); Read-Safe Mirror never mutates usage
    if not is_ro:
        reserve_or_increment_turn(
            ws_dir,
            workspace_id,
            operator_email,
            is_byok=False,
            check_only=False,
        )

    cols_lc = {c.lower() for c in _get_table_columns(db_path, "master_leads")}
    query = "SELECT * FROM master_leads"
    params: list[object] = []
    if priority_class:
        if "%" in priority_class:
            query += " WHERE priority_class LIKE ?"
        else:
            query += " WHERE priority_class = ?"
        params.append(priority_class)

    if "date_discovered" in cols_lc:
        query += " ORDER BY date_discovered DESC"
    query += " LIMIT ?"
    params.append(limit)

    res = execute_safe_joshua_sql(
        db_path,
        query,
        raw_user_query=True,
        params=tuple(params),
        max_rows=limit,
    )
    if not res.get("ok"):
        raise HTTPException(status_code=500, detail=res.get("error") or "Database query failed")

    rows = res.get("rows") or []
    return {
        "data": rows,
        "meta": {
            "total_returned": len(rows),
            "operator": operator_email,
        },
    }
