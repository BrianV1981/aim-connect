"""TDD regression suite for Issue #348 (CONN-EGM-003):
First-class Claude Code telemetry, CHAT VIEW transcript reader, FTS5 search,
History Vault, cold-boot restore, and unified backend/harness_registry.py.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


def _write_realistic_claude_transcript(claude_home: Path, cwd: str, session_id: str) -> Path:
    slug = "".join(ch if ch.isalnum() else "-" for ch in cwd)
    proj_dir = claude_home / "projects" / slug
    proj_dir.mkdir(parents=True, exist_ok=True)
    tx_file = proj_dir / f"{session_id}.jsonl"

    events = [
        {
            "type": "permission-mode",
            "permissionMode": "default",
            "sessionId": session_id,
        },
        {
            "type": "user",
            "isMeta": True,
            "cwd": cwd,
            "sessionId": session_id,
            "timestamp": "2026-12-01T14:00:00.000Z",
            "message": {
                "role": "user",
                "content": "<local-command-caveat>Synthetic meta preamble should be ignored</local-command-caveat>",
            },
        },
        {
            "type": "user",
            "cwd": cwd,
            "gitBranch": "fix/issue-348",
            "sessionId": session_id,
            "timestamp": "2026-12-01T14:00:05.000Z",
            "message": {
                "role": "user",
                "content": "Audit harness_registry.py and verify Claude Code parity.",
            },
        },
        {
            "type": "assistant",
            "cwd": cwd,
            "sessionId": session_id,
            "timestamp": "2026-12-01T14:00:08.000Z",
            "message": {
                "role": "assistant",
                "model": "claude-sonnet-4-6",
                "content": [
                    {
                        "type": "thinking",
                        "thinking": "Checking harness detection across backend modules.",
                    },
                    {
                        "type": "tool_use",
                        "id": "toolu_01ClaudeRead",
                        "name": "Read",
                        "input": {"file_path": f"{cwd}/backend/harness_registry.py"},
                    },
                ],
                "usage": {
                    "input_tokens": 1200,
                    "cache_creation_input_tokens": 4800,
                    "cache_read_input_tokens": 34000,
                    "output_tokens": 220,
                },
            },
        },
        {
            "type": "user",
            "cwd": cwd,
            "sessionId": session_id,
            "timestamp": "2026-12-01T14:00:09.000Z",
            "message": {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "toolu_01ClaudeRead",
                        "content": "HARNESS_SPECS loaded successfully (7 harnesses)",
                    }
                ],
            },
        },
        {
            "type": "assistant",
            "cwd": cwd,
            "sessionId": session_id,
            "timestamp": "2026-12-01T14:00:12.000Z",
            "message": {
                "role": "assistant",
                "model": "claude-sonnet-4-6",
                "content": [
                    {
                        "type": "text",
                        "text": "Verified `harness_registry.py` exports `claude` metadata cleanly with `CLAUDE_PARITY_TOKEN_348`.\n\n🔊 Claude Code parity is verified and ready.",
                    }
                ],
                "usage": {
                    "input_tokens": 1500,
                    "cache_creation_input_tokens": 2500,
                    "cache_read_input_tokens": 38000,
                    "output_tokens": 180,
                },
            },
        },
    ]

    tx_file.write_text("\n".join(json.dumps(ev) for ev in events) + "\n", encoding="utf-8")
    return tx_file


def test_canonical_harness_registry_exports_all_harnesses():
    import harness_registry as hr
    import pane_sessions as ps
    import tmux_workspace_manager as twm

    assert "claude" in hr.HARNESS_SPECS
    claude_spec = hr.HARNESS_SPECS["claude"]
    assert claude_spec.vessel_badge == "CLAUDE"
    assert "@anthropic-ai/claude-code" in claude_spec.package_markers

    # pane_sessions and tmux_workspace_manager consume the shared registry
    assert ps.HARNESS_RESUME["claude"] == hr.HARNESS_RESUME["claude"]
    assert "claude" in twm.LAUNCHABLE_AGENTS
    assert hr.detect_harness_from_argv(["node", "/usr/lib/node_modules/@anthropic-ai/claude-code/cli.js"]) == "claude"
    assert hr.detect_harness_from_argv(["claude", "--resume", "abc-123"]) == "claude"


def test_routes_sessions_classifies_claude_binary_and_node_wrapper_as_claude_agent():
    import routes_sessions as rs

    # Direct `claude` binary
    direct = rs.parse_pane_telemetry("✻ Welcome to Claude Code!\n> ", command="claude", session_name="aim-claude")
    assert direct["vessel"] == "claude"

    # Node wrapper running @anthropic-ai/claude-code
    node_wrapped = rs.parse_pane_telemetry(
        "● Read(backend/main.py)\n> ",
        command="node",
        session_name="my-repo",
        argv=["node", "/usr/local/lib/node_modules/@anthropic-ai/claude-code/cli.js"],
    )
    assert node_wrapped["vessel"] == "claude"

    # Plain node server without Claude argv or Claude TUI remains "service"
    plain_node = rs.parse_pane_telemetry(
        "VITE v7.0.0 ready in 240 ms",
        command="node",
        session_name="web-dev",
        argv=["node", "/app/node_modules/vite/bin/vite.js"],
    )
    assert plain_node["vessel"] == "service"


def test_claude_jsonl_live_turns_history_vault_fts_and_slash_commands(tmp_path, monkeypatch):
    import main
    import routes_forensics as rf

    claude_home = tmp_path / ".claude"
    agy_dir = tmp_path / ".gemini" / "antigravity-cli"
    grok_dir = tmp_path / ".grok"
    oc_dir = tmp_path / "opencode"
    fts_db = tmp_path / "forensics_348.db"
    repo_cwd = str(tmp_path / "demo-claude-repo")
    Path(repo_cwd).mkdir(parents=True, exist_ok=True)

    session_uuid = "07e48378-0cdf-41b6-a1aa-427fc7ec8a51"
    tx_file = _write_realistic_claude_transcript(claude_home, repo_cwd, session_uuid)
    # Sidechain subagent file should be ignored as a standalone session record
    (tx_file.parent / "agent-a90b81f.jsonl").write_text(
        json.dumps({"type": "user", "isSidechain": True, "cwd": repo_cwd, "message": {"role": "user", "content": "sub"}}) + "\n",
        encoding="utf-8",
    )

    monkeypatch.setenv("AIM_CLAUDE_HOME", str(claude_home))
    monkeypatch.setenv("AIM_AGY_APP_DATA_DIR", str(agy_dir))
    monkeypatch.setenv("AIM_GROK_HOME", str(grok_dir))
    monkeypatch.setenv("AIM_OPENCODE_DATA_DIR", str(oc_dir))
    monkeypatch.setenv("AIM_FORENSICS_DB", str(fts_db))
    monkeypatch.setenv("AIM_FORENSICS_DIR", str(tmp_path / "empty_vault"))

    # 1. Direct parse_jsonl_transcript parses user prompt, tool_use + tool_result output, thinking, and spoken summary
    turns = rf.parse_jsonl_transcript(str(tx_file))
    assert len(turns) == 3  # 1 human user + 2 assistant steps (meta & tool_result-only user lines excluded)
    assert turns[0]["role"] == "user"
    assert "Audit harness_registry.py" in turns[0]["content"]
    assert turns[1]["role"] == "assistant"
    assert "Checking harness detection" in turns[1]["thinking"]
    assert len(turns[1]["tool_calls"]) == 1
    assert turns[1]["tool_calls"][0]["name"] == "Read"
    assert "HARNESS_SPECS loaded successfully" in turns[1]["tool_calls"][0]["output"]
    assert "CLAUDE_PARITY_TOKEN_348" in turns[2]["content"]

    monkeypatch.setattr(
        rf,
        "_detect_active_session_pane_hint",
        lambda s: ("CLAUDE", repo_cwd),
    )

    token = "tok-348-admin"
    main.VALID_API_TOKENS[token] = {"role": "admin", "expires": time.time() + 3600}
    try:
        client = TestClient(main.app)
        headers = {"X-API-Token": token}

        # 2. Live CHAT VIEW endpoint merges multi-step Claude assistant turns + spoken summary
        live_res = client.get("/api/sessions/demo-claude-repo/live-turns", headers=headers)
        assert live_res.status_code == 200
        live_data = live_res.json()
        assert live_data["vessel"] == "CLAUDE"
        assert live_data["turn_count"] == 1
        turn0 = live_data["turns"][0]
        assert "Audit harness_registry.py" in turn0["user"]
        assert any("Read(" in pill for pill in turn0["tools"])
        assert "CLAUDE_PARITY_TOKEN_348" in turn0["body"]
        assert "Claude Code parity is verified" in turn0["spoken"]

        # 3. History Vault lists CLAUDE session with token usage (42k / 200k = 21.0%) and serves turns
        hist_res = client.get("/api/sessions/history?session=demo-claude-repo", headers=headers)
        assert hist_res.status_code == 200
        records = hist_res.json()["records"]
        assert len(records) == 1
        rec = records[0]
        assert rec["id"] == session_uuid
        assert rec["vessel"] == "CLAUDE"
        assert rec["turns"] == 1
        assert "42k" in rec["tokens"]

        rec_turns_res = client.get(f"/api/sessions/history/{session_uuid}/turns", headers=headers)
        assert rec_turns_res.status_code == 200
        assert rec_turns_res.json()["turn_count"] == 1

        # 4. FTS5 Global Search indexes ~/.claude/projects/*.jsonl
        fts_res = client.get("/api/forensics/search?q=CLAUDE_PARITY_TOKEN_348", headers=headers)
        assert fts_res.status_code == 200
        fts_hits = fts_res.json()["results"]
        assert len(fts_hits) >= 1
        assert fts_hits[0]["source_path"] == str(tx_file)

        # 5. Slash commands endpoint supports claude vessel
        slash_res = client.get("/api/sessions/demo-claude-repo/slash-commands?vessel=claude", headers=headers)
        assert slash_res.status_code == 200
        cmds = {c["cmd"] for c in slash_res.json().get("commands", [])}
        assert {"/compact", "/model", "/resume", "/cost"}.issubset(cmds)
    finally:
        main.VALID_API_TOKENS.pop(token, None)


def test_claude_cold_boot_exact_restore_and_frontend_badges(tmp_path):
    import pane_sessions as ps

    repo_root = Path(__file__).resolve().parents[2]
    cwd = "/home/operator/demo-claude-repo"
    tx = _write_realistic_claude_transcript(tmp_path / ".claude", cwd, "99aa88bb-1111-2222-3333-444455556666")
    assert tx.is_file()

    argv, source = ps.resolve_restore_argv(
        "claude",
        "demo-claude-repo:0.0",
        cwd,
        manifest={"version": 1, "panes": {}},
        home=str(tmp_path),
    )
    assert source == "store-recent"
    assert argv == ["claude", "-r", "99aa88bb-1111-2222-3333-444455556666"]

    fleet_sidebar = (repo_root / "frontend" / "src" / "components" / "FleetSidebar.jsx").read_text(encoding="utf-8")
    history_vault = (repo_root / "frontend" / "src" / "components" / "HistoryVault.jsx").read_text(encoding="utf-8")
    app_css = (repo_root / "frontend" / "src" / "App.css").read_text(encoding="utf-8")

    assert "claude: 'CLAUDE'" in fleet_sidebar
    assert "'CLAUDE'" in history_vault
    assert ".fleet-vessel-badge.vessel-claude" in app_css
