"""Workspace CSV/XLSX export, rate/quota guards, attachment checks, and report email HTML (#404 Phase 1)."""

from __future__ import annotations

import base64
import csv
import datetime as dt
import html
import json
import os
from pathlib import Path
import re
import time
from typing import Any
import urllib.parse
from xml.sax.saxutils import escape as xml_escape
import zipfile

from fastapi import HTTPException

from joshua_sql import (
    SAFE_DOSSIER_COLUMNS_SET,
    SAFE_MASTER_COLUMNS_SET,
    SAFE_WATER_CONTACT_COLUMNS_SET,
    SAFE_WATER_ORG_COLUMNS_SET,
)

DEFAULT_EXPORT_RATE_LIMIT_PER_MIN = 20
EXPORT_RATE_WINDOW_S = 60.0
DEFAULT_MAX_EXPORT_FILES = 50
DEFAULT_MAX_EXPORT_BYTES = 50 * 1024 * 1024

_analyst_export_timestamps: dict[str, list[float]] = {}

FORBIDDEN_EXPORT_COLUMN_NAMES = frozenset(
    {
        "operator_id",
        "parent_operator_id",
        "contract_name",
        "muted",
        "mute_reason",
        "canonical_address",
        "rowid",
        "_rowid_",
        "oid",
        "password",
        "secret",
        "token",
        "api_key",
        "private_key",
        "raw_json",
        "raw_payload",
    }
)

_PLAIN_NEGATIVE_NUM_RE = re.compile(r"^-(?:\d+(?:\.\d+)?|\.\d+)$")
_CSV_FORMULA_LEAD_CHARS = ("=", "+", "-", "@", "\t", "\r", "\n", "|")
_ALLOWED_EMAIL_ATTACHMENT_EXTS = frozenset({".csv", ".xlsx"})


def _pad_b64(s: str) -> str:
    return s + "=" * (-len(s) % 4)


def _secure_ws_path(ws_dir: Path, rel_or_abs: str) -> Path:
    root = ws_dir.resolve()
    raw = (rel_or_abs or "").strip()
    if not raw:
        raise ValueError("Empty path")
    candidate = (Path(raw) if os.path.isabs(raw) else (root / raw)).resolve()
    if candidate != root and not candidate.is_relative_to(root):
        raise PermissionError("Path traversal outside sovereign workspace blocked")
    return candidate


def _excel_col_letter(col_idx_zero: int) -> str:
    n = col_idx_zero + 1
    letters: list[str] = []
    while n > 0:
        n, rem = divmod(n - 1, 26)
        letters.append(chr(65 + rem))
    return "".join(reversed(letters))


def write_minimal_xlsx(out_path: Path, columns: list[str], rows: list[dict[str, Any]]) -> None:
    """Write a clean, valid Excel .xlsx workbook using Python's built-in zipfile + XML."""
    sheet_rows_xml: list[str] = []

    def _cell_xml(r_idx: int, c_idx: int, val: Any) -> str:
        ref = f"{_excel_col_letter(c_idx)}{r_idx}"
        s = "" if val is None else str(val)
        s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", s)
        return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{xml_escape(s)}</t></is></c>'

    header_cells = "".join(_cell_xml(1, i, col) for i, col in enumerate(columns))
    sheet_rows_xml.append(f'<row r="1">{header_cells}</row>')

    for row_num, row_dict in enumerate(rows, start=2):
        cells = "".join(_cell_xml(row_num, i, row_dict.get(col, "")) for i, col in enumerate(columns))
        sheet_rows_xml.append(f'<row r="{row_num}">{cells}</row>')

    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(sheet_rows_xml)}</sheetData>"
        "</worksheet>"
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="Leads" sheetId="1" r:id="rId1"/></sheets>'
        "</workbook>"
    )
    wb_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/>'
        "</Relationships>"
    )
    root_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        "</Types>"
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml)
        zf.writestr("_rels/.rels", root_rels_xml)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels_xml)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)


def _is_allowed_export_column(col_name: str, allowed_db_cols: set[str]) -> bool:
    clean = str(col_name or "").strip()
    if not clean or len(clean) > 80 or any(ord(ch) < 32 for ch in clean):
        return False
    norm = re.sub(r"[^a-z0-9]+", "_", clean.lower()).strip("_")
    if not norm:
        return False
    if clean.lower() in FORBIDDEN_EXPORT_COLUMN_NAMES or norm in FORBIDDEN_EXPORT_COLUMN_NAMES:
        return False
    if norm.startswith(("internal_", "secret_", "raw_")) or norm.endswith(
        ("_secret", "_token", "_password", "_api_key")
    ):
        return False
    if clean.lower() in allowed_db_cols or norm in allowed_db_cols:
        return True
    return True


def _check_export_rate_limit(operator_id: str) -> None:
    """Enforce per-seat sliding-window rate limit on POST /api/joshua/export (#370 / CONN-026)."""
    raw_limit = (os.environ.get("AIM_JOSHUA_EXPORT_RATE_LIMIT_PER_MIN") or "").strip()
    try:
        limit = max(1, int(raw_limit)) if raw_limit else DEFAULT_EXPORT_RATE_LIMIT_PER_MIN
    except ValueError:
        limit = DEFAULT_EXPORT_RATE_LIMIT_PER_MIN

    key = (operator_id or "default").strip()
    now = time.monotonic()
    cutoff = now - EXPORT_RATE_WINDOW_S
    if len(_analyst_export_timestamps) > 1024:
        for k, vals in list(_analyst_export_timestamps.items()):
            pruned = [t for t in vals if t > cutoff]
            if pruned:
                _analyst_export_timestamps[k] = pruned
            else:
                _analyst_export_timestamps.pop(k, None)
    recent = [t for t in _analyst_export_timestamps.get(key, []) if t > cutoff]
    if len(recent) >= limit:
        _analyst_export_timestamps[key] = recent
        raise HTTPException(
            status_code=429,
            detail=f"Export rate limit exceeded ({limit} exports/min). Please wait a moment before exporting again.",
        )
    recent.append(now)
    _analyst_export_timestamps[key] = recent


def _enforce_exports_dir_quota(exports_dir: Path, keep_newest: Path | None = None) -> None:
    """Bound per-seat `exports/` file count and total bytes by evicting oldest artifacts (#370 / CONN-026)."""
    if not exports_dir.is_dir():
        return
    try:
        max_files = max(1, int(os.environ.get("AIM_JOSHUA_MAX_EXPORT_FILES") or DEFAULT_MAX_EXPORT_FILES))
    except ValueError:
        max_files = DEFAULT_MAX_EXPORT_FILES
    try:
        max_bytes = max(16_384, int(os.environ.get("AIM_JOSHUA_MAX_EXPORT_BYTES") or DEFAULT_MAX_EXPORT_BYTES))
    except ValueError:
        max_bytes = DEFAULT_MAX_EXPORT_BYTES

    entries: list[tuple[float, int, Path]] = []
    for child in exports_dir.iterdir():
        try:
            if not child.is_file() or child.is_symlink():
                continue
            st = child.stat()
            entries.append((st.st_mtime, st.st_size, child))
        except OSError:
            continue

    entries.sort(key=lambda item: (item[0], item[2].name))
    total_bytes = sum(item[1] for item in entries)
    while entries and (len(entries) > max_files or total_bytes > max_bytes):
        if len(entries) == 1 and keep_newest is not None and entries[0][2] == keep_newest:
            if total_bytes > max_bytes:
                try:
                    keep_newest.unlink(missing_ok=True)
                except OSError:
                    pass
                raise HTTPException(status_code=413, detail="Export exceeds per-seat storage quota.")
            break
        _, sz, victim = entries.pop(0)
        if keep_newest is not None and victim == keep_newest and entries:
            _, sz2, victim2 = entries.pop(0)
            total_bytes -= sz2
            try:
                victim2.unlink(missing_ok=True)
            except OSError:
                pass
            entries.insert(0, (time.time(), sz, keep_newest))
            continue
        total_bytes -= sz
        try:
            victim.unlink(missing_ok=True)
        except OSError:
            pass


def _neutralize_csv_formula_cell(val: Any) -> Any:
    """Prefix leading spreadsheet formula triggers in CSV cells while preserving negative numbers (#373 / CONN-029)."""
    if val is None:
        return ""
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return val
    text = str(val)
    if not text:
        return ""
    if text[0] in _CSV_FORMULA_LEAD_CHARS:
        if text[0] == "-" and _PLAIN_NEGATIVE_NUM_RE.fullmatch(text.strip()):
            return text
        return f"'{text}"
    return text


def _extract_email_claim_unverified(raw_token: str) -> str:
    try:
        parts = (raw_token or "").split(".")
        if len(parts) != 2:
            return ""
        payload = json.loads(base64.urlsafe_b64decode(_pad_b64(parts[0])).decode("utf-8"))
        if isinstance(payload, dict):
            return str(payload.get("e") or "").strip().lower()
    except Exception:
        pass
    return ""


def _export_rows_to_workspace(
    ws_dir: Path,
    operator_id: str,
    raw_token: str,
    rows: list[dict[str, Any]],
    filename_stem: str = "joshua_leads_export",
    fmt: str = "csv",
    *,
    seat_email: str = "",
) -> dict[str, Any]:
    clean_fmt = "xlsx" if str(fmt or "").lower().strip() == "xlsx" else "csv"
    safe_stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", (filename_stem or "joshua_leads_export").strip()).strip("_")[:60]
    if not safe_stem:
        safe_stem = "joshua_leads_export"
    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    rel_path = f"exports/{safe_stem}_{ts}.{clean_fmt}"
    full_path = _secure_ws_path(ws_dir, rel_path)
    full_path.parent.mkdir(parents=True, exist_ok=True)

    # Scrub internal/sensitive DB fields while preserving custom human-readable call-sheet headers (#368)
    allowed_export_cols = (
        SAFE_MASTER_COLUMNS_SET
        | SAFE_WATER_ORG_COLUMNS_SET
        | SAFE_WATER_CONTACT_COLUMNS_SET
        | SAFE_DOSSIER_COLUMNS_SET
        | {"seating_capacity", "signal_tier", "google_maps_url", "transfer_signal"}
    )
    cleaned_rows: list[dict[str, Any]] = []
    ordered_cols: list[str] = []
    for r in rows[:500]:
        if not isinstance(r, dict):
            continue
        cr: dict[str, Any] = {}
        for k, v in r.items():
            clean_key = str(k).strip()
            if _is_allowed_export_column(clean_key, allowed_export_cols):
                cr[clean_key] = v
                if clean_key not in ordered_cols:
                    ordered_cols.append(clean_key)
        if cr:
            cleaned_rows.append(cr)

    if not ordered_cols:
        ordered_cols = ["business_name", "address", "city", "zip", "owner_name", "contact_phone", "contact_email"]

    if clean_fmt == "xlsx":
        write_minimal_xlsx(full_path, ordered_cols, cleaned_rows)
    else:
        safe_headers = [str(_neutralize_csv_formula_cell(c)) for c in ordered_cols]
        with open(full_path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(safe_headers)
            for r in cleaned_rows:
                writer.writerow([_neutralize_csv_formula_cell(r.get(c, "")) for c in ordered_cols])

    _enforce_exports_dir_quota(full_path.parent, keep_newest=full_path)

    from dashboard_jwt import mint_file_download_ticket

    eff_email = (seat_email or "").strip().lower() or _extract_email_claim_unverified(raw_token) or f"{operator_id}@ticket.local"
    dl_ticket = mint_file_download_ticket(
        email=eff_email,
        filepath=rel_path,
        agent_id=f"agent-{operator_id}",
        ttl_seconds=300,
    )
    download_path = (
        f"/download/agent-{operator_id}"
        f"?filepath={urllib.parse.quote(rel_path)}"
        f"&token={urllib.parse.quote(dl_ticket)}"
    )
    public_base = (os.environ.get("AIM_PUBLIC_URL") or "").strip().rstrip("/")
    download_url = f"{public_base}{download_path}" if public_base else download_path
    return {
        "filename": full_path.name,
        "relative_path": rel_path,
        "format": clean_fmt,
        "row_count": len(cleaned_rows),
        "columns": ordered_cols,
        "download_path": download_path,
        "download_url": download_url,
        "file_uri": f"file://{rel_path}",
    }


def _resolve_allowed_email_export_attachment(ws_dir: Path, raw_att: str) -> Path:
    """Strictly scope email_lead_report attachments to non-symlink `exports/*.{csv,xlsx}` (#376 / P1-3)."""
    norm = (raw_att or "").replace("\\", "/").strip()
    if norm.startswith("file://"):
        norm = norm[7:].strip()
    norm = norm.lstrip("/")
    parts = [p for p in norm.split("/") if p]
    if len(parts) != 2 or parts[0] != "exports" or parts[1].startswith(".") or ".." in parts:
        raise ValueError("Attachment must reside under exports/*.csv or exports/*.xlsx.")
    ext = Path(parts[1]).suffix.lower()
    if ext not in _ALLOWED_EMAIL_ATTACHMENT_EXTS:
        raise ValueError("Attachment extension must be .csv or .xlsx.")
    exports_dir = ws_dir / "exports"
    if exports_dir.is_symlink():
        raise ValueError("Symlinked exports directory is not permitted.")
    candidate = exports_dir / parts[1]
    if candidate.is_symlink() or not candidate.is_file():
        raise ValueError("Attachment file does not exist or is a symlink.")
    real_ws = ws_dir.resolve()
    real_exports = (real_ws / "exports").resolve()
    real_cand = candidate.resolve()
    if not real_cand.is_relative_to(real_exports):
        raise ValueError("Attachment path escaped exports boundary.")
    if real_cand.stat().st_size > 8_000_000:
        raise ValueError("Attachment exceeds 8 MB limit.")
    return real_cand


def _archive_sent_email_report(
    ws_dir: Path,
    *,
    to_email: str,
    from_addr: str,
    subject: str,
    md_body: str,
    html_body: str,
    message_id: str,
    attachment_name: str = "",
) -> dict[str, Any]:
    """Persist exact .md, .html, and .json audit receipts under `sent_reports/` inside the workspace (#368)."""
    now_utc = dt.datetime.now(dt.timezone.utc)
    ts = now_utc.strftime("%Y%m%d_%H%M%S_%f")
    safe_subj = re.sub(r"[^a-zA-Z0-9_-]+", "_", (subject or "report").strip()).strip("_")[:48] or "report"
    stem = f"{ts}_{safe_subj}"

    rel_md = f"sent_reports/{stem}.md"
    rel_html = f"sent_reports/{stem}.html"
    rel_json = f"sent_reports/{stem}.json"

    md_path = _secure_ws_path(ws_dir, rel_md)
    html_path = _secure_ws_path(ws_dir, rel_html)
    json_path = _secure_ws_path(ws_dir, rel_json)
    md_path.parent.mkdir(parents=True, exist_ok=True)

    md_doc = (
        "---\n"
        f"to: {to_email}\n"
        f"from: {from_addr}\n"
        f"subject: {json.dumps(subject)}\n"
        f"sent_at_utc: {now_utc.isoformat()}\n"
        f"message_id: {message_id}\n"
        f"attachment: {attachment_name}\n"
        "---\n\n"
        f"{md_body}\n"
    )
    if html_body.lstrip().lower().startswith("<!doctype html"):
        html_doc = html_body if html_body.endswith("\n") else html_body + "\n"
    else:
        html_doc = (
            "<!DOCTYPE html>\n<html><head><meta charset=\"utf-8\">"
            "<meta name=\"color-scheme\" content=\"light only\">"
            "<meta name=\"supported-color-schemes\" content=\"light\">"
            f"<title>{html.escape(subject)}</title></head>"
            "<body style=\"margin:0;padding:0;background-color:#ffffff;color:#111827;\">\n"
            f"{html_body}\n</body></html>\n"
        )
    receipt = {
        "to": to_email,
        "from": from_addr,
        "subject": subject,
        "sent_at_utc": now_utc.isoformat(),
        "sent_epoch": now_utc.timestamp(),
        "message_id": message_id,
        "attachment": attachment_name,
        "md_path": rel_md,
        "html_path": rel_html,
        "html_bytes": len(html_doc.encode("utf-8")),
    }
    md_path.write_text(md_doc, encoding="utf-8")
    html_path.write_text(html_doc, encoding="utf-8")
    json_path.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    return receipt


def _render_inline_email_html(escaped_line: str) -> str:
    def _link_repl(m: re.Match[str]) -> str:
        label = m.group(1)
        raw_url = html.unescape(m.group(2)).strip()
        if not re.match(r"^(https?://|mailto:|tel:)", raw_url, flags=re.IGNORECASE):
            return label
        safe_url = html.escape(raw_url, quote=True)
        return f'<a href="{safe_url}" style="color:#047857;font-weight:600;text-decoration:underline;">{label}</a>'

    with_links = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", _link_repl, escaped_line)
    return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", with_links)


def _markdown_to_email_html(md_text: str) -> str:
    """Render report Markdown into a full, print-friendly LIGHT HTML email (Issue #741).

    Apple Mail on iCloud applies a dark canvas to HTML emails that omit an explicit
    background. Every wrapper, heading, paragraph, table and cell therefore carries
    inline light-mode colors (white background + near-black text), and the document
    declares ``color-scheme: light`` so Apple Mail does not invert it into dark-on-dark.
    """
    escaped = html.escape(md_text or "")
    brand_name = (os.environ.get("AIM_BRAND_NAME") or "J.O.S.H.U.A.").strip() or "J.O.S.H.U.A."
    report_title = html.escape((os.environ.get("AIM_REPORT_TITLE") or f"{brand_name} Report").strip())
    out = [
        '<!DOCTYPE html>',
        '<html lang="en">',
        '<head>',
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1.0">',
        '<meta name="color-scheme" content="light only">',
        '<meta name="supported-color-schemes" content="light">',
        f'<title>{report_title}</title>',
        '</head>',
        '<body style="margin:0;padding:0;background-color:#ffffff;color:#111827;">',
        '<div style="background-color:#ffffff;color:#111827;margin:0;padding:16px;font-family:-apple-system,BlinkMacSystemFont,\'Segoe UI\',Roboto,Helvetica,Arial,sans-serif;font-size:14px;line-height:1.55;">',
    ]
    in_table = False
    for raw_ln in escaped.splitlines():
        s = raw_ln.strip()
        if s.startswith("|") and s.endswith("|"):
            cells = [_render_inline_email_html(c.strip()) for c in s.strip("|").split("|")]
            if all(re.fullmatch(r"[-:\s]+", c or "-") for c in cells):
                continue
            if not in_table:
                out.append(
                    '<table role="presentation" cellpadding="0" cellspacing="0" '
                    'style="border-collapse:collapse;width:100%;margin:12px 0;font-size:13px;'
                    'background-color:#ffffff;color:#111827;">'
                )
                in_table = True
            out.append(
                "<tr>"
                + "".join(
                    f'<td style="border:1px solid #d1d5db;padding:6px 8px;background-color:#ffffff;color:#111827;">{c}</td>'
                    for c in cells
                )
                + "</tr>"
            )
            continue
        if in_table:
            out.append("</table>")
            in_table = False
        if s.startswith("### "):
            out.append(
                f'<h3 style="color:#111827;margin:12px 0 6px 0;">{_render_inline_email_html(s[4:])}</h3>'
            )
        elif s.startswith("## "):
            out.append(
                f'<h2 style="color:#111827;margin:14px 0 6px 0;">{_render_inline_email_html(s[3:])}</h2>'
            )
        elif s.startswith("# "):
            out.append(
                f'<h1 style="color:#111827;margin:0 0 10px 0;">{_render_inline_email_html(s[2:])}</h1>'
            )
        elif s.startswith("- "):
            out.append(
                f'<li style="color:#111827;margin:4px 0;">{_render_inline_email_html(s[2:])}</li>'
            )
        elif s:
            out.append(
                f'<p style="margin:6px 0;color:#111827;">{_render_inline_email_html(s)}</p>'
            )
    if in_table:
        out.append("</table>")
    out.extend(['</div>', '</body>', '</html>'])
    return "\n".join(out)
