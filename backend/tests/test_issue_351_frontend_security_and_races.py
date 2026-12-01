"""TDD regression suite for Issue #351 (CONN-EGM-006):
- Same-origin `/api/` guard & `Headers` preservation in `window.fetch`
- Split-pane `<Keyboard>` Monaco `hasTextFocus()` routing & unmount cleanup
- Macro import explicit 3-choice (`Merge`, `Replace`, `Cancel` no-op) + safe `localStorage` `JSON.parse`
- `/ws` pending handshake tracking (`pendingWs` / coordinator), reconnect timer cleanup & WebAuthn `e2eeSecret` sync
"""

from __future__ import annotations

import subprocess
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]


def test_frontend_client_security_utils_node_suite():
    test_file = REPO_ROOT / "frontend" / "src" / "clientSecurityUtils.test.js"
    proc = subprocess.run(
        ["node", "--test", str(test_file)],
        cwd=str(REPO_ROOT / "frontend"),
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert proc.returncode == 0, f"node --test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"


def test_app_file_explorer_and_macro_modal_wire_issue_351_guards():
    app_jsx = (REPO_ROOT / "frontend" / "src" / "App.jsx").read_text(encoding="utf-8")
    file_exp_jsx = (REPO_ROOT / "frontend" / "src" / "components" / "FileExplorer.jsx").read_text(encoding="utf-8")
    macro_modal_jsx = (REPO_ROOT / "frontend" / "src" / "components" / "MacroLibraryModal.jsx").read_text(encoding="utf-8")

    # 1. Fetch interceptor uses createApiFetchInterceptor (no raw `urlStr.includes('/api/')`)
    assert "createApiFetchInterceptor" in app_jsx
    assert "urlStr.includes('/api/')" not in app_jsx

    # 2. Mobile <Keyboard> checks shouldRouteVirtualKeyToEditor and FileExplorer nulls editorRef on dispose
    assert "shouldRouteVirtualKeyToEditor(showFiles, editorRef.current)" in app_jsx
    assert "onDidDispose" in file_exp_jsx
    assert "editorRef.current = null" in file_exp_jsx

    # 3. MacroLibraryModal has zero `window.confirm` replace trap and App.jsx has zero raw `JSON.parse(localStorage`
    assert "window.confirm(" not in macro_modal_jsx
    assert "pendingImport" in macro_modal_jsx
    assert "JSON.parse(localStorage" not in app_jsx
    assert "safeJsonParse(" in app_jsx

    # 4. WebSocket coordinator tracks pending handshakes & timers, and handleWebAuthnLogin passes passedE2eeSecret
    assert "wsCoordinatorRef" in app_jsx
    assert "authenticate(null, null, 'admin', passedE2eeSecret)" in app_jsx
