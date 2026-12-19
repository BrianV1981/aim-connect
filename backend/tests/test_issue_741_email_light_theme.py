"""Issue #741: J.O.S.H.U.A. report emails must render LIGHT in Apple Mail / iCloud (no dark-on-dark)."""

from __future__ import annotations

from pathlib import Path

import main  # noqa: F401 - load FastAPI app before route module (matches CI collection order)
import routes_joshua_analyst as rja


def test_report_html_is_explicit_light_theme_and_apple_mail_safe():
    md = (
        "# 4-ZIP PRINT SHEET\n\n"
        "## Priority\n\n"
        "- **HELL'S DETAILING** — [Map](https://maps.example.com/?q=test)\n\n"
        "| Business | Phone |\n"
        "|---|---|\n"
        "| **Fetch Dog Bar** | (727) 485-4763 |\n"
    )
    rendered = rja._markdown_to_email_html(md)

    assert rendered.startswith("<!DOCTYPE html>")
    assert 'name="color-scheme" content="light only"' in rendered
    assert 'name="supported-color-schemes" content="light"' in rendered
    assert "prefers-color-scheme" not in rendered.lower()
    assert "background-color:#ffffff" in rendered
    assert "color:#111827" in rendered
    # Table cells carry both background and dark text inline (Apple Mail strips head CSS).
    assert "border:1px solid #d1d5db" in rendered
    assert "background-color:#ffffff;color:#111827" in rendered
    # Existing markdown features remain intact.
    assert "<strong>Fetch Dog Bar</strong>" in rendered
    assert '<a href="https://maps.example.com/?q=test"' in rendered
    assert "color:#047857" in rendered


def test_archived_report_preserves_full_light_document(tmp_path: Path):
    ws_dir = tmp_path / "agent-op_emailseat"
    ws_dir.mkdir(parents=True)
    html_body = rja._markdown_to_email_html("# Report\n\nHello world")

    receipt = rja._archive_sent_email_report(
        ws_dir,
        to_email="rep@example.com",
        from_addr="reports@leaddeeds.com",
        subject="Test Report",
        md_body="# Report\n\nHello world",
        html_body=html_body,
        message_id="<msg@leaddeeds.com>",
    )
    archived = (ws_dir / receipt["html_path"]).read_text(encoding="utf-8")

    assert archived.count("<!DOCTYPE html>") == 1
    assert "background-color:#ffffff" in archived
    assert "color:#111827" in archived
    assert "Hello world" in archived
