"""#344: Eliminate white out-of-scope PWA bar via scope_extensions, web-app-origin-association & dark #050505 chrome."""

import json
from pathlib import Path

from fastapi.testclient import TestClient

import main
import node_identity as ni

WORKTREE_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_PUBLIC = WORKTREE_ROOT / "frontend" / "public"


def test_build_pwa_scope_extensions_and_origin_association():
    """#344: Blink-compliant scope_extensions + Chromium ParseAssociatedWebApps top-level GURL manifest IDs."""
    peers = [
        {"label": "OCI Cloud (API)", "url": "https://api.leaddeeds.com", "color": "#00B8FF"},
        {"label": "Self Mirror", "url": "https://aim.leaddeeds.com/cockpit", "color": "#00FFA3"},
        {"label": "Local Dev HTTP", "url": "http://localhost:8000", "color": "#F59E0B"},
        {"label": "Secondary Rig", "url": "https://lab.leaddeeds.com:8443/subpath", "color": "#A855F7"},
    ]

    exts = ni.build_pwa_scope_extensions(peers, current_host="aim.leaddeeds.com")
    assert exts == [
        {"type": "origin", "origin": "https://api.leaddeeds.com"},
        {"type": "origin", "origin": "https://lab.leaddeeds.com:8443"},
    ]

    assoc = ni.build_web_app_origin_association(peers, current_host="aim.leaddeeds.com")
    # Canonical root manifest IDs for HTTPS peers (excluding self-host and non-HTTPS)
    assert assoc["https://api.leaddeeds.com/"] == {"scope": "/"}
    assert assoc["https://lab.leaddeeds.com:8443/"] == {"scope": "/"}
    # Legacy #306 ?id=<slug> manifest IDs (both full label slug and stripped-parenthetical base slug)
    assert assoc["https://api.leaddeeds.com/?id=oci-cloud-%28api%29"] == {"scope": "/"}
    assert assoc["https://api.leaddeeds.com/?id=oci-cloud"] == {"scope": "/"}
    assert not any(k.startswith("https://aim.leaddeeds.com") for k in assoc)
    assert not any(k.startswith("http://localhost") for k in assoc)


def test_manifest_preserves_dark_theme_color_and_emits_scope_extensions(monkeypatch, tmp_path):
    """#344: Customized manifest keeps theme_color=#050505, canonical id/scope/start_url='/', and emits scope_extensions."""
    auth_dir = tmp_path / "auth_344"
    auth_dir.mkdir()
    dist_dir = tmp_path / "dist_344"
    dist_dir.mkdir()
    (dist_dir / "manifest.json").write_bytes((FRONTEND_PUBLIC / "manifest.json").read_bytes())
    (dist_dir / "index.html").write_text("<!doctype html><title>A.I.M. Connect</title>", encoding="utf-8")

    monkeypatch.setattr(main, "AUTH_STATE_DIR", str(auth_dir))
    ni.save_node_identity(
        str(auth_dir),
        {
            "node_label": "9800X3D Home",
            "monogram": "HOME",
            "app_color": "#00FFA3",
            "peer_servers": [
                {"label": "OCI Cloud (API)", "url": "https://api.leaddeeds.com", "color": "#00B8FF"},
                {"label": "9800X3D Home", "url": "https://aim.leaddeeds.com", "color": "#00FFA3"},
            ],
        },
    )

    resp = main._render_frontend_file(str(dist_dir), "manifest.json", request_host="aim.leaddeeds.com")
    assert resp.status_code == 200
    assert "no-store" in resp.headers.get("cache-control", "")
    manifest = json.loads(resp.body.decode("utf-8"))

    assert manifest["short_name"] == "9800X3D Home"
    assert manifest["id"] == "/"
    assert manifest["start_url"] == "/"
    assert manifest["scope"] == "/"
    assert manifest["theme_color"].lower() == "#050505"
    assert manifest["background_color"].lower() == "#050505"
    assert manifest["scope_extensions"] == [
        {"type": "origin", "origin": "https://api.leaddeeds.com"},
    ]


def test_well_known_web_app_origin_association_endpoint(monkeypatch, tmp_path):
    """#344: Public GET /.well-known/web-app-origin-association returns JSON (not SPA HTML) with no-store headers."""
    auth_dir = tmp_path / "auth_wk"
    auth_dir.mkdir()
    monkeypatch.setattr(main, "AUTH_STATE_DIR", str(auth_dir))
    ni.save_node_identity(
        str(auth_dir),
        {
            "node_label": "OCI Cloud",
            "monogram": "OCI",
            "app_color": "#00B8FF",
            "peer_servers": [
                {"label": "9800X3D Home", "url": "https://aim.leaddeeds.com", "color": "#00FFA3"},
            ],
        },
    )

    client = TestClient(main.app)
    res = client.get("/.well-known/web-app-origin-association", headers={"host": "api.leaddeeds.com"})
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("application/json")
    assert "no-store" in res.headers.get("cache-control", "")

    payload = res.json()
    assert payload["https://aim.leaddeeds.com/"] == {"scope": "/"}
    assert payload["https://aim.leaddeeds.com/?id=9800x3d-home"] == {"scope": "/"}
