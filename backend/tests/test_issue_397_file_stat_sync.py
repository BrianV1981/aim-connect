"""TDD suite for #397: GET /api/file/stat endpoint and security guards."""

import os
import time

import pytest
from fastapi.testclient import TestClient

import main


@pytest.fixture
def client():
    return TestClient(main.app)


@pytest.fixture
def admin_token():
    tok = "test-admin-token-397"
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 1800,
        "user": "admin",
        "role": "admin",
        "prefix": "",
    }
    yield tok
    main.VALID_API_TOKENS.pop(tok, None)


def test_file_stat_returns_mtime_and_size_and_updates_when_modified(client, admin_token, tmp_path, monkeypatch):
    """#397: GET /api/file/stat returns mtime & size_bytes and tracks external agent file writes."""
    monkeypatch.setenv("AIM_EXTRA_ALLOWED_ROOT", str(tmp_path))
    handoff = tmp_path / "HANDOFF.md"
    handoff.write_text("# Old Handoff\n", encoding="utf-8")
    t1 = 1700000100.0
    os.utime(handoff, (t1, t1))

    res1 = client.get(f"/api/file/stat?path={handoff}", headers={"x-api-token": admin_token})
    assert res1.status_code == 200
    d1 = res1.json()
    assert d1["path"] == str(handoff)
    assert abs(d1["mtime"] - t1) < 1e-3
    assert d1["size_bytes"] == len("# Old Handoff\n".encode("utf-8"))

    handoff.write_text("# Updated Handoff\nNew baton state.\n", encoding="utf-8")
    t2 = 1700000200.0
    os.utime(handoff, (t2, t2))

    res2 = client.get(f"/api/file/stat?path={handoff}", headers={"x-api-token": admin_token})
    assert res2.status_code == 200
    d2 = res2.json()
    assert d2["mtime"] > d1["mtime"]
    assert d2["size_bytes"] > d1["size_bytes"]


def test_file_stat_requires_auth_and_blocks_traversal(client, admin_token, tmp_path, monkeypatch):
    """#397: GET /api/file/stat enforces auth and secure_path traversal boundaries."""
    monkeypatch.setenv("AIM_EXTRA_ALLOWED_ROOT", str(tmp_path))
    f = tmp_path / "notes.md"
    f.write_text("ok", encoding="utf-8")

    unauth = client.get(f"/api/file/stat?path={f}")
    assert unauth.status_code in (401, 403)

    trav = client.get("/api/file/stat?path=/etc/passwd", headers={"x-api-token": admin_token})
    assert trav.status_code in (403, 404)

    missing = client.get(f"/api/file/stat?path={tmp_path / 'missing.md'}", headers={"x-api-token": admin_token})
    assert missing.status_code == 404
