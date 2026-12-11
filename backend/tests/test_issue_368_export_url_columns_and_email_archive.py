"""TDD regression tests for aim-connect Issue #368:
1. Canonical `AIM_PUBLIC_URL`-prefixed `download_url` in `export_lead_table` / `_export_rows_to_workspace`.
2. Custom human-readable call-sheet column preservation (while scrubbing internal/secret fields).
3. Outbound `email_lead_report` copy archiving into `<workspace>/sent_reports/*.{md,html,json}`.
"""
from __future__ import annotations

import asyncio
import json
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

import routes_joshua_analyst as rja


def _read_xlsx_cells(xlsx_path: Path) -> list[list[str]]:
    ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(xlsx_path, "r") as zf:
        root = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
    rows_out: list[list[str]] = []
    for row_el in root.findall(".//s:sheetData/s:row", ns):
        vals = ["".join(t.itertext()) for t in row_el.findall(".//s:t", ns)]
        rows_out.append(vals)
    return rows_out


def test_export_rows_preserves_custom_callsheet_columns_and_builds_public_download_url(
    tmp_path: Path, monkeypatch
):
    monkeypatch.setenv("AIM_PUBLIC_URL", "https://gateway.example.com/")
    ws_dir = tmp_path / "agent-op_testseat"
    ws_dir.mkdir(parents=True)

    custom_rows = [
        {
            "Priority": "Tier 1",
            "Business": "Fetch Dog Bar",
            "Address": "530 Alt 19",
            "City": "Palm Harbor",
            "ZIP": "34683",
            "Phone": "(727) 485-4763",
            "Alt Phone": "(727) 555-0199",
            "Recommended Product": "Entry arch + channel letters + wayfinding",
            "Est Value": "$9.5K-$14K",
            "Opener Notes": "DBPR 1034 still In Process",
            # Internal / forbidden columns must still be scrubbed:
            "operator_id": "op_secret_internal",
            "contract_name": "op_secret_matrix_contract",
            "muted": "0",
            "api_token": "should-not-leak",
        }
    ]

    meta = rja._export_rows_to_workspace(
        ws_dir=ws_dir,
        operator_id="op_testseat",
        raw_token="tok_abc123",
        rows=custom_rows,
        filename_stem="callsheet_tier1_tier2",
        fmt="xlsx",
    )

    assert meta["download_path"].startswith("/download/agent-op_testseat?filepath=exports/callsheet_tier1_tier2_")
    assert meta["download_url"] == f"https://gateway.example.com{meta['download_path']}"
    assert meta["file_uri"].startswith("file://exports/callsheet_tier1_tier2_")
    assert meta["columns"] == [
        "Priority",
        "Business",
        "Address",
        "City",
        "ZIP",
        "Phone",
        "Alt Phone",
        "Recommended Product",
        "Est Value",
        "Opener Notes",
    ]
    for forbidden in ("operator_id", "contract_name", "muted", "api_token"):
        assert forbidden not in meta["columns"]

    xlsx_rows = _read_xlsx_cells(ws_dir / meta["relative_path"])
    assert xlsx_rows[0] == meta["columns"]
    assert "Fetch Dog Bar" in xlsx_rows[1]
    assert "Entry arch + channel letters + wayfinding" in xlsx_rows[1]


def test_email_lead_report_archives_verbatim_md_html_and_json_receipt(tmp_path: Path, monkeypatch):
    ws_dir = tmp_path / "agent-op_emailseat"
    ws_dir.mkdir(parents=True)

    sent_calls: list[tuple[str, str]] = []
    monkeypatch.setattr(rja, "smtp_configured", lambda: True)
    monkeypatch.setattr(
        rja,
        "smtp_values",
        lambda: {
            "LEADDEED_SMTP_HOST": "smtp.example.com",
            "LEADDEED_SMTP_PORT": "587",
            "LEADDEED_SMTP_USER": "reports@example.com",
            "LEADDEED_SMTP_PASS": "test-pass",
            "LEADDEED_MAIL_FROM": "Reports <reports@example.com>",
        },
    )
    monkeypatch.setattr(
        rja,
        "_send_sandbox_relay_mime",
        lambda msg, to_addr, _cfg: sent_calls.append((to_addr, str(msg["Subject"]))),
    )

    raw_json, ui_meta = asyncio.run(
        rja.dispatch_joshua_tool(
            "email_lead_report",
            {
                "subject": "TIER 1 — Pre-Opening Targets (8 Accounts)",
                "markdown_body": "## Tier 1 Targets\n\n| Business | Phone |\n|---|---|\n| **Fetch Dog Bar** | (727) 485-4763 |",
            },
            ws_dir=ws_dir,
            operator_id="op_emailseat",
            seat_email="rep@example.com",
            raw_token="tok_xyz",
        )
    )

    payload = json.loads(raw_json)
    assert payload["ok"] is True
    assert sent_calls == [("rep@example.com", "TIER 1 — Pre-Opening Targets (8 Accounts)")]

    arch = payload["archived_report"]
    assert arch["to"] == "rep@example.com"
    assert arch["subject"] == "TIER 1 — Pre-Opening Targets (8 Accounts)"
    assert ui_meta["archived_report"]["html_path"] == arch["html_path"]

    md_file = ws_dir / arch["md_path"]
    html_file = ws_dir / arch["html_path"]
    json_files = list((ws_dir / "sent_reports").glob("*.json"))

    assert md_file.is_file()
    assert html_file.is_file()
    assert len(json_files) == 1
    assert "Fetch Dog Bar" in md_file.read_text(encoding="utf-8")
    assert "<strong>Fetch Dog Bar</strong>" in html_file.read_text(encoding="utf-8")
