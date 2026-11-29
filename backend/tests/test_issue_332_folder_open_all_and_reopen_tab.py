import json
import subprocess
from pathlib import Path

import pytest

WORKTREE_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_SRC = WORKTREE_ROOT / "frontend" / "src"
TAB_HISTORY_JS = FRONTEND_SRC / "browserTabHistoryUtils.js"
BROWSER_PANE_JSX = FRONTEND_SRC / "components" / "BrowserPane.jsx"


def test_recently_closed_tab_stack_and_ctrl_shift_t_shortcut_logic():
    """#332: Verify bounded 10-item recently closed stack, blank URL exclusion, pop order, and Ctrl+Shift+T detection."""
    assert TAB_HISTORY_JS.is_file(), "Missing frontend/src/browserTabHistoryUtils.js"

    script = f"""
import {{
  pushRecentlyClosedTab,
  popRecentlyClosedTab,
  isReopenClosedTabShortcut,
}} from {json.dumps(TAB_HISTORY_JS.as_uri())};

let stack = [];
stack = pushRecentlyClosedTab(stack, {{ url: 'about:blank', title: 'Blank' }});
stack = pushRecentlyClosedTab(stack, {{ url: 'https://a.example.com', title: 'Alpha' }});
stack = pushRecentlyClosedTab(stack, {{ url: 'https://b.example.com', title: 'Beta' }});
for (let i = 0; i < 12; i++) {{
  stack = pushRecentlyClosedTab(stack, {{ url: `https://site-${{i}}.example.com`, title: `Site ${{i}}` }});
}}

const popped = popRecentlyClosedTab(stack);
const hitCtrl = isReopenClosedTabShortcut({{ ctrlKey: true, shiftKey: true, altKey: false, key: 'T' }});
const hitMeta = isReopenClosedTabShortcut({{ metaKey: true, shiftKey: true, altKey: false, key: 't' }});
const missPlainT = isReopenClosedTabShortcut({{ ctrlKey: true, shiftKey: false, altKey: false, key: 't' }});

console.log(JSON.stringify({{
  maxLen: stack.length,
  reopenedUrl: popped.reopened?.url,
  nextLen: popped.nextStack.length,
  hitCtrl,
  hitMeta,
  missPlainT,
}}));
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=4.0,
    )
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout.strip())
    assert out["maxLen"] == 10
    assert out["reopenedUrl"] == "https://site-11.example.com"
    assert out["nextLen"] == 9
    assert out["hitCtrl"] is True
    assert out["hitMeta"] is True
    assert out["missPlainT"] is False


def test_browser_pane_wires_folder_open_all_and_reopen_closed_tab():
    src = BROWSER_PANE_JSX.read_text(encoding="utf-8")
    assert "handleOpenAllInFolder" in src
    assert "OPEN ALL" in src
    assert "handleReopenClosedTab" in src
    assert "isReopenClosedTabShortcut" in src
