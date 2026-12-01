"""TDD regression suite for Issue #341:
1. Raw IPv4 SMTP literal -> reverse PTR SAN hostname resolution in `smtp_values()`
2. DeepSeek `<｜DSML｜>` / `<｜｜DSML｜｜>` XML tool-call fallback parser + `markdown_content` alias in `email_lead_report`
3. Live `joshua.db` safe column list injection into `_build_joshua_system_prompt()`
4. `120_000` char (~30k token) default handoff budget & `generation_telemetry` exposure in tools
"""

from __future__ import annotations

import json
import sqlite3

import main  # noqa: F401
import routes_joshua_analyst as rja
import sandbox_smtp
from sandbox_smtp import smtp_values


def test_smtp_values_resolves_raw_ip_to_reverse_ptr_san_hostname(monkeypatch):
    monkeypatch.setattr(
        sandbox_smtp.socket,
        "gethostbyaddr",
        lambda ip: ("mail-san.example.net", [], [ip]),
    )
    vals = smtp_values(
        {
            "AIM_SMTP_HOST": "198.51.100.25",
            "AIM_SMTP_PORT": "587",
            "AIM_SMTP_USER": "noreply@example.net",
            "AIM_SMTP_PASS": "secret123",
        }
    )
    assert vals["AIM_SMTP_HOST"] == "mail-san.example.net"
    assert vals["LEADDEED_SMTP_HOST"] == "mail-san.example.net"


def test_dsml_fallback_parser_and_email_markdown_content_alias(tmp_path, monkeypatch):
    raw = (
        "Got the full picture. Now let me build the report and email it.\n\n"
        '<｜｜DSML｜｜ calls> <｜｜DSML｜｜ invoke name="email_lead_report"> '
        '<｜｜DSML｜｜ parameter name="subject" string="true">Multi-Outlet Call Sheet</｜｜DSML｜｜ parameter> '
        '<｜｜DSML｜｜ parameter name="markdown_content" string="true"># Multi-Outlet Sheet\n\n- Innisbrook Resort</｜｜DSML｜｜ parameter> '
        "</｜｜DSML｜｜ invoke> </｜｜DSML｜｜ calls>"
    )
    cleaned, calls = rja._extract_dsml_tool_calls(raw)
    assert "DSML" not in cleaned
    assert cleaned == "Got the full picture. Now let me build the report and email it."
    assert len(calls) == 1
    assert calls[0]["function"]["name"] == "email_lead_report"
    args = json.loads(calls[0]["function"]["arguments"])
    assert args["subject"] == "Multi-Outlet Call Sheet"
    assert "Innisbrook Resort" in args["markdown_content"]

    # Verify dispatch_joshua_tool accepts markdown_content and sends via _send_sandbox_relay_mime
    sent_messages = []
    monkeypatch.setattr(
        sandbox_smtp.socket,
        "gethostbyaddr",
        lambda ip: ("mail-san.example.net", [], [ip]),
    )
    monkeypatch.setenv("AIM_SMTP_HOST", "198.51.100.25")
    monkeypatch.setenv("AIM_SMTP_PORT", "587")
    monkeypatch.setenv("AIM_SMTP_USER", "noreply@example.net")
    monkeypatch.setenv("AIM_SMTP_PASS", "testpass")
    monkeypatch.setenv("AIM_MAIL_FROM", "Analyst <noreply@example.net>")
    monkeypatch.setattr(
        rja,
        "_send_sandbox_relay_mime",
        lambda msg, recipient, cfg: sent_messages.append((msg, recipient, cfg)),
    )

    ws = tmp_path / "agent-op_test"
    ws.mkdir()
    res_json, ui_meta = rja.asyncio.run(
        rja.dispatch_joshua_tool(
            "email_lead_report",
            args,
            ws_dir=ws,
            operator_id="op_test",
            seat_email="pilot@example.com",
            raw_token="tok",
        )
    )
    parsed = json.loads(res_json)
    assert parsed["ok"] is True
    assert parsed["to"] == "pilot@example.com"
    assert len(sent_messages) == 1
    assert sent_messages[0][2]["AIM_SMTP_HOST"] == "mail-san.example.net"
    assert "Emailed report" in ui_meta["summary"]


def test_live_schema_injection_and_1m_handoff_budget_with_telemetry(tmp_path):
    assert rja.DEFAULT_MODEL_CONTEXT_WINDOW == 1_000_000
    assert rja.DEFAULT_HANDOFF_WARN_TOKENS == 300_000
    assert rja.DEFAULT_HANDOFF_CLIFF_TOKENS == 500_000

    ws = tmp_path / "agent-op_hosp"
    (ws / "shared_database").mkdir(parents=True)
    (ws / ".env").write_text("PIPELINE_TYPE=hospitality\n", encoding="utf-8")
    db = ws / "shared_database" / "joshua.db"
    c = sqlite3.connect(str(db))
    c.execute("CREATE TABLE master_leads (business_name TEXT, address TEXT, county TEXT, seats TEXT, contact_phone TEXT)")
    c.close()

    prompt = rja._build_joshua_system_prompt(ws, "pilot@example.com", "op_hosp")
    assert "## LIVE SQLITE SCHEMA IN ./shared_database/joshua.db" in prompt
    assert "`seats`" in prompt
    assert "seating_capacity" in prompt  # explicit warning not to use seating_capacity
    assert "`lead_score`" not in prompt  # absent column is NOT listed!

    # Seed a thread and verify generation_telemetry in search_conversation_history
    conn = rja._open_conversations_db(ws)
    active = rja._ensure_seat_generation_chain(conn, "op_hosp", "pilot@example.com")
    conn.execute(
        "UPDATE threads SET message_count = 12, char_count = 48000, tokens_est = 12000 WHERE thread_id = ?",
        (active["thread_id"],),
    )
    conn.commit()
    conn.close()

    res_json, _ = rja.asyncio.run(
        rja.dispatch_joshua_tool(
            "search_conversation_history",
            {"query": "test"},
            ws_dir=ws,
            operator_id="op_hosp",
            seat_email="pilot@example.com",
            raw_token="tok",
        )
    )
    data = json.loads(res_json)
    assert len(data["generation_telemetry"]) == 1
    tel = data["generation_telemetry"][0]
    assert tel["gen_number"] == 1
    assert tel["turn_count"] == 6
    assert tel["char_count"] == 48000
    assert tel["cumulative_tokens_billed"] == 12000
    assert tel["context_window_tokens"] == 1_000_000
