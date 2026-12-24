"""Read-only SQLite guard, SAFE_MASTER_COLUMNS allowlists, and Google Maps helpers (#404 Phase 1)."""

from __future__ import annotations

import os
from pathlib import Path
import re
import sqlite3
import time
from typing import Any
import urllib.parse

MAX_SQL_LIMIT = 150
DEFAULT_SQL_TIMEOUT_MS = 2500

# Subscriber column allowlist (identical to aim-mcp SAFE_MASTER_COLUMNS; #586 exposes
# full public-record module provenance, permit fields, and raw column names while
# keeping internal system flags like muted, operator_email, pf_*, and audit_* hidden).
SAFE_MASTER_COLUMNS: tuple[str, ...] = (
    # Identity & Geography
    "business_name",
    "entity_name",
    "address",
    "canonical_address",
    "mailing_address",
    "city",
    "state",
    "zip",
    "county",
    "entity_key",
    # Module & Provenance
    "contract_name",
    "source",
    "source_feed",
    "source_provenance",
    "priority_class",
    "total_signals",
    "signal_type",
    "status",
    "entity_source",
    "co_tenant_count",
    "is_shared_address",
    "last_signal_increase_date",
    # Principals, Contacts & Socials
    "owner_name",
    "owner_title",
    "contact_role",
    "corp_officer1_name",
    "corp_officer1_title",
    "officer1_name",
    "officer1_title",
    "officer2_name",
    "secondary_contacts",
    "candidate_contacts",
    "owner_profile",
    "bio_url",
    "contact_phone",
    "primary_phone",
    "secondary_phone",
    "phone",
    "contact_email",
    "email",
    "website_url",
    "website",
    "website_status",
    "linkedin_url",
    "facebook_url",
    "instagram_url",
    "yelp_url",
    "tiktok_url",
    "signal_date_owner_contact",
    # Permits
    "recent_permit",
    "permits_permit_number",
    "permits_type",
    "permits_description",
    "permits_est_cost",
    "permits_contractor",
    "signal_date_permits",
    "issue_date",
    "permit_number",
    "permit_type",
    "description",
    "estimated_cost",
    "contractor",
    "permit_status",
    "permit_segment",
    "permit_dedupe_key",
    # DBPR / ABT / FIC / CORP / UCC / LoopNet / News
    "dbpr_match",
    "dbpr_license_number",
    "dbpr_license_type",
    "dbpr_application_type",
    "dbpr_rank",
    "dbpr_primary_status",
    "dbpr_secondary_status",
    "dbpr_seats",
    "signal_date_dbpr",
    "license_number",
    "licensee_name",
    "application_number",
    "application_type",
    "approval_date",
    "abt_match",
    "abt_license_number",
    "abt_license_type",
    "abt_series",
    "abt_series_class",
    "abt_action_code",
    "abt_action_description",
    "signal_date_abt",
    "series",
    "series_class",
    "action_code",
    "action_description",
    "activity_date",
    "sunbiz_fic_match",
    "fic_document_number",
    "fic_event_type",
    "fic_status",
    "fic_dor_use_code",
    "fic_dor_description",
    "fic_structure_type",
    "signal_date_fic",
    "corp_match",
    "corp_doc_number",
    "corp_filing_type",
    "corp_status",
    "corp_ra_name",
    "signal_date_corp",
    "document_number",
    "filing_type",
    "file_date",
    "ra_name",
    "registered_agent_name",
    "ucc_match",
    "ucc_filing_number",
    "ucc_secured_party",
    "ucc_debtor_name",
    "ucc_collateral",
    "ucc_filing_status",
    "signal_date_ucc",
    "active_on_loopnet",
    "recently_removed",
    "loopnet_property_type",
    "loopnet_submarket",
    "loopnet_asking_rate",
    "loopnet_square_footage",
    "broker_name",
    "agent_name",
    "first_seen",
    "last_seen",
    "removed_date",
    "url",
    "signal_date_loopnet",
    "news_match",
    "news_source",
    "news_headline",
    "news_url",
    "news_address_quality",
    "signal_date_news",
    # Property, Water & Scoring Metadata
    "anticipated_opening",
    "feed_summary",
    "seats",
    "price",
    "property_type",
    "dor_use_code",
    "dor_description",
    "lnd_sqfoot",
    "sales_angle",
    "consultant_pitch",
    "capacity_mgd",
    "expiration_date",
    "impacted_utility",
    "lead_score",
    "conviction_score",
    "conviction_tier",
    "conviction_factors",
    "signal_modules",
    "date_discovered",
    "last_updated_date",
)

SAFE_MASTER_COLUMNS_SET = frozenset(c.lower() for c in SAFE_MASTER_COLUMNS)
RAW_QUERY_ALLOWED_MASTER_COLUMNS = SAFE_MASTER_COLUMNS_SET | {"muted", "in_contract_territory"}
SAFE_DOSSIER_COLUMNS_SET = frozenset({"date", "markdown_content"})
RAW_QUERY_ALLOWED_DOSSIER_COLUMNS = SAFE_DOSSIER_COLUMNS_SET | {"emailed"}

SAFE_WATER_ORG_COLUMNS_SET = frozenset(
    {
        "org_id",
        "org_name",
        "entity_type",
        "county",
        "city",
        "zip",
        "address",
        "official_website",
        "official_phone",
        "emergency_phone",
        "permit_count",
        "verification_status",
        "contact_count",
    }
)
SAFE_WATER_CONTACT_COLUMNS_SET = frozenset(
    {
        "org_id",
        "org_name",
        "county",
        "city",
        "contact_rank",
        "full_name",
        "role_title",
        "department",
        "email",
        "phone",
        "linkedin_url",
        "bio_summary",
        "source_url",
        "source_type",
    }
)

ALLOWED_TABLES = frozenset(
    {
        "master_leads",
        "daily_dossiers",
        "water_crm_organizations",
        "water_crm_contacts",
    }
)

_ALLOWED_SQLITE_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
}
if hasattr(sqlite3, "SQLITE_RECURSIVE"):
    _ALLOWED_SQLITE_ACTIONS.add(sqlite3.SQLITE_RECURSIVE)


def _is_recursive_sql_allowed() -> bool:
    raw = (os.environ.get("AIM_JOSHUA_ALLOW_RECURSIVE_SQL") or "").strip().lower()
    return raw in ("1", "true", "yes", "on")


def _get_sql_timeout_ms() -> int:
    raw = (os.environ.get("AIM_JOSHUA_SQL_TIMEOUT_MS") or "").strip()
    if not raw:
        return DEFAULT_SQL_TIMEOUT_MS
    try:
        return max(5, min(60_000, int(raw)))
    except ValueError:
        return DEFAULT_SQL_TIMEOUT_MS


def _make_sqlite_authorizer(raw_user_query: bool):
    allow_recursive = (not raw_user_query) or _is_recursive_sql_allowed()
    recursive_action = getattr(sqlite3, "SQLITE_RECURSIVE", None)

    def _authorizer(
        action: int,
        arg1: str | None,
        arg2: str | None,
        dbname: str | None,
        source: str | None,
    ) -> int:
        if recursive_action is not None and action == recursive_action and not allow_recursive:
            return sqlite3.SQLITE_DENY
        if action not in _ALLOWED_SQLITE_ACTIONS:
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_FUNCTION:
            fn = (arg2 or "").lower()
            if fn in {"load_extension", "fts3_tokenizer"}:
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ:
            tbl = (arg1 or "").lower()
            col = (arg2 or "").lower()
            if tbl.startswith("sqlite_") or tbl not in ALLOWED_TABLES:
                return sqlite3.SQLITE_DENY
            if raw_user_query and col:
                if tbl == "master_leads" and col not in RAW_QUERY_ALLOWED_MASTER_COLUMNS:
                    return sqlite3.SQLITE_IGNORE
                if tbl == "daily_dossiers" and col not in RAW_QUERY_ALLOWED_DOSSIER_COLUMNS:
                    return sqlite3.SQLITE_IGNORE
                if tbl == "water_crm_organizations" and col not in SAFE_WATER_ORG_COLUMNS_SET:
                    return sqlite3.SQLITE_IGNORE
                if tbl == "water_crm_contacts" and col not in SAFE_WATER_CONTACT_COLUMNS_SET:
                    return sqlite3.SQLITE_IGNORE
        return sqlite3.SQLITE_OK

    return _authorizer


def _get_table_columns(db_path: Path, table_name: str) -> set[str]:
    if table_name not in ALLOWED_TABLES or not db_path.is_file() or db_path.stat().st_size == 0:
        return set()
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?",
                (table_name,),
            ).fetchall()
        }
        if table_name not in tables:
            return set()
        return {
            str(row[1])
            for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()
        }
    finally:
        conn.close()


def build_google_maps_url(
    *,
    business_name: Any = "",
    address: Any = "",
    city: Any = "",
    state: Any = "",
    zip_code: Any = "",
) -> str:
    b = str(business_name or "").strip()
    a = str(address or "").strip()
    c = str(city or "").strip()
    s = str(state or "").strip()
    z = str(zip_code or "").strip()
    if not a and not (b and c):
        return ""
    loc_tail = " ".join(x for x in (s, z) if x).strip()
    parts = [p for p in (b, a, c, loc_tail) if p]
    q = ", ".join(parts)
    return f"https://www.google.com/maps/search/?api=1&query={urllib.parse.quote_plus(q)}"


def build_google_maps_route_url(stops: list[str]) -> str:
    cleaned = [str(s or "").strip() for s in stops if str(s or "").strip()][:10]
    if len(cleaned) < 2:
        return ""
    origin = urllib.parse.quote_plus(cleaned[0])
    destination = urllib.parse.quote_plus(cleaned[-1])
    middle = cleaned[1:-1]
    if middle:
        waypoints = urllib.parse.quote_plus("|".join(middle))
        return f"https://www.google.com/maps/dir/?api=1&origin={origin}&destination={destination}&waypoints={waypoints}"
    return f"https://www.google.com/maps/dir/?api=1&origin={origin}&destination={destination}"


def _scrub_row(
    raw_row: dict[str, Any],
    *,
    raw_user_query: bool,
    table_hint: str,
    disallowed_physical_cols: set[str],
) -> dict[str, Any]:
    if table_hint == "daily_dossiers":
        return {k: v for k, v in raw_row.items() if k.lower() in SAFE_DOSSIER_COLUMNS_SET}
    if table_hint == "water_crm_organizations":
        return {k: v for k, v in raw_row.items() if k.lower() in SAFE_WATER_ORG_COLUMNS_SET}
    if table_hint == "water_crm_contacts":
        return {k: v for k, v in raw_row.items() if k.lower() in SAFE_WATER_CONTACT_COLUMNS_SET}

    if raw_user_query:
        out: dict[str, Any] = {}
        for k, v in raw_row.items():
            kl = k.lower()
            if kl in disallowed_physical_cols or kl == "muted":
                continue
            out[k] = v
        if out.get("address") and "google_maps_url" not in out:
            gmap = build_google_maps_url(
                business_name=out.get("business_name", ""),
                address=out.get("address", ""),
                city=out.get("city", ""),
                state=out.get("state", ""),
                zip_code=out.get("zip", ""),
            )
            if gmap:
                out["google_maps_url"] = gmap
        return out

    # Semantic wrapper output (#586): preserve full raw SAFE_MASTER_COLUMNS fields directly.
    cleaned: dict[str, Any] = {}
    for k, v in raw_row.items():
        if k.lower() not in SAFE_MASTER_COLUMNS_SET:
            continue
        if v is None or v == "":
            continue
        cleaned[k] = v

    raw_seats = raw_row.get("seats")
    raw_dbpr_seats = raw_row.get("dbpr_seats")
    seating = (
        str(raw_seats).strip()
        if raw_seats not in (None, "")
        else (str(raw_dbpr_seats).strip() if raw_dbpr_seats not in (None, "") else "")
    )
    if seating:
        cleaned["seating_capacity"] = seating
    raw_priority = raw_row.get("priority_class")
    if raw_priority not in (None, ""):
        cleaned["signal_tier"] = str(raw_priority).strip()
    gmap = build_google_maps_url(
        business_name=cleaned.get("business_name", ""),
        address=cleaned.get("address", ""),
        city=cleaned.get("city", ""),
        state=cleaned.get("state", ""),
        zip_code=cleaned.get("zip", ""),
    )
    if gmap:
        cleaned["google_maps_url"] = gmap
    return cleaned


def execute_safe_joshua_sql(
    db_path: Path,
    query: str,
    *,
    raw_user_query: bool = True,
    params: tuple[Any, ...] = (),
    table_hint: str = "master_leads",
    max_rows: int = 100,
) -> dict[str, Any]:
    if not db_path.is_file() or db_path.stat().st_size == 0:
        return {"ok": False, "error": "Territory database (joshua.db) is not provisioned yet.", "rows": []}

    effective_query = (query or "").strip()
    if raw_user_query:
        if effective_query.endswith(";"):
            effective_query = effective_query[:-1].strip()
        if (
            not effective_query
            or ";" in effective_query
            or not re.match(r"^\s*(SELECT|WITH)\b", effective_query, re.IGNORECASE)
        ):
            return {
                "ok": False,
                "error": "Only single-statement read-only SELECT queries are permitted.",
                "rows": [],
            }
        # Block schema-qualified references (e.g. main.master_leads, "main"."master_leads", temp.*)
        # that would bypass the muted='1' exclusion CTE (#353)
        if re.search(
            r'(?:\bmain\b|"main"|`main`|\[main\]|\btemp\b|"temp"|`temp`|\[temp\])\s*\.',
            effective_query,
            re.IGNORECASE,
        ):
            return {
                "ok": False,
                "error": "Schema-qualified table references (main./temp.) are not permitted.",
                "rows": [],
            }
        if not re.search(r"\blimit\b", effective_query, re.IGNORECASE):
            effective_query = f"{effective_query} LIMIT {min(max_rows, MAX_SQL_LIMIT)}"

        ql = effective_query.lower()
        if "daily_dossiers" in ql and "master_leads" not in ql:
            table_hint = "daily_dossiers"
        elif "water_crm_contacts" in ql and "master_leads" not in ql:
            table_hint = "water_crm_contacts"
        elif "water_crm_organizations" in ql and "master_leads" not in ql:
            table_hint = "water_crm_organizations"

    master_cols = {c.lower() for c in _get_table_columns(db_path, "master_leads")}
    disallowed_physical_cols = master_cols - SAFE_MASTER_COLUMNS_SET

    # Issue #585 & #753: Automatically exclude muted='1' and out-of-territory rows
    # on raw SQL queries against master_leads while keeping hoarded rows in SQLite (0 DELETEs).
    cte_preds: list[str] = []
    if "muted" in master_cols:
        cte_preds.append("COALESCE(CAST(muted AS TEXT), '0') NOT IN ('1', 'true', 'TRUE')")
    if "in_contract_territory" in master_cols:
        cte_preds.append("COALESCE(CAST(in_contract_territory AS TEXT), '1') NOT IN ('0', 'false', 'FALSE')")
    if (
        raw_user_query
        and cte_preds
        and re.search(r"\bmaster_leads\b", effective_query, re.IGNORECASE)
        and "main.master_leads" not in effective_query.lower()
    ):
        cte_body = (
            f"master_leads AS (SELECT * FROM main.master_leads WHERE {' AND '.join(cte_preds)})"
        )
        m_rec = re.match(r"^(\s*WITH\s+RECURSIVE\s+)", effective_query, re.IGNORECASE)
        m_with = re.match(r"^(\s*WITH\s+)", effective_query, re.IGNORECASE)
        if m_rec:
            effective_query = f"{m_rec.group(1)}{cte_body}, {effective_query[m_rec.end():]}"
        elif m_with:
            effective_query = f"{m_with.group(1)}{cte_body}, {effective_query[m_with.end():]}"
        else:
            effective_query = f"WITH {cte_body} {effective_query}"

    timeout_s = _get_sql_timeout_ms() / 1000.0
    timed_out = False
    deadline = time.monotonic() + timeout_s

    def _progress_deadline_guard() -> int:
        nonlocal timed_out
        if time.monotonic() >= deadline:
            timed_out = True
            return 1
        return 0

    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            if hasattr(conn, "enable_load_extension"):
                try:
                    conn.enable_load_extension(False)
                except Exception:
                    pass
            conn.execute("PRAGMA query_only = ON")
            conn.row_factory = sqlite3.Row
            conn.set_authorizer(_make_sqlite_authorizer(raw_user_query=raw_user_query))
            conn.set_progress_handler(_progress_deadline_guard, 2_000)
            cur = conn.cursor()
            cur.execute(effective_query, params)
            fetched = cur.fetchmany(min(max_rows, MAX_SQL_LIMIT))
            rows = [
                _scrub_row(
                    dict(r),
                    raw_user_query=raw_user_query,
                    table_hint=table_hint,
                    disallowed_physical_cols=disallowed_physical_cols,
                )
                for r in fetched
            ]
        finally:
            conn.close()
        return {"ok": True, "rows": rows, "row_count": len(rows)}
    except Exception as exc:
        if timed_out or "interrupted" in str(exc).lower():
            return {"ok": False, "error": "SQL query exceeded execution time limit.", "rows": []}
        return {"ok": False, "error": f"SQL Error: {exc}", "rows": []}
