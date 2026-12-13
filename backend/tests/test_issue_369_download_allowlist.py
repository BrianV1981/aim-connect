import base64
import hashlib
import hmac
import json
import os
import time

from fastapi.testclient import TestClient

import main
import routes_agents
import ws_handler

TEST_SECRET = "a" * 64


def _mint_jwt(email: str, purpose: str = "ai-analyst", ttl: int = 600) -> str:
    payload = {"p": purpose, "e": email, "exp": int(time.time()) + ttl}
    b64 = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    sig = base64.urlsafe_b64encode(
        hmac.new(TEST_SECRET.encode(), b64.encode(), hashlib.sha256).digest()
    ).decode().rstrip("=")
    return f"{b64}.{sig}"


def test_mode_b_download_enforces_export_subdir_and_extension_allowlist(monkeypatch, tmp_path):
    """#369 (CONN-025): GET /download/{agent_id} permits only exports/*.{csv,xlsx} & sent_reports/*.{md,csv,xlsx}."""
    monkeypatch.setenv("AIM_ENABLE_HOSTED_MODULES", "true")
    monkeypatch.setenv("AIM_GATEWAY_SIGNING_SECRET", TEST_SECRET)
    monkeypatch.setattr(routes_agents, "AGENT_WORKSPACES_DIR", str(tmp_path))

    email = "subscriber@example.org"
    ws_id = ws_handler.resolve_workspace_id_for_email(email)
    ws_dir = tmp_path / f"agent-{ws_id}"
    (ws_dir / "exports").mkdir(parents=True)
    (ws_dir / "sent_reports").mkdir(parents=True)
    (ws_dir / "shared_database").mkdir(parents=True)
    (ws_dir / ".git").mkdir(parents=True)

    # Allowed artifacts
    (ws_dir / "exports" / "leads_20261212.csv").write_text("id,business_name\n1,Acme\n", encoding="utf-8")
    (ws_dir / "exports" / "leads_20261212.xlsx").write_bytes(b"PK\x03\x04minimal_xlsx")
    (ws_dir / "sent_reports" / "20261212_summary.md").write_text("# Report\n", encoding="utf-8")

    # Sensitive workspace files that MUST return HTTP 403
    (ws_dir / "shared_database" / "joshua.db").write_bytes(b"SQLite format 3\x00SECRET_MUTED_ROWS")
    (ws_dir / "shared_database" / "joshua.db-wal").write_bytes(b"WAL_DATA")
    (ws_dir / "conversations.db").write_bytes(b"SQLite format 3\x00CONVERSATIONS")
    (ws_dir / ".env").write_text("SECRET_KEY=do_not_leak\n", encoding="utf-8")
    (ws_dir / ".git" / "config").write_text("[core]\n", encoding="utf-8")
    (ws_dir / "staging_root.csv").write_text("raw,internal\n1,secret\n", encoding="utf-8")
    (ws_dir / "exports" / ".hidden.csv").write_text("hidden\n", encoding="utf-8")
    (ws_dir / "exports" / "dump.db").write_bytes(b"SQLite format 3\x00")
    (ws_dir / "sent_reports" / "20261212_summary.html").write_text("<script>alert(1)</script>", encoding="utf-8")
    (ws_dir / "sent_reports" / "20261212_summary.json").write_text('{"smtp":"receipt"}', encoding="utf-8")

    # Symlink inside exports/ pointing to shared_database/joshua.db
    os.symlink(ws_dir / "shared_database" / "joshua.db", ws_dir / "exports" / "sneaky.csv")

    tok = _mint_jwt(email)
    client = TestClient(main.app, client=("127.0.0.1", 55369))

    for allowed_rel in (
        "exports/leads_20261212.csv",
        "/exports/leads_20261212.csv",
        "exports/leads_20261212.xlsx",
        "sent_reports/20261212_summary.md",
    ):
        if allowed_rel.startswith("/"):
            # Absolute-prefixed paths must NOT resolve against host root
            r_abs = client.get(f"/download/agent-{ws_id}", params={"filepath": allowed_rel, "token": tok})
            assert r_abs.status_code == 403
        else:
            resp = client.get(f"/download/agent-{ws_id}", params={"filepath": allowed_rel, "token": tok})
            assert resp.status_code == 200, f"Expected 200 for {allowed_rel}, got {resp.status_code}"

    for blocked_rel in (
        "shared_database/joshua.db",
        "shared_database/joshua.db-wal",
        "conversations.db",
        ".env",
        ".git/config",
        "staging_root.csv",
        "exports/.hidden.csv",
        "exports/dump.db",
        "exports/sneaky.csv",
        "sent_reports/20261212_summary.html",
        "sent_reports/20261212_summary.json",
        str(ws_dir / "exports" / "leads_20261212.csv"),
    ):
        resp = client.get(f"/download/agent-{ws_id}", params={"filepath": blocked_rel, "token": tok})
        assert resp.status_code == 403, f"Expected 403 for {blocked_rel}, got {resp.status_code}"
