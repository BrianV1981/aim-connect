"""Phase 1 modularization contract tests (#404): joshua_sql + joshua_exports extraction."""

from pathlib import Path

import joshua_exports
import joshua_sql
import routes_joshua_analyst as rja


BACKEND_DIR = Path(__file__).resolve().parents[1]


def test_extracted_modules_stay_focused_and_reexported():
    """#404: Extracted SQL and export modules stay concise and preserve exact routes_joshua_analyst API."""
    sql_lines = (BACKEND_DIR / "joshua_sql.py").read_text(encoding="utf-8").splitlines()
    exp_lines = (BACKEND_DIR / "joshua_exports.py").read_text(encoding="utf-8").splitlines()
    assert 200 <= len(sql_lines) <= 600
    assert 200 <= len(exp_lines) <= 600

    for attr in (
        "MAX_SQL_LIMIT",
        "DEFAULT_SQL_TIMEOUT_MS",
        "SAFE_MASTER_COLUMNS",
        "SAFE_MASTER_COLUMNS_SET",
        "RAW_QUERY_ALLOWED_MASTER_COLUMNS",
        "ALLOWED_TABLES",
        "_make_sqlite_authorizer",
        "build_google_maps_url",
        "build_google_maps_route_url",
        "execute_safe_joshua_sql",
    ):
        assert getattr(rja, attr) is getattr(joshua_sql, attr)

    for attr in (
        "FORBIDDEN_EXPORT_COLUMN_NAMES",
        "_analyst_export_timestamps",
        "_pad_b64",
        "_secure_ws_path",
        "write_minimal_xlsx",
        "_check_export_rate_limit",
        "_enforce_exports_dir_quota",
        "_neutralize_csv_formula_cell",
        "_export_rows_to_workspace",
        "_resolve_allowed_email_export_attachment",
        "_archive_sent_email_report",
        "_render_inline_email_html",
        "_markdown_to_email_html",
    ):
        assert getattr(rja, attr) is getattr(joshua_exports, attr)


def test_joshua_sql_and_exports_standalone_smoke(tmp_path):
    """#404: Direct imports of joshua_sql and joshua_exports operate cleanly without routes_joshua_analyst."""
    assert joshua_exports._neutralize_csv_formula_cell("=CMD()") == "'=CMD()"
    assert joshua_exports._neutralize_csv_formula_cell("-42.5") == "-42.5"
    html_out = joshua_exports._markdown_to_email_html("# Summary\n\n- **Item** ok")
    assert "<h1 " in html_out and "<strong>Item</strong>" in html_out
    assert joshua_sql.build_google_maps_url(business_name="Acme", address="1 Main St", city="Tampa", state="FL")
    out_xlsx = tmp_path / "sample.xlsx"
    joshua_exports.write_minimal_xlsx(out_xlsx, ["business_name"], [{"business_name": "Acme"}])
    assert out_xlsx.is_file() and out_xlsx.stat().st_size > 0
