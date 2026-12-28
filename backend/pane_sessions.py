"""Exact per-pane agent session capture & resume for tmux workspace SAVE/RESTORE (#313).

Stdlib-only on purpose: imported both by the FastAPI backend and by
``scripts/aim_pane_resume.py`` (which tmux-resurrect runs inside each restored pane).

Flow:
  SAVE    -> capture_pane_sessions(): for every tmux pane running an agent CLI, resolve the
             exact conversation/session ID it is using and persist a 0600 manifest keyed by
             ``session:window.pane``.
  RESTORE -> tmux-resurrect relaunches each agent pane through aim_pane_resume.py, which calls
             resolve_restore_argv() to exec the harness-correct *exact* resume command.

ID resolution order per pane (most to least precise):
  1. open-file  : the agent process holds its own session file open (/proc/<pid>/fd)
  2. argv       : the agent was launched with an explicit ID (e.g. ``--conversation X``)
  3. store-recent: newest unclaimed session for that cwd in the harness's native store
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sqlite3
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from harness_registry import (
    HARNESS_RESUME,
    ID_FLAGS as _ID_FLAGS,
    INTERPRETER_BINARIES as _INTERPRETERS,
    OPEN_FILE_PATTERNS as _OPEN_FILE_PATTERNS,
    PACKAGE_MARKERS as _PACKAGE_MARKERS,
    RESUMABLE_HARNESSES,
    claude_project_slug,
    detect_harness_from_argv,
    normalize_cmd_token as _norm_name,
)

MANIFEST_VERSION = 1


# ---------------------------------------------------------------------------
# Command building
# ---------------------------------------------------------------------------


def build_resume_argv(harness: str, session_id: str | None = None, resume: bool = True, skip_permissions: bool = False) -> list[str]:
    """Return argv that launches ``harness``: exact resume when an ID is known, else latest, else fresh."""
    argv = [harness]
    if harness == "agy" and skip_permissions:
        argv.append("--dangerously-skip-permissions")
    if not resume:
        return argv
    spec = HARNESS_RESUME.get(harness) or {}
    exact = spec.get("exact")
    latest = spec.get("latest")
    if session_id and exact:
        argv.extend(part.replace("{id}", session_id) for part in exact)
    elif latest:
        argv.extend(latest)
    return argv


def argv_to_command(argv: list[str]) -> str:
    return " ".join(shlex.quote(part) for part in argv)


# ---------------------------------------------------------------------------
# Process inspection
# ---------------------------------------------------------------------------


def detect_harness(argv: list[str]) -> str | None:
    """Identify the agent harness from a process argv, or None for non-agent processes."""
    return detect_harness_from_argv(argv)


def explicit_session_id(harness: str, argv: list[str]) -> str | None:
    """Return a session ID passed explicitly on the command line, if any."""
    if harness == "codex":
        for i, tok in enumerate(argv[:-1]):
            if tok == "resume":
                nxt = argv[i + 1]
                return None if nxt.startswith("-") else nxt
        return None
    flags = _ID_FLAGS.get(harness, ())
    for i, tok in enumerate(argv):
        for flag in flags:
            if tok.startswith(flag + "="):
                val = tok.split("=", 1)[1]
                return val or None
            if tok == flag and i + 1 < len(argv):
                nxt = argv[i + 1]
                return None if nxt.startswith("-") else nxt
    return None


def session_id_from_open_files(harness: str, paths: list[str]) -> str | None:
    pattern = _OPEN_FILE_PATTERNS.get(harness)
    if pattern is None:
        return None
    for path in paths:
        match = pattern.search(path)
        if match:
            return match.group(1)
    return None


def _read_argv(pid: int) -> list[str]:
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return []
    return [part.decode("utf-8", "replace") for part in raw.split(b"\0") if part]


def _direct_children_from_proc(pid: int) -> list[int] | None:
    """Read direct child PIDs via /proc/<pid>/task/<tid>/children in O(threads) without scanning all OS PIDs (#429).

    Returns a sorted list of child PIDs, [] if the process exited, or None if the kernel
    does not expose /proc/<pid>/task/<tid>/children (triggering the legacy full-/proc fallback).
    """
    task_dir = f"/proc/{pid}/task"
    try:
        tids = os.listdir(task_dir)
    except FileNotFoundError:
        return []
    except OSError:
        return None
    if not tids:
        return []
    found_any_children_file = False
    kids: set[int] = set()
    for tid in tids:
        if not tid.isdigit():
            continue
        cpath = f"{task_dir}/{tid}/children"
        try:
            raw = Path(cpath).read_text(encoding="utf-8", errors="replace")
            found_any_children_file = True
        except FileNotFoundError:
            # Either the thread exited or the kernel lacks CONFIG_PROC_CHILDREN
            continue
        except OSError:
            continue
        for tok in raw.split():
            if tok.isdigit():
                kids.add(int(tok))
    if not found_any_children_file:
        # Distinguish exited process from missing CONFIG_PROC_CHILDREN
        if not os.path.exists(f"/proc/{pid}"):
            return []
        return None
    return sorted(kids)


def _process_tree_full_proc_fallback(root_pid: int, max_depth: int = 4) -> list[tuple[int, list[str]]]:
    """Legacy O(all_OS_PIDs) fallback used only when /proc/<pid>/task/<tid>/children is unavailable."""
    children: dict[int, list[int]] = {}
    try:
        entries = os.listdir("/proc")
    except OSError:
        return []
    for entry in entries:
        if not entry.isdigit():
            continue
        try:
            stat = Path(f"/proc/{entry}/stat").read_text(encoding="utf-8", errors="replace")
            ppid = int(stat.rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            continue
        children.setdefault(ppid, []).append(int(entry))

    result: list[tuple[int, list[str]]] = []
    frontier = [root_pid]
    seen = {root_pid}
    for _ in range(max_depth):
        nxt: list[int] = []
        for pid in frontier:
            for child in sorted(children.get(pid, [])):
                if child in seen:
                    continue
                seen.add(child)
                result.append((child, _read_argv(child)))
                nxt.append(child)
        frontier = nxt
        if not frontier:
            break
    return result


def process_tree(root_pid: int, max_depth: int = 4) -> list[tuple[int, list[str]]]:
    """Return (pid, argv) for every descendant of ``root_pid`` (breadth-first, excluding root) in O(subtree) (#429)."""
    if root_pid <= 0 or max_depth <= 0:
        return []
    result: list[tuple[int, list[str]]] = []
    frontier = [root_pid]
    seen = {root_pid}
    for _ in range(max_depth):
        nxt: list[int] = []
        for pid in frontier:
            direct = _direct_children_from_proc(pid)
            if direct is None:
                return _process_tree_full_proc_fallback(root_pid, max_depth=max_depth)
            for child in direct:
                if child in seen:
                    continue
                seen.add(child)
                result.append((child, _read_argv(child)))
                nxt.append(child)
        frontier = nxt
        if not frontier:
            break
    return result


def open_files(pid: int) -> list[str]:
    fd_dir = f"/proc/{pid}/fd"
    try:
        fds = os.listdir(fd_dir)
    except OSError:
        return []
    paths: list[str] = []
    for fd in fds:
        try:
            paths.append(os.readlink(os.path.join(fd_dir, fd)))
        except OSError:
            continue
    return paths


# ---------------------------------------------------------------------------
# Native session stores (newest first, scoped to cwd)
# ---------------------------------------------------------------------------


def _home(home: str | None) -> Path:
    return Path(home or os.path.expanduser("~"))


def _ro_query(db_path: Path, sql: str, params: tuple) -> list[tuple]:
    if not db_path.is_file():
        return []
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2.5)
        try:
            return con.execute(sql, params).fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return []


def _agy_candidates(cwd: str, home: Path) -> list[str]:
    db = Path(os.environ.get("AIM_AGY_APP_DIR", str(home / ".gemini" / "antigravity-cli"))) / "conversation_summaries.db"
    rows = _ro_query(
        db,
        "SELECT conversation_id, workspace_uris FROM conversation_summaries "
        "WHERE COALESCE(parent_conversation_id, '') = '' AND COALESCE(nesting_depth, 0) = 0 "
        "AND workspace_uris LIKE ? ORDER BY last_modified_time DESC LIMIT 50",
        (f"%{cwd}%",),
    )
    target = f"file://{cwd}"
    out: list[str] = []
    for cid, uris in rows:
        try:
            uri_list = json.loads(uris or "[]")
        except ValueError:
            continue
        if target in uri_list and cid:
            out.append(cid)
    return out


def _grok_candidates(cwd: str, home: Path) -> list[str]:
    base = home / ".grok" / "sessions" / quote(cwd, safe="")
    if not base.is_dir():
        return []
    found: list[tuple[float, str]] = []
    for entry in base.iterdir():
        events = entry / "events.jsonl"
        if entry.is_dir() and events.is_file():
            found.append((events.stat().st_mtime, entry.name))
    return [name for _, name in sorted(found, reverse=True)]


def _opencode_candidates(cwd: str, home: Path) -> list[str]:
    db = home / ".local" / "share" / "opencode" / "opencode.db"
    rows = _ro_query(
        db,
        "SELECT id FROM session WHERE directory = ? AND parent_id IS NULL AND time_archived IS NULL "
        "ORDER BY time_updated DESC LIMIT 50",
        (cwd,),
    )
    return [r[0] for r in rows if r and r[0]]


def _codex_candidates(cwd: str, home: Path, scan_limit: int = 400) -> list[str]:
    base = home / ".codex" / "sessions"
    if not base.is_dir():
        return []
    files = sorted(base.rglob("rollout-*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:scan_limit]
    out: list[str] = []
    for path in files:
        try:
            with path.open("r", encoding="utf-8", errors="replace") as fh:
                first = json.loads(fh.readline() or "{}")
        except (OSError, ValueError):
            continue
        payload = first.get("payload") if isinstance(first, dict) else None
        if isinstance(payload, dict) and payload.get("cwd") == cwd and payload.get("id"):
            out.append(str(payload["id"]))
    return out


def _claude_candidates(cwd: str, home: Path) -> list[str]:
    claude_root = Path(os.environ.get("AIM_CLAUDE_HOME", "").strip() or str(home / ".claude"))
    base = claude_root / "projects" / claude_project_slug(cwd)
    if not base.is_dir():
        return []
    files = sorted(
        (p for p in base.glob("*.jsonl") if not p.name.startswith("agent-")),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return [p.stem for p in files]


_STORE_RESOLVERS = {
    "agy": _agy_candidates,
    "grok": _grok_candidates,
    "opencode": _opencode_candidates,
    "codex": _codex_candidates,
    "claude": _claude_candidates,
}


def store_candidates(harness: str, cwd: str, home: str | None = None) -> list[str]:
    resolver = _STORE_RESOLVERS.get(harness)
    if resolver is None or not cwd:
        return []
    try:
        return resolver(cwd, _home(home))
    except OSError:
        return []


def _parse_store_timestamp(raw: object) -> float:
    if raw is None:
        return 0.0
    if isinstance(raw, (int, float)):
        val = float(raw)
        return val / 1000.0 if val > 1e12 else val
    text = str(raw).strip()
    if not text:
        return 0.0
    try:
        val = float(text)
        return val / 1000.0 if val > 1e12 else val
    except ValueError:
        pass
    try:
        norm = text.replace("Z", "+00:00")
        dt = datetime.fromisoformat(norm)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return 0.0


def _store_latest_with_mtime(harness: str, cwd: str, home: str | None = None) -> tuple[str | None, float]:
    """Return (latest_session_id, mtime_epoch) for a harness+cwd store (#414)."""
    if not cwd:
        return None, 0.0
    base_home = _home(home)
    try:
        if harness == "agy":
            db = Path(os.environ.get("AIM_AGY_APP_DIR", str(base_home / ".gemini" / "antigravity-cli"))) / "conversation_summaries.db"
            rows = _ro_query(
                db,
                "SELECT conversation_id, last_modified_time, workspace_uris FROM conversation_summaries "
                "WHERE COALESCE(parent_conversation_id, '') = '' AND COALESCE(nesting_depth, 0) = 0 "
                "AND workspace_uris LIKE ? ORDER BY last_modified_time DESC LIMIT 50",
                (f"%{cwd}%",),
            )
            target = f"file://{cwd}"
            for cid, lm, uris in rows:
                try:
                    uri_list = json.loads(uris or "[]")
                except ValueError:
                    continue
                if target in uri_list and cid:
                    return str(cid), _parse_store_timestamp(lm)
            return None, 0.0
        if harness == "opencode":
            db = base_home / ".local" / "share" / "opencode" / "opencode.db"
            rows = _ro_query(
                db,
                "SELECT id, time_updated FROM session WHERE directory = ? AND parent_id IS NULL "
                "AND time_archived IS NULL ORDER BY time_updated DESC LIMIT 1",
                (cwd,),
            )
            if rows and rows[0][0]:
                return str(rows[0][0]), _parse_store_timestamp(rows[0][1])
            return None, 0.0
        if harness == "grok":
            base = base_home / ".grok" / "sessions" / quote(cwd, safe="")
            if not base.is_dir():
                return None, 0.0
            found = [
                ((entry / "events.jsonl").stat().st_mtime, entry.name)
                for entry in base.iterdir()
                if entry.is_dir() and (entry / "events.jsonl").is_file()
            ]
            if found:
                mt, sid = max(found)
                return sid, float(mt)
            return None, 0.0
        if harness == "claude":
            claude_root = Path(os.environ.get("AIM_CLAUDE_HOME", "").strip() or str(base_home / ".claude"))
            base = claude_root / "projects" / claude_project_slug(cwd)
            if not base.is_dir():
                return None, 0.0
            files = [p for p in base.glob("*.jsonl") if not p.name.startswith("agent-")]
            if files:
                newest = max(files, key=lambda p: p.stat().st_mtime)
                return newest.stem, float(newest.stat().st_mtime)
            return None, 0.0
        if harness == "codex":
            base = base_home / ".codex" / "sessions"
            if not base.is_dir():
                return None, 0.0
            files = sorted(base.rglob("rollout-*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:400]
            for path in files:
                try:
                    with path.open("r", encoding="utf-8", errors="replace") as fh:
                        first = json.loads(fh.readline() or "{}")
                except (OSError, ValueError):
                    continue
                payload = first.get("payload") if isinstance(first, dict) else None
                if isinstance(payload, dict) and payload.get("cwd") == cwd and payload.get("id"):
                    return str(payload["id"]), float(path.stat().st_mtime)
            return None, 0.0
    except OSError:
        return None, 0.0
    return None, 0.0


# ---------------------------------------------------------------------------
# Capture (SAVE)
# ---------------------------------------------------------------------------


def _agent_process(pane_pid: int) -> tuple[str | None, list[tuple[int, list[str]]]]:
    """Return (harness, agent-subtree processes) for the pane process itself or its descendants."""
    if pane_pid <= 0:
        return None, []
    root_argv = _read_argv(pane_pid)
    tree = process_tree(pane_pid)
    candidates = [(pane_pid, root_argv), *tree] if root_argv else tree
    for idx, (_, argv) in enumerate(candidates):
        harness = detect_harness(argv)
        if harness:
            return harness, candidates[idx:]
    return None, []


def resolve_live_pane_session_id(pane_pid: int) -> tuple[str | None, str | None, str]:
    """Return (harness, session_id, source) for a live tmux pane via open FDs or explicit argv (#396, #429)."""
    pid_int = int(pane_pid or 0)
    if pid_int <= 0:
        return None, None, "none"

    # Fast-path (#429): when pane_pid itself is the agent binary (e.g., direct-exec agy.real),
    # inspect its open files / argv directly without traversing child processes at all.
    root_argv = _read_argv(pid_int)
    root_harness = detect_harness(root_argv) if root_argv else None
    if root_harness:
        sid = session_id_from_open_files(root_harness, open_files(pid_int))
        if sid:
            return root_harness, sid, "open-file"
        sid = explicit_session_id(root_harness, root_argv)
        if sid:
            return root_harness, sid, "argv"

    harness, procs = _agent_process(pid_int)
    if harness is None:
        return None, None, "none"
    for pid, _ in procs:
        sid = session_id_from_open_files(harness, open_files(pid))
        if sid:
            return harness, sid, "open-file"
    for _, argv in procs:
        if detect_harness(argv) == harness:
            sid = explicit_session_id(harness, argv)
            if sid:
                return harness, sid, "argv"
    return harness, None, "none"


def capture_pane_sessions(panes: list[dict], home: str | None = None) -> dict:
    """Build a manifest mapping each agent pane to its exact session ID.

    ``panes`` items: {"key": "session:window.pane", "pane_pid": int, "cwd": str}
    """
    entries: dict[str, dict] = {}
    pending: list[str] = []
    claimed: dict[tuple[str, str], set[str]] = {}

    for pane in panes:
        harness, procs = _agent_process(int(pane.get("pane_pid") or 0))
        if harness is None:
            continue
        cwd = str(pane.get("cwd") or "")
        sid, source = None, "none"
        for pid, _ in procs:
            sid = session_id_from_open_files(harness, open_files(pid))
            if sid:
                source = "open-file"
                break
        if not sid:
            for _, argv in procs:
                if detect_harness(argv) == harness:
                    sid = explicit_session_id(harness, argv)
                    if sid:
                        source = "argv"
                        break
        entries[pane["key"]] = {"harness": harness, "cwd": cwd, "session_id": sid, "source": source}
        if sid:
            claimed.setdefault((harness, cwd), set()).add(sid)
        else:
            pending.append(pane["key"])

    store_cache: dict[tuple[str, str], list[str]] = {}
    for key in pending:
        entry = entries[key]
        group = (entry["harness"], entry["cwd"])
        if group not in store_cache:
            store_cache[group] = store_candidates(entry["harness"], entry["cwd"], home=home)
        taken = claimed.setdefault(group, set())
        for cand in store_cache[group]:
            if cand not in taken:
                entry["session_id"] = cand
                entry["source"] = "store-recent"
                taken.add(cand)
                break

    return {"version": MANIFEST_VERSION, "captured_at": time.time(), "panes": entries}


# ---------------------------------------------------------------------------
# Manifest persistence
# ---------------------------------------------------------------------------


def manifest_path(home: str | None = None) -> Path:
    override = os.environ.get("AIM_PANE_SESSIONS_FILE", "").strip()
    if override:
        return Path(override)
    auth_dir = os.environ.get("AIM_AUTH_DIR", "").strip()
    if auth_dir and home is None:
        return Path(auth_dir) / "pane_sessions.json"
    return _home(home) / ".aim_pane_sessions.json"


def write_manifest(manifest: dict, home: str | None = None) -> Path:
    path = manifest_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".aim_pane_sessions.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, indent=2)
            fh.write("\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


def read_manifest(home: str | None = None) -> dict:
    empty = {"version": MANIFEST_VERSION, "captured_at": None, "panes": {}}
    path = manifest_path(home)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty
    if not isinstance(data, dict) or not isinstance(data.get("panes"), dict):
        return empty
    return data


def summarize_manifest(manifest: dict) -> dict:
    panes = (manifest or {}).get("panes") or {}
    exact = sum(1 for p in panes.values() if isinstance(p, dict) and p.get("session_id"))
    return {"agent_pane_count": len(panes), "exact_pane_count": exact}


def rename_session_in_manifest(old_name: str, new_name: str, home: str | None = None) -> int:
    """Re-key ``old_name:window.pane`` entries to ``new_name:window.pane`` (#363).

    Returns the count of migrated pane entries. No-op when the manifest does not exist
    or contains no keys matching ``old_name:``.
    """
    if not old_name or not new_name or old_name == new_name:
        return 0
    path = manifest_path(home)
    if not path.is_file():
        return 0
    manifest = read_manifest(home)
    panes = manifest.get("panes")
    if not isinstance(panes, dict) or not panes:
        return 0
    prefix = f"{old_name}:"
    migrated = 0
    new_panes: dict[str, dict] = {}
    for key, val in panes.items():
        if isinstance(key, str) and key.startswith(prefix):
            new_key = f"{new_name}:{key[len(prefix):]}"
            new_panes[new_key] = val
            migrated += 1
        else:
            new_panes[key] = val
    if migrated:
        manifest["panes"] = new_panes
        write_manifest(manifest, home)
    return migrated


# ---------------------------------------------------------------------------
# Restore
# ---------------------------------------------------------------------------


def resolve_restore_argv(
    harness: str,
    pane_key: str,
    cwd: str,
    manifest: dict,
    skip_permissions: bool = False,
    home: str | None = None,
) -> tuple[list[str], str]:
    """Return (argv, source) to relaunch ``harness`` in a restored pane."""
    panes_map = (manifest or {}).get("panes") or {}
    entry = panes_map.get(pane_key)
    if isinstance(entry, dict) and entry.get("harness") == harness and entry.get("session_id"):
        # #414: For single-pane (harness, cwd) workspaces, upgrade stale manifest pins when a newer
        # top-level conversation (e.g. post-/aim-handoff) was modified after manifest.captured_at.
        captured_at = _parse_store_timestamp((manifest or {}).get("captured_at"))
        effective_cwd = cwd or str(entry.get("cwd") or "")
        if captured_at > 0 and effective_cwd:
            same_group = sum(
                1
                for v in panes_map.values()
                if isinstance(v, dict)
                and v.get("harness") == harness
                and str(v.get("cwd") or "") == effective_cwd
            )
            if same_group <= 1:
                latest_id, latest_mtime = _store_latest_with_mtime(harness, effective_cwd, home=home)
                if latest_id and latest_id != entry["session_id"] and latest_mtime > captured_at + 5.0:
                    return build_resume_argv(harness, latest_id, skip_permissions=skip_permissions), "store-newer"
        return build_resume_argv(harness, entry["session_id"], skip_permissions=skip_permissions), "manifest"

    spec = HARNESS_RESUME.get(harness) or {}
    if spec.get("exact"):
        cands = store_candidates(harness, cwd, home=home)
        if cands:
            return build_resume_argv(harness, cands[0], skip_permissions=skip_permissions), "store-recent"
    if spec.get("latest"):
        return build_resume_argv(harness, None, skip_permissions=skip_permissions), "cli-latest"
    return build_resume_argv(harness, None, resume=False, skip_permissions=skip_permissions), "fresh"
