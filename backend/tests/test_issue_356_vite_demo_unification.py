"""TDD regression suite for Issue #356 (CONN-EGM-012 — Option A Vite Demo Unification):
Verifies `docs/demo/` is built directly from the real React `frontend/` via `vite build --mode demo`,
eliminating the drifted 12,092-LOC Vanilla JS clone and `innerHTML` attribute XSS sinks while
supporting Browser Back/Forward/Reload, `{ version, macros }` import, Claude Code, Selective Restore,
InfoBubbles, Bookmark Folders, and `sessionAutoScroll` ON by default.
"""

from __future__ import annotations

import subprocess
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
DEMO_DIR = REPO_ROOT / "docs" / "demo"


def test_demo_mock_backend_node_suite():
    test_file = REPO_ROOT / "frontend" / "src" / "demo" / "mockBackend.test.js"
    proc = subprocess.run(
        ["node", "--test", str(test_file)],
        cwd=str(REPO_ROOT / "frontend"),
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert proc.returncode == 0, f"node --test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"


def test_docs_demo_is_vite_react_bundle_with_zero_legacy_innerhtml_clone():
    assert (DEMO_DIR / "index.html").is_file()
    assert (DEMO_DIR / "assets" / "demo-app.js").is_file()
    assert not (DEMO_DIR / "app.js").exists(), "Legacy Vanilla JS docs/demo/app.js must be removed"
    assert not (DEMO_DIR / "styles.css").exists(), "Legacy Vanilla CSS docs/demo/styles.css must be removed"

    index_html = (DEMO_DIR / "index.html").read_text(encoding="utf-8")
    assert "./assets/demo-app.js" in index_html
    assert 'id="root"' in index_html

    bundle_js = "\n".join(
        p.read_text(encoding="utf-8") for p in sorted((DEMO_DIR / "assets").glob("*.js"))
    )
    # Verify real v2.0+ React cockpit features are compiled into the demo bundle
    assert "CLAUDE" in bundle_js
    assert "SELECT SAVED SESSIONS TO RESTORE" in bundle_js
    assert "Bookmark" in bundle_js or "NEW FOLDER" in bundle_js
    assert "OFF by default (#292)" not in bundle_js
