"""Regression test for Issue #366: ensure 9-14 KB workspace AGENTS.md files are not truncated at 7,000 chars."""

from __future__ import annotations

from pathlib import Path

import routes_joshua_analyst as rja


def test_build_joshua_system_prompt_preserves_full_agents_md_tool_catalog_up_to_16k(tmp_path: Path):
    ws = tmp_path / "agent-op_test_seat_366"
    ws.mkdir(parents=True)

    header_and_body = "# J.O.S.H.U.A. Analyst Persona\n\n" + ("Territory triage guideline line.\n" * 360)
    tail_marker = "## 6. NATIVE FUNCTION-CALLING & MCP TOOL CATALOG\n- `create_ticket(category, title, description)`\n"
    full_agents_md = header_and_body + tail_marker
    assert 9000 < len(full_agents_md) < 15500

    (ws / "AGENTS.md").write_text(full_agents_md, encoding="utf-8")

    prompt = rja._build_joshua_system_prompt(
        ws_dir=ws,
        seat_email="operator@example.test",
        operator_id="op_test_seat_366",
    )
    assert "create_ticket(category, title, description)" in prompt
    assert "## 6. NATIVE FUNCTION-CALLING & MCP TOOL CATALOG" in prompt
