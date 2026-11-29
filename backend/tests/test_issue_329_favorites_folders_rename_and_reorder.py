import os
import time

import pytest
from fastapi.testclient import TestClient

import main
import routes_browser


@pytest.fixture
def admin_ctx(monkeypatch, tmp_path):
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    monkeypatch.setenv("AIM_BROWSER_STATE_DIR", str(state_dir))
    monkeypatch.setenv("AIM_BROWSER_CDP_PORT", "65438")

    tok = "e" * 64
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 3600,
        "user": "operator",
        "role": "admin",
        "prefix": "",
    }
    yield {"token": tok, "state_dir": state_dir}
    main.VALID_API_TOKENS.pop(tok, None)


def test_favorites_folders_rename_move_reorder_and_legacy_compat(admin_ctx):
    """#329: Verify folder creation, bookmark folder assignment, PATCH rename/move, PUT reorder, and safe folder deletion."""
    client = TestClient(main.app)
    headers = {"X-API-Token": admin_ctx["token"]}

    # 1. Create two bookmarks on root bar
    r_b1 = client.post("/api/browser/favorites", headers=headers, json={"url": "https://google.com", "title": "Google"})
    r_b2 = client.post("/api/browser/favorites", headers=headers, json={"url": "https://labs.google/fx/tools/flow", "title": "Flow"})
    assert r_b1.status_code == 200 and r_b2.status_code == 200
    b1_id = r_b1.json()["favorite"]["id"]
    b2_id = r_b2.json()["favorite"]["id"]

    # 2. Create a folder on the Favorites bar
    r_folder = client.post("/api/browser/favorites/folders", headers=headers, json={"title": "AI Tools"})
    assert r_folder.status_code == 200
    folder_id = r_folder.json()["folder"]["id"]
    assert r_folder.json()["folder"]["type"] == "folder"
    assert r_folder.json()["folder"]["title"] == "AI Tools"

    # 3. Move Flow into "AI Tools" folder & rename it via PATCH
    r_patch = client.patch(
        f"/api/browser/favorites/{b2_id}",
        headers=headers,
        json={"title": "Google Flow Studio", "folderId": folder_id},
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["item"]["title"] == "Google Flow Studio"
    assert r_patch.json()["item"]["folderId"] == folder_id

    # 4. Rename the folder itself via PATCH
    r_rename_folder = client.patch(
        f"/api/browser/favorites/{folder_id}",
        headers=headers,
        json={"title": "Video & AI"},
    )
    assert r_rename_folder.status_code == 200
    assert r_rename_folder.json()["item"]["title"] == "Video & AI"

    # 5. Reorder root bar so folder comes BEFORE Google bookmark
    r_order = client.put(
        "/api/browser/favorites/order",
        headers=headers,
        json={"ids": [folder_id, b1_id, b2_id]},
    )
    assert r_order.status_code == 200
    assert [f["id"] for f in r_order.json()["favorites"]] == [folder_id, b1_id, b2_id]

    # 6. Deleting the folder preserves bookmarks inside it by promoting them cleanly to the root bar
    r_del_folder = client.delete(f"/api/browser/favorites/{folder_id}", headers=headers)
    assert r_del_folder.status_code == 200
    remaining = r_del_folder.json()["favorites"]
    assert [f["id"] for f in remaining] == [b1_id, b2_id]
    promoted_flow = next(f for f in remaining if f["id"] == b2_id)
    assert promoted_flow["folderId"] == ""


def test_browser_pane_exposes_favorite_folders_rename_and_drag_drop():
    pane_path = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "src", "components", "BrowserPane.jsx")
    )
    with open(pane_path, "r", encoding="utf-8") as fh:
        src = fh.read()
    assert "/api/browser/favorites/folders" in src
    assert "/api/browser/favorites/order" in src
    assert "folderPlus" in src
