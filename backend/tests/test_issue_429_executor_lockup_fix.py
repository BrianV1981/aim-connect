"""Tests for #429: eliminating :8000 loop._default_executor starvation lockup.

Covers:
1. O(subtree) process_tree() via /proc/<pid>/task/<tid>/children without os.listdir("/proc").
2. Direct-exec fast path in resolve_live_pane_session_id() skipping child traversal.
3. Singleflight coalescing in collect_fleet_telemetry() under 16 concurrent callers (even with force_fresh=True).
4. Dedicated isolated executors in ws_handler.py (_PTY_READ_EXECUTOR) and routes_sessions.py (_FLEET_TELEMETRY_EXECUTOR).
"""

from __future__ import annotations

import concurrent.futures
import os
from pathlib import Path
import threading
import time
from unittest.mock import patch

import main  # noqa: F401
import pane_sessions as ps
import routes_sessions as rs
import ws_handler


def test_process_tree_uses_proc_children_without_listing_all_proc_pids(monkeypatch):
    """#429: process_tree() must traverse direct children in O(subtree) and never call os.listdir('/proc')."""
    fake_children = {
        100: [101, 102],
        101: [103],
        102: [],
        103: [],
    }
    fake_argv = {
        101: ["node", "server.js"],
        102: ["agy.real", "--conversation", "uuid-123"],
        103: ["python3", "worker.py"],
    }

    def forbid_full_proc_scan(path):
        if str(path) == "/proc":
            raise AssertionError("process_tree() must not scan all of /proc when task/*/children works (#429)")
        return os.listdir(path)

    monkeypatch.setattr(ps, "_direct_children_from_proc", lambda pid: fake_children.get(pid, []))
    monkeypatch.setattr(ps, "_read_argv", lambda pid: fake_argv.get(pid, []))
    monkeypatch.setattr(ps.os, "listdir", forbid_full_proc_scan)

    tree = ps.process_tree(100, max_depth=4)
    assert tree == [
        (101, ["node", "server.js"]),
        (102, ["agy.real", "--conversation", "uuid-123"]),
        (103, ["python3", "worker.py"]),
    ]


def test_resolve_live_pane_session_id_direct_exec_skips_process_tree(monkeypatch):
    """#429: When pane_pid is direct-exec agy.real with a presence lock FD or --conversation argv, never walk children."""
    def fail_if_tree_called(pid, max_depth=4):
        raise AssertionError("process_tree() should not be called when direct-exec pane_pid already yields session ID")

    monkeypatch.setattr(ps, "process_tree", fail_if_tree_called)
    monkeypatch.setattr(ps, "_read_argv", lambda pid: ["/usr/local/bin/agy.real", "--conversation", "11111111-2222-3333-4444-555555555555"])
    monkeypatch.setattr(ps, "open_files", lambda pid: ["/home/demo/.gemini/antigravity-cli/presence/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee.lock"])

    harness, sid, source = ps.resolve_live_pane_session_id(9001)
    assert harness == "agy"
    assert sid == "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    assert source == "open-file"

    # Also succeeds via explicit argv without walking process_tree when no lock FD is open
    monkeypatch.setattr(ps, "open_files", lambda pid: [])
    harness2, sid2, source2 = ps.resolve_live_pane_session_id(9001)
    assert harness2 == "agy"
    assert sid2 == "11111111-2222-3333-4444-555555555555"
    assert source2 == "argv"


def test_collect_fleet_telemetry_singleflight_coalesces_concurrent_fresh_stampede(monkeypatch):
    """#429: 16 concurrent force_fresh=True calls for the same session set execute ONLY ONE uncached telemetry pass."""
    rs._FLEET_SNAPSHOT_CACHE["ts"] = 0.0
    rs._FLEET_SNAPSHOT_CACHE["fresh_ts"] = 0.0
    rs._FLEET_SNAPSHOT_CACHE["sessions_key"] = ()
    rs._FLEET_SNAPSHOT_CACHE["fleet"] = []
    rs._FLEET_SNAPSHOT_CACHE["panes"] = []
    rs._FLEET_SINGLEFLIGHT_INFLIGHT.clear()

    exec_count = {"n": 0}
    lock = threading.Lock()
    entered = threading.Event()
    release = threading.Event()

    def slow_uncached(allowed_sessions, allowed_set, sessions_key, **kwargs):
        with lock:
            exec_count["n"] += 1
        entered.set()
        release.wait(timeout=5.0)
        fleet = [{"session_name": "aim-connect", "status": "IDLE"}]
        panes = [{"session_name": "aim-connect", "target": "aim-connect:0.0"}]
        rs._FLEET_SNAPSHOT_CACHE["ts"] = time.time()
        rs._FLEET_SNAPSHOT_CACHE["sessions_key"] = sessions_key
        rs._FLEET_SNAPSHOT_CACHE["fleet"] = list(fleet)
        rs._FLEET_SNAPSHOT_CACHE["panes"] = list(panes)
        return fleet, panes

    monkeypatch.setattr(rs, "_collect_fleet_telemetry_uncached", slow_uncached)

    results = []
    errors = []

    def worker():
        try:
            results.append(rs.collect_fleet_telemetry(["aim-connect"], force_fresh=True, _use_singleflight=True))
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(16)]
    for t in threads:
        t.start()
    assert entered.wait(timeout=3.0), "Leader thread did not enter uncached scan"
    time.sleep(0.05)  # Give followers time to coalesce on the singleflight Event
    release.set()
    for t in threads:
        t.join(timeout=5.0)

    assert not errors
    assert len(results) == 16
    assert exec_count["n"] == 1, f"Expected singleflight to coalesce 16 callers into 1 scan, got {exec_count['n']}"

    # Immediate follow-up ?fresh=1 within _FLEET_FRESH_MIN_INTERVAL_S also reuses the just-computed snapshot
    rs.collect_fleet_telemetry(["aim-connect"], force_fresh=True, _use_singleflight=True)
    assert exec_count["n"] == 1


def test_collect_fleet_telemetry_fresh_bypasses_non_fresh_cache_and_inflight(monkeypatch):
    """#430: Explicit ?fresh=1 bypasses non-fresh snapshots & in-flight non-fresh polls while still coalescing fresh storms."""
    rs._FLEET_SNAPSHOT_CACHE.update(
        {"ts": 0.0, "fresh_ts": 0.0, "sessions_key": (), "fleet": [], "panes": []}
    )
    rs._FLEET_SINGLEFLIGHT_INFLIGHT.clear()

    calls = []

    def fake_uncached(allowed_sessions, allowed_set, sessions_key, **kwargs):
        is_fresh = bool(kwargs.get("force_fresh"))
        calls.append(is_fresh)
        fleet = [{"session_name": "aim-connect", "step": len(calls), "fresh": is_fresh}]
        panes = [{"session_name": "aim-connect", "target": "aim-connect:0.0"}]
        completed_ts = time.time()
        rs._FLEET_SNAPSHOT_CACHE["ts"] = completed_ts
        if is_fresh:
            rs._FLEET_SNAPSHOT_CACHE["fresh_ts"] = completed_ts
        rs._FLEET_SNAPSHOT_CACHE["sessions_key"] = sessions_key
        rs._FLEET_SNAPSHOT_CACHE["fleet"] = list(fleet)
        rs._FLEET_SNAPSHOT_CACHE["panes"] = list(panes)
        return fleet, panes

    monkeypatch.setattr(rs, "_collect_fleet_telemetry_uncached", fake_uncached)

    # 1. Initial non-fresh poll caches ts (not fresh_ts)
    f1, _ = rs.collect_fleet_telemetry(["aim-connect"], force_fresh=False, _use_singleflight=True)
    assert f1[0]["step"] == 1
    assert calls == [False]

    # 2. Immediate non-fresh poll hits 2.0s cache
    f2, _ = rs.collect_fleet_telemetry(["aim-connect"], force_fresh=False, _use_singleflight=True)
    assert f2[0]["step"] == 1
    assert calls == [False]

    # 3. Immediate explicit ?fresh=1 bypasses the non-fresh snapshot (#308)
    f3, _ = rs.collect_fleet_telemetry(["aim-connect"], force_fresh=True, _use_singleflight=True)
    assert f3[0]["step"] == 2
    assert f3[0]["fresh"] is True
    assert calls == [False, True]

    # 4. Immediate back-to-back ?fresh=1 within _FLEET_FRESH_MIN_INTERVAL_S coalesces (#429)
    f4, _ = rs.collect_fleet_telemetry(["aim-connect"], force_fresh=True, _use_singleflight=True)
    assert f4[0]["step"] == 2
    assert calls == [False, True]

    # 5. Resetting ts=0.0 invalidates fresh_ts cache hits too
    rs._FLEET_SNAPSHOT_CACHE["ts"] = 0.0
    f5, _ = rs.collect_fleet_telemetry(["aim-connect"], force_fresh=True, _use_singleflight=True)
    assert f5[0]["step"] == 3
    assert calls == [False, True, True]

    # 6. An explicit force_fresh=True does not piggyback on an in-flight non-fresh scan
    rs._FLEET_SNAPSHOT_CACHE.update(
        {"ts": 0.0, "fresh_ts": 0.0, "sessions_key": (), "fleet": [], "panes": []}
    )
    rs._FLEET_SINGLEFLIGHT_INFLIGHT.clear()
    non_fresh_entered = threading.Event()
    non_fresh_release = threading.Event()

    def gated_uncached(allowed_sessions, allowed_set, sessions_key, **kwargs):
        is_fresh = bool(kwargs.get("force_fresh"))
        if not is_fresh:
            non_fresh_entered.set()
            non_fresh_release.wait(timeout=5.0)
        return fake_uncached(allowed_sessions, allowed_set, sessions_key, **kwargs)

    monkeypatch.setattr(rs, "_collect_fleet_telemetry_uncached", gated_uncached)

    bg_result = []
    t_bg = threading.Thread(
        target=lambda: bg_result.append(
            rs.collect_fleet_telemetry(["aim-connect"], force_fresh=False, _use_singleflight=True)
        )
    )
    t_bg.start()
    assert non_fresh_entered.wait(timeout=3.0)

    # Fresh request completes independently while non-fresh is still blocked
    f6, _ = rs.collect_fleet_telemetry(["aim-connect"], force_fresh=True, _use_singleflight=True)
    assert f6[0]["fresh"] is True
    non_fresh_release.set()
    t_bg.join(timeout=5.0)
    assert len(bg_result) == 1


def test_pty_reads_and_telemetry_use_isolated_dedicated_executors():
    """#429: ws_handler PTY reads and routes_sessions telemetry use separate ThreadPoolExecutors, never loop._default_executor."""
    assert isinstance(ws_handler._PTY_READ_EXECUTOR, concurrent.futures.ThreadPoolExecutor)
    assert isinstance(rs._FLEET_TELEMETRY_EXECUTOR, concurrent.futures.ThreadPoolExecutor)
    assert ws_handler._PTY_READ_EXECUTOR is not rs._FLEET_TELEMETRY_EXECUTOR

    ws_src = Path(ws_handler.__file__).read_text(encoding="utf-8")
    rs_src = Path(rs.__file__).read_text(encoding="utf-8")
    assert "run_in_executor(_PTY_READ_EXECUTOR, _read_pty_coalesced" in ws_src
    assert "run_in_executor(None, _read_pty_coalesced" not in ws_src
    assert "run_in_executor(_FLEET_TELEMETRY_EXECUTOR, _get_sessions_sync" in rs_src
    assert "asyncio.to_thread(_get_sessions_sync" not in rs_src
