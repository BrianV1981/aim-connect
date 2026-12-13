"""TDD suite for Issue #375 — Mode B User=aim-analyst systemd Sync, Tenant ACLs & Capability Parity:
1. Tracked `scripts/systemd/aim-connect-mode-b.service` & `docs/MODE_B_SYSTEMD_ISOLATION.md` mirror live `aim-ld#661` directives.
2. `_commit_workspace_memory` passes `-c safe.directory=<ws_dir>` and commits `memory-wiki/` + `HANDOFF.md` cleanly even across service-user ownership boundaries.
3. End-to-end J.O.S.H.U.A. AI-Analyst capability parity under read-only `shared_database/joshua.db` (`0440`) and `0750` workspace ACLs:
   - `AGENTS.md` + `HANDOFF.md` + `memory-wiki/` system-prompt loading & `update_memory_wiki` git commit
   - `query_leads_sql` & `search_leads` (`?mode=ro`)
   - `export_lead_table` (`.csv` & `.xlsx`) + single-use `/download/agent-<op_id>`
   - `web_recon` IP-pinned outbound HTTPS research
   - `email_lead_report` outbound email delivery + `sent_reports/` receipt archiving
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import sqlite3
import stat
import subprocess
import time
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import main
import routes_agents
import routes_joshua_analyst as rja
import ws_handler

WORKTREE_ROOT = Path(__file__).resolve().parents[2]
TEST_GW_SECRET = "b" * 64


def _mint_jwt(email: str, secret: str = TEST_GW_SECRET) -> str:
    payload = {"e": email, "p": "ai-analyst", "exp": int(time.time() + 3600)}
    p_b64 = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii").rstrip("=")
    mac = hmac.new(secret.encode("utf-8"), p_b64.encode("utf-8"), hashlib.sha256).digest()
    s_b64 = base64.urlsafe_b64encode(mac).decode("ascii").rstrip("=")
    return f"{p_b64}.{s_b64}"


def test_mode_b_systemd_manifest_and_docs_sync_with_live_aim_analyst_sandbox():
    """#375: Tracked Mode B systemd manifest & docs include all production aim-analyst directives."""
    unit_file = WORKTREE_ROOT / "scripts" / "systemd" / "aim-connect-mode-b.service"
    doc_file = WORKTREE_ROOT / "docs" / "MODE_B_SYSTEMD_ISOLATION.md"
    unit_txt = unit_file.read_text(encoding="utf-8")
    doc_txt = doc_file.read_text(encoding="utf-8")

    for required in (
        "User=aim-analyst",
        "Group=aim-analyst",
        "KillMode=process",
        "MemoryMax=2G",
        "CPUQuota=150%",
        "UMask=0007",
        "NoNewPrivileges=true",
        "PrivateTmp=true",
        "ProtectSystem=strict",
        "InaccessiblePaths=",
        "ReadOnlyPaths=",
        "ReadWritePaths=",
        "AIM_AUTH_DIR=",
        "AIM_ENABLE_HOSTED_MODULES=true",
        "AIM_ENABLE_PUBLIC_TUI_WS=false",
        "AIM_ALLOW_SUBSCRIBER_BYOK=false",
        "AIM_JOSHUA_SQL_TIMEOUT_MS=2500",
        "AIM_JOSHUA_HIDE_INTERNAL_TOOL_EVENTS=true",
    ):
        assert required in unit_txt, f"Missing {required!r} in scripts/systemd/aim-connect-mode-b.service"

    for doc_topic in (
        "UMask=0007",
        "InaccessiblePaths=",
        "1770",
        "0750",
        "safe.directory",
    ):
        assert doc_topic in doc_txt, f"Missing {doc_topic!r} in docs/MODE_B_SYSTEMD_ISOLATION.md"


def test_end_to_end_analyst_capabilities_under_read_only_db_and_safe_directory_git(monkeypatch, tmp_path):
    """#375: Verify system prompt, SQL, CSV/XLSX export + /download, web_recon, email_lead_report, & wiki git commits."""
    monkeypatch.setenv("AIM_ENABLE_HOSTED_MODULES", "true")
    monkeypatch.setenv("AIM_GATEWAY_SIGNING_SECRET", TEST_GW_SECRET)
    monkeypatch.setattr(rja, "AGENT_WORKSPACES_DIR", str(tmp_path))
    monkeypatch.setattr(routes_agents, "AGENT_WORKSPACES_DIR", str(tmp_path))

    seat_email = "analyst375@example.org"
    tok = _mint_jwt(seat_email)
    _email, wid, ws_dir, raw_tok = rja._resolve_seat_context(token=tok)
    assert stat.S_IMODE(os.stat(ws_dir).st_mode) == 0o750

    # Initialize git repo inside workspace to test _commit_workspace_memory safe.directory handling
    subprocess.run(["git", "init", "-q"], cwd=str(ws_dir), check=True)
    (ws_dir / "AGENTS.md").write_text("# J.O.S.H.U.A. Territory Directive\nPrioritize Pinellas signage permits.\n", encoding="utf-8")
    (ws_dir / "HANDOFF.md").write_text("# Session Handoff\nFollow up on Harbor Sign Co.\n", encoding="utf-8")
    (ws_dir / "memory-wiki" / "index.md").write_text("# Wiki Index\n- [Territory](pages/territory.md)\n", encoding="utf-8")

    # Seed read-only SQLite shared_database/joshua.db (0440 read-only permissions)
    db_path = ws_dir / "shared_database" / "joshua.db"
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            """
            CREATE TABLE master_leads (
                id INTEGER PRIMARY KEY,
                business_name TEXT,
                address TEXT,
                city TEXT,
                state TEXT,
                zip TEXT,
                contact_phone TEXT,
                contact_email TEXT,
                source TEXT,
                muted TEXT DEFAULT '0'
            )
            """
        )
        conn.execute(
            "INSERT INTO master_leads (business_name, address, city, state, zip, contact_phone, contact_email, source, muted) "
            "VALUES ('Harbor Sign Co', '100 Main St', 'Clearwater', 'FL', '33755', '727-555-0144', 'ops@example.org', 'DBPR', '0')"
        )
        conn.execute(
            "INSERT INTO master_leads (business_name, address, city, state, zip, contact_phone, contact_email, source, muted) "
            "VALUES ('Hidden Muted Row', '999 Secret Rd', 'Clearwater', 'FL', '33755', '727-555-0000', 'mute@example.org', 'DBPR', '1')"
        )
        conn.commit()
    finally:
        conn.close()
    os.chmod(db_path, 0o440)

    try:
        # 1. System prompt loads AGENTS.md, HANDOFF.md, memory-wiki/index.md, & live schema
        sys_prompt = rja._build_joshua_system_prompt(ws_dir, seat_email, wid)
        assert "Prioritize Pinellas signage permits." in sys_prompt
        assert "Follow up on Harbor Sign Co." in sys_prompt
        assert "[Territory](pages/territory.md)" in sys_prompt
        assert "master_leads" in sys_prompt

        # 2. Read-only SQLite query_leads_sql & search_leads work on 0440 joshua.db while filtering muted='1'
        q_json, _ = asyncio.run(
            rja.dispatch_joshua_tool(
                "query_leads_sql",
                {"query": "SELECT business_name, city FROM master_leads"},
                ws_dir=ws_dir,
                seat_email=seat_email,
                operator_id=wid,
                raw_token=raw_tok,
            )
        )
        q_res = json.loads(q_json)
        assert q_res["ok"] is True
        assert [r["business_name"] for r in q_res["rows"]] == ["Harbor Sign Co"]

        s_json, _ = asyncio.run(
            rja.dispatch_joshua_tool(
                "search_leads",
                {"city": "Clearwater"},
                ws_dir=ws_dir,
                seat_email=seat_email,
                operator_id=wid,
                raw_token=raw_tok,
            )
        )
        s_res = json.loads(s_json)
        assert s_res["ok"] is True
        assert len(s_res["rows"]) == 1

        # 3. export_lead_table (.csv & .xlsx) + single-use /download/agent-<wid>
        client = TestClient(main.app, client=("127.0.0.1", 55378))
        for fmt in ("csv", "xlsx"):
            ex_json, ex_ui = asyncio.run(
                rja.dispatch_joshua_tool(
                    "export_lead_table",
                    {"sql_query": "SELECT business_name, city, contact_phone FROM master_leads", "format": fmt, "filename_stem": f"clearwater_{fmt}"},
                    ws_dir=ws_dir,
                    seat_email=seat_email,
                    operator_id=wid,
                    raw_token=raw_tok,
                )
            )
            ex_res = json.loads(ex_json)
            dl_path = ex_ui["export_file"]["download_path"]
            assert raw_tok not in dl_path
            dl_resp = client.get(dl_path)
            assert dl_resp.status_code == 200, f"Download failed for {fmt}: {dl_resp.text}"
            assert ex_res["row_count"] == 1

        # 4. web_recon IP-pinned outbound HTTPS research
        monkeypatch.setattr(
            rja.socket,
            "getaddrinfo",
            lambda host, port, *a, **kw: [(2, 1, 6, "", ("93.184.216.34", port))],
        )
        monkeypatch.setattr(
            rja,
            "_http_get_pinned_ip",
            lambda parsed, pinned_ip, port, ua, timeout=12: (
                200,
                {},
                b"<html><title>Harbor Sign Co</title><body>Call (727) 555-0144 sales@harborsign.example</body></html>",
            ),
        )
        wr_json, _ = asyncio.run(
            rja.dispatch_joshua_tool(
                "web_recon",
                {"url": "https://harborsign.example/contact"},
                ws_dir=ws_dir,
                seat_email=seat_email,
                operator_id=wid,
                raw_token=raw_tok,
            )
        )
        wr_res = json.loads(wr_json)
        assert wr_res["ok"] is True
        assert "sales@harborsign.example" in wr_res["emails"]

        # 5. email_lead_report outbound delivery + sent_reports/ archive
        sent_messages: list[tuple[str, list[str]]] = []
        monkeypatch.setenv("AIM_SMTP_HOST", "smtp.example.org")
        monkeypatch.setenv("AIM_SMTP_PORT", "587")
        monkeypatch.setenv("AIM_SMTP_USER", "noreply@example.org")
        monkeypatch.setenv("AIM_SMTP_PASS", "smtp-test-secret")
        monkeypatch.setenv("AIM_MAIL_FROM", "Analyst <noreply@example.org>")

        def fake_send_mime(msg, recipient, smtp_cfg):
            sent_messages.append((msg["Subject"], [recipient]))

        with patch("routes_joshua_analyst._send_sandbox_relay_mime", side_effect=fake_send_mime):
            em_json, _ = asyncio.run(
                rja.dispatch_joshua_tool(
                    "email_lead_report",
                    {
                        "subject": "Clearwater Call Sheet",
                        "markdown_body": "## Top Lead\n- **Harbor Sign Co** (`727-555-0144`)",
                    },
                    ws_dir=ws_dir,
                    seat_email=seat_email,
                    operator_id=wid,
                    raw_token=raw_tok,
                )
            )
        em_res = json.loads(em_json)
        assert em_res.get("ok") is True
        assert sent_messages == [("Clearwater Call Sheet", [seat_email])]
        assert list((ws_dir / "sent_reports").glob("*.md"))

        # 6. update_memory_wiki commits to workspace git using `-c safe.directory=<ws_dir>`
        captured_git_cmds: list[list[str]] = []
        real_create_subproc = asyncio.create_subprocess_exec

        async def spy_subproc(*cmd, **kwargs):
            captured_git_cmds.append([str(c) for c in cmd])
            return await real_create_subproc(*cmd, **kwargs)

        with patch("routes_joshua_analyst.asyncio.create_subprocess_exec", side_effect=spy_subproc):
            wk_json, _ = asyncio.run(
                rja.dispatch_joshua_tool(
                    "update_memory_wiki",
                    {
                        "page_slug": "pinellas-notes",
                        "title": "Pinellas Notes",
                        "content": "Harbor Sign Co expanding Clearwater shop.",
                        "handoff_summary": "Ready for Clearwater outreach.",
                    },
                    ws_dir=ws_dir,
                    seat_email=seat_email,
                    operator_id=wid,
                    raw_token=raw_tok,
                )
            )
        assert json.loads(wk_json)["ok"] is True
        assert any(f"safe.directory={ws_dir.resolve()}" in " ".join(c) for c in captured_git_cmds)
        git_log = subprocess.run(
            ["git", "log", "--oneline", "-n", "1"],
            cwd=str(ws_dir),
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        assert "Update memory-wiki: pinellas-notes" in git_log
    finally:
        os.chmod(db_path, 0o640)
