"""TDD regression suite for Issue #414:
1. Repair empty pane_title column-shifted lines & prevent \\t\\t collapse in tmux-resurrect snapshots.
2. Repair MCP/child-process hijack (e.g. mcp_lancedb.py overwriting agy.real pane_full_command) using manifest.
3. Resume newer single-pane conversations when manifest is stale (store-newer) while keeping multi-pane pins.
4. Guarded --autosave mode in scripts/aim_pane_resume.py + portable systemd autosave timer templates.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pane_sessions as ps
import tmux_workspace_manager as twm

WORKTREE_ROOT = Path(__file__).resolve().parents[2]
SYSTEMD_DIR = WORKTREE_ROOT / "scripts" / "systemd"
BOOT_RESTORE_SH = WORKTREE_ROOT / "scripts" / "boot-restore.sh"
RESUME_SCRIPT = WORKTREE_ROOT / "scripts" / "aim_pane_resume.py"


def _make_agy_store(home: Path, rows: list[tuple[str, str, str, str, int]]) -> None:
    app = home / ".gemini" / "antigravity-cli"
    app.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(app / "conversation_summaries.db")
    con.execute(
        "CREATE TABLE conversation_summaries (conversation_id text, last_modified_time datetime NOT NULL, "
        "workspace_uris text NOT NULL, parent_conversation_id text, nesting_depth integer)"
    )
    for cid, ts, cwd, parent, depth in rows:
        con.execute(
            "INSERT INTO conversation_summaries VALUES (?,?,?,?,?)",
            (cid, ts, json.dumps([f"file://{cwd}"]), parent, depth),
        )
    con.commit()
    con.close()


def test_sanitize_repairs_empty_pane_title_shift_and_mcp_child_hijack():
    raw_tsv = "\n".join(
        [
            # Shifted line caused by empty pane_title collapsing \t\t in tmux-resurrect
            "pane\tdemo-ld\t0\t1\t:*\t0\t:/workspace/demo-ld\t1\tagy.real\t1412\t:",
            # Normal 11-column line with empty pane_title (must become '-' to stop restore.sh IFS collapse)
            "pane\tdemo-blank\t0\t1\t:*\t0\t\t:/workspace/demo-blank\t1\tagy.real\t:/usr/local/bin/agy.real",
            # MCP child process hijacked pane_full_command
            "pane\tdemo-mmo\t0\t1\t:*\t0\tHOST\t:/workspace/demo-mmo\t1\tagy.real\t:/opt/venv/bin/python3 /opt/.aim_core/mcp_lancedb.py",
            # Normal shell pane stays untouched
            "pane\tdemo-shell\t0\t1\t:*\t0\tHOST\t:/workspace/demo-shell\t1\tbash\t:",
            "window\tdemo-ld\t0\t:agy.real\t1\t:*\t67af,105x39,0,0,10\t:",
            "window\tdemo-blank\t0\t:agy.real\t1\t:*\t67af,105x39,0,0,11\t:",
            "window\tdemo-mmo\t0\t:agy.real\t1\t:*\t67af,105x39,0,0,12\t:",
            "window\tdemo-shell\t0\t:bash\t1\t:*\t67af,105x39,0,0,13\t:",
            "state\tdemo-ld\tdemo-mmo",
        ]
    )
    manifest = {
        "version": 1,
        "captured_at": 1798181252.0,
        "panes": {
            "demo-ld:0.0": {
                "harness": "agy",
                "cwd": "/workspace/demo-ld",
                "session_id": "11111111-1111-4111-8111-111111111111",
                "source": "open-file",
            },
            "demo-blank:0.0": {
                "harness": "agy",
                "cwd": "/workspace/demo-blank",
                "session_id": "22222222-2222-4222-8222-222222222222",
                "source": "open-file",
            },
            "demo-mmo:0.0": {
                "harness": "agy",
                "cwd": "/workspace/demo-mmo",
                "session_id": "33333333-3333-4333-8333-333333333333",
                "source": "open-file",
            },
        },
    }

    repaired, kept = twm.filter_resurrect_snapshot_text(raw_tsv, manifest=manifest)
    assert kept == ["demo-blank", "demo-ld", "demo-mmo", "demo-shell"]
    pane_map = {}
    for ln in repaired.splitlines():
        if ln.startswith("pane\t"):
            pts = ln.split("\t")
            assert len(pts) == 11, f"Expected 11 columns, got {len(pts)}: {ln!r}"
            pane_map[pts[1]] = pts

    # 1. demo-ld column shift repaired cleanly
    assert pane_map["demo-ld"][6] == "-"
    assert pane_map["demo-ld"][7] == ":/workspace/demo-ld"
    assert pane_map["demo-ld"][8] == "1"
    assert pane_map["demo-ld"][9] == "agy"
    assert pane_map["demo-ld"][10] == ":agy"

    # 2. demo-blank empty pane_title normalized to '-'
    assert pane_map["demo-blank"][6] == "-"
    assert pane_map["demo-blank"][7] == ":/workspace/demo-blank"
    assert "agy" in pane_map["demo-blank"][10]

    # 3. demo-mmo MCP python child replaced with authoritative agy harness command
    assert pane_map["demo-mmo"][7] == ":/workspace/demo-mmo"
    assert pane_map["demo-mmo"][9] == "agy"
    assert pane_map["demo-mmo"][10] == ":agy"
    assert "mcp_lancedb" not in pane_map["demo-mmo"][10]

    # 4. demo-shell unchanged
    assert pane_map["demo-shell"][9] == "bash"
    assert pane_map["demo-shell"][10] == ":"


def test_stale_single_pane_manifest_resumes_newer_conversation_while_multipane_stays_pinned(tmp_path):
    cwd = "/workspace/demo-repo"
    old_id = "aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa"
    new_id = "bbbbbbbb-2222-4222-8222-bbbbbbbbbbbb"
    other_id = "cccccccc-3333-4333-8333-cccccccccccc"

    _make_agy_store(
        tmp_path,
        [
            (old_id, "2026-12-25 01:40:00+00:00", cwd, "", 0),
            (new_id, "2026-12-28 01:59:45+00:00", cwd, "", 0),
        ],
    )
    captured_ts = datetime(2026, 12, 25, 1, 47, 31, tzinfo=timezone.utc).timestamp()

    # Single-pane workspace with stale Dec 25 manifest -> should upgrade to Dec 28 conversation
    single_manifest = {
        "version": 1,
        "captured_at": captured_ts,
        "panes": {
            "demo-repo:0.0": {"harness": "agy", "cwd": cwd, "session_id": old_id, "source": "open-file"},
        },
    }
    argv, source = ps.resolve_restore_argv(
        "agy", "demo-repo:0.0", cwd, single_manifest, skip_permissions=True, home=str(tmp_path)
    )
    assert source == "store-newer"
    assert new_id in argv

    # Two panes sharing exact same (harness, cwd) -> preserve exact per-pane pins
    multi_manifest = {
        "version": 1,
        "captured_at": captured_ts,
        "panes": {
            "demo-repo:0.0": {"harness": "agy", "cwd": cwd, "session_id": old_id, "source": "open-file"},
            "demo-repo:0.1": {"harness": "agy", "cwd": cwd, "session_id": other_id, "source": "open-file"},
        },
    }
    argv_m, source_m = ps.resolve_restore_argv(
        "agy", "demo-repo:0.0", cwd, multi_manifest, skip_permissions=True, home=str(tmp_path)
    )
    assert source_m == "manifest"
    assert old_id in argv_m


def test_autosave_systemd_templates_and_boot_restore_always_sanitizes():
    svc = SYSTEMD_DIR / "aim-resurrect-autosave.service"
    tmr = SYSTEMD_DIR / "aim-resurrect-autosave.timer"
    assert svc.is_file()
    assert tmr.is_file()
    svc_text = svc.read_text(encoding="utf-8")
    tmr_text = tmr.read_text(encoding="utf-8")
    assert "__REPO_ROOT__/scripts/aim_pane_resume.py --autosave" in svc_text
    assert "OnUnitActiveSec=" in tmr_text

    boot_text = BOOT_RESTORE_SH.read_text(encoding="utf-8")
    assert "filter_resurrect_snapshot_text" in boot_text
    assert "read_manifest" in boot_text

    resume_text = RESUME_SCRIPT.read_text(encoding="utf-8")
    assert "--autosave" in resume_text
