"""Workspace OS Mode, J.O.S.H.U.A. Vessel Seat Telemetry, & `./aim mode --json` Runner (#440, #441).

Distinguishes controlled autopilot `aim-joshua-vessel` seats (`os_mode = "joshua-vessel"`)
from full developer `aim-joshua` repositories (`os_mode = "joshua"`) and plain directories
(`os_mode = "standard"`), aligning directly with `aim-joshua` `v1.11.1+` / `#215`.

Also executes `<workspace>/aim mode {status|toggle|auto|developer} --json` (`<200ms`, zero network)
for the 3-dot sidebar session menu **Auto Memory Mode** toggle while refusing mode switches on the
upstream `aim-joshua` kernel repository itself.
"""

from __future__ import annotations

import collections
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import threading
from typing import Any

DEFAULT_VESSEL_CONTEXT_WINDOW = 1_000_000
DEFAULT_VESSEL_WARN_TOKENS = 300_000
DEFAULT_VESSEL_CLIFF_TOKENS = 500_000

VESSEL_MODE_ALIASES = frozenset({"vessel", "joshua-vessel", "aim-joshua-vessel", "aim-vessel", "auto", "easy", "on"})
JOSHUA_MODE_ALIASES = frozenset({"joshua", "aim-joshua", "developer", "dev", "standard", "off"})

VALID_MODE_CLI_ACTIONS = frozenset(
    {"status", "toggle", "auto", "vessel", "easy", "on", "developer", "dev", "standard", "off"}
)
AUTO_MODE_CLI_ACTIONS = frozenset({"auto", "vessel", "easy", "on"})
VALID_VESSEL_TEMPLATES = frozenset({"personal", "concierge", "analyst"})

VESSEL_HIDDEN_SLASH_SKILLS = frozenset(
    {
        "/aim-handoff",
        "/handoff",
        "/aim-memory-wiki",
        "/aim-gitops",
        "/aim-projects",
    }
)

_UPSTREAM_PYPROJECT_RE = re.compile(r'(?m)^\s*name\s*=\s*["\']aim-joshua["\']\s*$')
_UPSTREAM_GIT_REMOTE_RE = re.compile(r"(?i)(?:github\.com[:/][^/\s]+/aim-joshua(?:\.git)?\b|/aim-joshua\.git\b)")

_CACHE_LOCK = threading.Lock()
_WORKSPACE_MODE_CACHE: "collections.OrderedDict[tuple[str, str], tuple[tuple[float, ...], dict[str, Any]]]" = (
    collections.OrderedDict()
)
_MAX_CACHE_ENTRIES = 256


class WorkspaceModeError(Exception):
    """Structured error raised when `./aim mode --json` cannot execute or is refused."""

    def __init__(self, status_code: int, detail: str, payload: dict[str, Any] | None = None) -> None:
        super().__init__(detail)
        self.status_code = int(status_code)
        self.detail = str(detail)
        self.payload = dict(payload) if isinstance(payload, dict) else {}


def clear_workspace_mode_cache() -> None:
    """Clear cached workspace OS mode classifications (used after toggles and in unit tests)."""
    with _CACHE_LOCK:
        _WORKSPACE_MODE_CACHE.clear()


def _safe_mtime(path: Path) -> float:
    try:
        if path.is_symlink():
            return -2.0
        return path.stat().st_mtime
    except OSError:
        return -1.0


def _is_regular_non_symlink_file(path: Path) -> bool:
    try:
        return not path.is_symlink() and path.is_file()
    except OSError:
        return False


def _read_json_regular_file(path: Path, max_bytes: int = 262_144) -> dict[str, Any] | None:
    if not _is_regular_non_symlink_file(path):
        return None
    try:
        if path.stat().st_size > max_bytes:
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _normalize_main_workspace_root(raw_dir: str | Path) -> Path | None:
    try:
        root = Path(os.path.realpath(str(raw_dir)))
    except OSError:
        return None
    if not root.is_dir():
        return None
    parts = root.parts
    if len(parts) >= 3 and parts[-2] == "workspace" and parts[-1].startswith("issue-"):
        candidate_parent = root.parents[1]
        if candidate_parent.is_dir():
            root = candidate_parent
    return root


def is_upstream_aim_joshua_repo(workspace_dir: str | Path | None) -> bool:
    """Zero-subprocess check matching `aim_cli.is_upstream_engine_repo()` (#441 / `aim-joshua#215`)."""
    if not workspace_dir:
        return False
    root = _normalize_main_workspace_root(workspace_dir)
    if root is None:
        return False
    if root.name == "aim-joshua":
        return True
    pyproject = root / "pyproject.toml"
    if _is_regular_non_symlink_file(pyproject):
        try:
            if pyproject.stat().st_size <= 131_072:
                txt = pyproject.read_text(encoding="utf-8", errors="ignore")
                if _UPSTREAM_PYPROJECT_RE.search(txt):
                    return True
        except OSError:
            pass
    git_cfg = root / ".git" / "config"
    if _is_regular_non_symlink_file(git_cfg):
        try:
            if git_cfg.stat().st_size <= 131_072:
                txt = git_cfg.read_text(encoding="utf-8", errors="ignore")
                if _UPSTREAM_GIT_REMOTE_RE.search(txt):
                    return True
        except OSError:
            pass
    return False


def has_joshua_cli_runtime(root: Path) -> bool:
    """Return True if `<workspace>/aim` (or `joshua_os/.aim_core`) is installed in `root`."""
    for launcher_name in ("aim", "aim.cmd", "aim.ps1"):
        if _is_regular_non_symlink_file(root / launcher_name):
            return True
    core_dir = root / "joshua_os" / ".aim_core"
    try:
        return not core_dir.is_symlink() and core_dir.is_dir()
    except OSError:
        return False


def _count_wiki_pages(root: Path) -> int:
    pages_dir = root / "memory-wiki" / "pages"
    try:
        if pages_dir.is_symlink() or not pages_dir.is_dir():
            return 0
        count = 0
        for entry in os.scandir(pages_dir):
            if entry.name.endswith(".md") and not entry.is_symlink() and entry.is_file(follow_symlinks=False):
                count += 1
        return count
    except OSError:
        return 0


def _probe_conversations_db(db_path: Path) -> dict[str, Any]:
    """Read active Baton-Relay generation & token telemetry from `conversations.db` (`?mode=ro`)."""
    fallback = {
        "gen_number": 1,
        "handoff_armed": False,
        "message_count": 0,
        "db_tokens": 0,
        "has_conversations_db": False,
    }
    if not _is_regular_non_symlink_file(db_path):
        return fallback
    for sidecar in (Path(f"{db_path}-wal"), Path(f"{db_path}-shm"), Path(f"{db_path}-journal")):
        if sidecar.is_symlink():
            return fallback

    uri = f"file:{db_path.as_posix()}?mode=ro"
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=0.4, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        tables = {
            str(r[0])
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')").fetchall()
        }
        if "threads" in tables:
            cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(threads)").fetchall()}
            gen_expr = "gen_number" if "gen_number" in cols else "1 AS gen_number"
            armed_expr = "handoff_armed" if "handoff_armed" in cols else "0 AS handoff_armed"
            msg_expr = "message_count" if "message_count" in cols else "0 AS message_count"
            tok_expr = "tokens_est" if "tokens_est" in cols else "0 AS tokens_est"
            prompt_expr = "last_prompt_tokens" if "last_prompt_tokens" in cols else "0 AS last_prompt_tokens"
            status_where = "WHERE UPPER(status) = 'ACTIVE'" if "status" in cols else ""
            order_clause = (
                "ORDER BY gen_number DESC, updated_at DESC"
                if ("gen_number" in cols and "updated_at" in cols)
                else ("ORDER BY gen_number DESC" if "gen_number" in cols else "")
            )
            row = conn.execute(
                f"SELECT {gen_expr}, {armed_expr}, {msg_expr}, {tok_expr}, {prompt_expr} "
                f"FROM threads {status_where} {order_clause} LIMIT 1"
            ).fetchone()
            if row is None and status_where:
                row = conn.execute(
                    f"SELECT {gen_expr}, {armed_expr}, {msg_expr}, {tok_expr}, {prompt_expr} "
                    f"FROM threads {order_clause} LIMIT 1"
                ).fetchone()
            if row is not None:
                gen_num = max(1, int(row["gen_number"] or 1))
                armed = bool(int(row["handoff_armed"] or 0))
                msg_cnt = max(0, int(row["message_count"] or 0))
                db_tok = max(int(row["last_prompt_tokens"] or 0), int(row["tokens_est"] or 0), 0)
                return {
                    "gen_number": gen_num,
                    "handoff_armed": armed,
                    "message_count": msg_cnt,
                    "db_tokens": db_tok,
                    "has_conversations_db": True,
                }
            return {**fallback, "has_conversations_db": True}

        if "generations" in tables:
            cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(generations)").fetchall()}
            gen_col = "generation_number" if "generation_number" in cols else "id"
            tok_col = "total_tokens" if "total_tokens" in cols else "0"
            status_where = "WHERE UPPER(status) = 'ACTIVE'" if "status" in cols else ""
            row = conn.execute(
                f"SELECT {gen_col} AS gen_num, {tok_col} AS tok FROM generations "
                f"{status_where} ORDER BY {gen_col} DESC LIMIT 1"
            ).fetchone()
            if row is not None:
                return {
                    "gen_number": max(1, int(row["gen_num"] or 1)),
                    "handoff_armed": False,
                    "message_count": 0,
                    "db_tokens": max(0, int(row["tok"] or 0)),
                    "has_conversations_db": True,
                }
            return {**fallback, "has_conversations_db": True}
    except Exception:
        return fallback
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    return fallback


def compute_vessel_context_tier(
    tokens_used: int,
    *,
    warn_tokens: int = DEFAULT_VESSEL_WARN_TOKENS,
    cliff_tokens: int = DEFAULT_VESSEL_CLIFF_TOKENS,
    handoff_armed: bool = False,
) -> str:
    """Compute context meter tier against Vessel auto-baton thresholds (`300k` warn / `500k` cliff)."""
    safe_warn = max(1, int(warn_tokens or DEFAULT_VESSEL_WARN_TOKENS))
    safe_cliff = max(safe_warn + 1, int(cliff_tokens or DEFAULT_VESSEL_CLIFF_TOKENS))
    used = max(0, int(tokens_used or 0))
    if used >= safe_cliff:
        return "critical"
    if handoff_armed or used >= safe_warn:
        return "warning"
    return "normal"


def _default_standard_result() -> dict[str, Any]:
    return {
        "os_mode": "standard",
        "controlled_memory": False,
        "is_joshua_enabled": False,
        "is_upstream_kernel": False,
        "requires_manual_handoff": False,
        "requires_manual_wiki": False,
        "default_harness": "",
        "vessel_meta": None,
    }


def detect_workspace_os_mode(
    workspace_dir: str | Path | None,
    *,
    tmux_os_mode: str = "",
) -> dict[str, Any]:
    """Classify `workspace_dir` as `'joshua-vessel'`, `'joshua'`, or `'standard'` with cached seat telemetry."""
    clean_tmux_mode = (tmux_os_mode or "").strip().lower()
    raw_dir = str(workspace_dir or "").strip()

    if not raw_dir:
        if clean_tmux_mode in VESSEL_MODE_ALIASES:
            return {
                "os_mode": "joshua-vessel",
                "controlled_memory": True,
                "is_joshua_enabled": True,
                "is_upstream_kernel": False,
                "requires_manual_handoff": False,
                "requires_manual_wiki": False,
                "default_harness": "opencode",
                "vessel_meta": {
                    "vessel_name": "J.O.S.H.U.A. Vessel",
                    "template": "personal",
                    "context_window": DEFAULT_VESSEL_CONTEXT_WINDOW,
                    "warn_tokens": DEFAULT_VESSEL_WARN_TOKENS,
                    "cliff_tokens": DEFAULT_VESSEL_CLIFF_TOKENS,
                    "two_tier_autonomy": True,
                    "gen_number": 1,
                    "handoff_armed": False,
                    "message_count": 0,
                    "db_tokens": 0,
                    "has_conversations_db": False,
                    "wiki_page_count": 0,
                    "default_harness": "opencode",
                    "default_provider": "deepseek",
                },
            }
        return _default_standard_result()

    root = _normalize_main_workspace_root(raw_dir)
    if root is None:
        return _default_standard_result()

    vessel_cfg_path = root / "config" / "vessel.json"
    core_cfg_path = root / "joshua_os" / ".aim_core" / "CONFIG.json"
    vessel_md_path = root / "VESSEL.md"
    profile_md_path = root / "profile.md"
    conv_db_path = root / "conversations.db"
    conv_wal_path = Path(f"{conv_db_path}-wal")
    wiki_pages_dir = root / "memory-wiki" / "pages"
    joshua_os_dir = root / "joshua_os"
    aim_launcher = root / "aim"
    pyproject_path = root / "pyproject.toml"

    mtime_sig = (
        _safe_mtime(vessel_cfg_path),
        _safe_mtime(core_cfg_path),
        _safe_mtime(vessel_md_path),
        _safe_mtime(profile_md_path),
        _safe_mtime(conv_db_path),
        _safe_mtime(conv_wal_path),
        _safe_mtime(wiki_pages_dir),
        1.0 if joshua_os_dir.is_dir() else 0.0,
        _safe_mtime(aim_launcher),
        _safe_mtime(pyproject_path),
    )
    cache_key = (str(root), clean_tmux_mode)
    with _CACHE_LOCK:
        cached = _WORKSPACE_MODE_CACHE.get(cache_key)
        if cached is not None and cached[0] == mtime_sig:
            _WORKSPACE_MODE_CACHE.move_to_end(cache_key)
            saved = dict(cached[1])
            if isinstance(saved.get("vessel_meta"), dict):
                saved["vessel_meta"] = dict(saved["vessel_meta"])
            return saved

    vcfg = _read_json_regular_file(vessel_cfg_path)
    core_cfg = _read_json_regular_file(core_cfg_path)
    core_mode = ""
    if core_cfg is not None:
        core_mode = str(
            core_cfg.get("mode")
            or (core_cfg.get("settings") if isinstance(core_cfg.get("settings"), dict) else {}).get("mode")
            or ""
        ).strip().lower()

    has_vessel_card_pair = _is_regular_non_symlink_file(vessel_md_path) and _is_regular_non_symlink_file(profile_md_path)
    has_cli_runtime = has_joshua_cli_runtime(root)
    upstream_kernel = is_upstream_aim_joshua_repo(root)

    is_vessel = (
        not upstream_kernel
        and (
            clean_tmux_mode in VESSEL_MODE_ALIASES
            or (vcfg is not None and clean_tmux_mode not in JOSHUA_MODE_ALIASES)
            or (core_mode == "vessel" and clean_tmux_mode not in JOSHUA_MODE_ALIASES)
            or (has_vessel_card_pair and clean_tmux_mode not in JOSHUA_MODE_ALIASES)
        )
    )

    if is_vessel:
        cfg_obj = vcfg or {}
        raw_template = str(cfg_obj.get("template") or "personal").strip().lower()
        template = raw_template if raw_template in VALID_VESSEL_TEMPLATES else "personal"
        vessel_name = str(cfg_obj.get("vessel_name") or root.name or "J.O.S.H.U.A. Vessel").strip()
        try:
            ctx_window = max(32_000, int(cfg_obj.get("model_context_window") or DEFAULT_VESSEL_CONTEXT_WINDOW))
        except (TypeError, ValueError):
            ctx_window = DEFAULT_VESSEL_CONTEXT_WINDOW
        try:
            warn_tokens = max(1_000, int(cfg_obj.get("handoff_warn_tokens") or DEFAULT_VESSEL_WARN_TOKENS))
        except (TypeError, ValueError):
            warn_tokens = DEFAULT_VESSEL_WARN_TOKENS
        try:
            cliff_tokens = max(warn_tokens + 1, int(cfg_obj.get("handoff_cliff_tokens") or DEFAULT_VESSEL_CLIFF_TOKENS))
        except (TypeError, ValueError):
            cliff_tokens = max(warn_tokens + 1, DEFAULT_VESSEL_CLIFF_TOKENS)
        two_tier = bool(cfg_obj.get("two_tier_autonomy", True))

        db_info = _probe_conversations_db(conv_db_path)
        wiki_pages = _count_wiki_pages(root)

        result: dict[str, Any] = {
            "os_mode": "joshua-vessel",
            "controlled_memory": True,
            "is_joshua_enabled": True,
            "is_upstream_kernel": False,
            "requires_manual_handoff": False,
            "requires_manual_wiki": False,
            "default_harness": "opencode",
            "vessel_meta": {
                "vessel_name": vessel_name,
                "template": template,
                "context_window": ctx_window,
                "warn_tokens": warn_tokens,
                "cliff_tokens": cliff_tokens,
                "two_tier_autonomy": two_tier,
                "gen_number": db_info["gen_number"],
                "handoff_armed": db_info["handoff_armed"],
                "message_count": db_info["message_count"],
                "db_tokens": db_info["db_tokens"],
                "has_conversations_db": db_info["has_conversations_db"],
                "wiki_page_count": wiki_pages,
                "default_harness": "opencode",
                "default_provider": "deepseek",
            },
        }
    else:
        has_joshua = (
            upstream_kernel
            or has_cli_runtime
            or clean_tmux_mode in JOSHUA_MODE_ALIASES
            or joshua_os_dir.is_dir()
            or (
                _is_regular_non_symlink_file(aim_launcher)
                and (
                    _is_regular_non_symlink_file(root / "AGENTS.md")
                    or _is_regular_non_symlink_file(root / "HANDOFF.md")
                    or (root / "memory-wiki").is_dir()
                )
            )
        )
        os_mode = "joshua" if has_joshua else "standard"
        result = {
            "os_mode": os_mode,
            "controlled_memory": False,
            "is_joshua_enabled": bool(has_cli_runtime or has_joshua),
            "is_upstream_kernel": bool(upstream_kernel),
            "requires_manual_handoff": os_mode == "joshua",
            "requires_manual_wiki": os_mode == "joshua",
            "default_harness": "",
            "vessel_meta": None,
        }

    with _CACHE_LOCK:
        _WORKSPACE_MODE_CACHE[cache_key] = (mtime_sig, dict(result))
        while len(_WORKSPACE_MODE_CACHE) > _MAX_CACHE_ENTRIES:
            _WORKSPACE_MODE_CACHE.popitem(last=False)

    out = dict(result)
    if isinstance(out.get("vessel_meta"), dict):
        out["vessel_meta"] = dict(out["vessel_meta"])
    return out


def _resolve_aim_mode_argv(root: Path, action: str, template: str | None = None) -> list[str]:
    """Build safe argv to invoke `<workspace>/aim mode <action> --json` without shell=True (#441)."""
    tail = ["mode", action, "--json"]
    if template and action in AUTO_MODE_CLI_ACTIONS:
        tail.extend(["--template", template])

    if os.name == "nt":
        cmd_launcher = root / "aim.cmd"
        if _is_regular_non_symlink_file(cmd_launcher):
            return [str(cmd_launcher), *tail]
    else:
        posix_launcher = root / "aim"
        if _is_regular_non_symlink_file(posix_launcher) and os.access(posix_launcher, os.X_OK):
            return [str(posix_launcher), *tail]

    cli_script = root / "joshua_os" / ".aim_core" / "aim_cli.py"
    if _is_regular_non_symlink_file(cli_script):
        venv_py = (
            root / "joshua_os" / "venv" / "Scripts" / "python.exe"
            if os.name == "nt"
            else root / "joshua_os" / "venv" / "bin" / "python3"
        )
        py_bin = str(venv_py) if _is_regular_non_symlink_file(venv_py) else sys.executable
        if _is_regular_non_symlink_file(root / "aim") and os.name != "nt":
            return ["bash", str(root / "aim"), *tail]
        return [py_bin, str(cli_script), *tail]

    if os.name != "nt" and _is_regular_non_symlink_file(root / "aim"):
        return ["bash", str(root / "aim"), *tail]

    raise WorkspaceModeError(
        404,
        f"Workspace '{root.name}' does not have an installed J.O.S.H.U.A. './aim' CLI runtime.",
    )


def _extract_json_object(raw_text: str) -> dict[str, Any] | None:
    text = (raw_text or "").strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass
    for line in reversed(text.splitlines()):
        cand = line.strip()
        if cand.startswith("{") and cand.endswith("}"):
            try:
                parsed = json.loads(cand)
                if isinstance(parsed, dict):
                    return parsed
            except Exception:
                continue
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(text[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
    return None


def execute_workspace_mode_cli(
    workspace_dir: str | Path | None,
    *,
    action: str = "toggle",
    template: str | None = None,
    timeout: float = 15.0,
) -> dict[str, Any]:
    """Run `./aim mode <action> --json` inside `workspace_dir` per `aim-joshua#215` contract (#441)."""
    clean_action = (action or "toggle").strip().lower()
    if clean_action not in VALID_MODE_CLI_ACTIONS:
        raise WorkspaceModeError(
            400,
            f"Invalid mode action '{action}'. Expected one of: status, toggle, auto, vessel, developer.",
        )

    clean_template: str | None = None
    if template is not None and str(template).strip():
        cand_tpl = str(template).strip().lower()
        if cand_tpl not in VALID_VESSEL_TEMPLATES:
            raise WorkspaceModeError(
                400,
                f"Invalid template '{template}'. Choose from: personal, concierge, analyst.",
            )
        clean_template = cand_tpl

    if not workspace_dir:
        raise WorkspaceModeError(404, "Could not resolve workspace directory for session.")

    root = _normalize_main_workspace_root(workspace_dir)
    if root is None:
        raise WorkspaceModeError(404, f"Workspace directory does not exist: {workspace_dir}")

    upstream_kernel = is_upstream_aim_joshua_repo(root)
    if upstream_kernel and clean_action != "status":
        raise WorkspaceModeError(
            409,
            "Upstream 'aim-joshua' kernel repository must remain in Developer GitOps Mode.",
            payload={
                "ok": False,
                "is_upstream_kernel": True,
                "workspace_dir": str(root),
                "error": "Upstream 'aim-joshua' kernel repository must remain in Developer GitOps Mode.",
            },
        )

    try:
        argv = _resolve_aim_mode_argv(root, clean_action, template=clean_template)
    except WorkspaceModeError:
        if clean_action == "status":
            detected = detect_workspace_os_mode(root)
            is_v = detected["os_mode"] == "joshua-vessel"
            v_meta = detected.get("vessel_meta") or {}
            return {
                "ok": True,
                "changed": False,
                "previous_mode": "vessel" if is_v else "developer",
                "mode": "vessel" if is_v else "developer",
                "auto_memory": is_v,
                "mode_label": "Auto Memory Mode" if is_v else "Developer GitOps Mode",
                "template": v_meta.get("template") if is_v else None,
                "vessel_name": v_meta.get("vessel_name") if is_v else None,
                "workspace_dir": str(root),
                "is_upstream_kernel": upstream_kernel,
                "has_conversations_db": (root / "conversations.db").is_file(),
                "has_memory_wiki": (root / "memory-wiki").is_dir(),
                "cli_mode_supported": False,
                "os_mode": detected["os_mode"],
                "controlled_memory": detected["controlled_memory"],
                "vessel_meta": detected["vessel_meta"],
            }
        raise

    try:
        proc = subprocess.run(
            argv,
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise WorkspaceModeError(504, f"'./aim mode {clean_action}' timed out after {timeout:.0f}s.") from exc
    except OSError as exc:
        raise WorkspaceModeError(500, f"Failed to execute './aim mode {clean_action}': {exc}") from exc

    combined_err = f"{proc.stderr or ''}\n{proc.stdout or ''}".strip()
    unsupported_subcmd = "invalid choice: 'mode'" in combined_err or 'invalid choice: "mode"' in combined_err
    payload = _extract_json_object(proc.stdout or "") or _extract_json_object(proc.stderr or "")

    if unsupported_subcmd:
        if clean_action == "status":
            detected = detect_workspace_os_mode(root)
            is_v = detected["os_mode"] == "joshua-vessel"
            v_meta = detected.get("vessel_meta") or {}
            return {
                "ok": True,
                "changed": False,
                "previous_mode": "vessel" if is_v else "developer",
                "mode": "vessel" if is_v else "developer",
                "auto_memory": is_v,
                "mode_label": "Auto Memory Mode" if is_v else "Developer GitOps Mode",
                "template": v_meta.get("template") if is_v else None,
                "vessel_name": v_meta.get("vessel_name") if is_v else None,
                "workspace_dir": str(root),
                "is_upstream_kernel": upstream_kernel,
                "has_conversations_db": (root / "conversations.db").is_file(),
                "has_memory_wiki": (root / "memory-wiki").is_dir(),
                "cli_mode_supported": False,
                "os_mode": detected["os_mode"],
                "controlled_memory": detected["controlled_memory"],
                "vessel_meta": detected["vessel_meta"],
            }
        raise WorkspaceModeError(
            409,
            f"Workspace '{root.name}' runs an older J.O.S.H.U.A. CLI without './aim mode'. Run './aim update' in {root.name} first.",
        )

    if proc.returncode != 0 or (isinstance(payload, dict) and payload.get("ok") is False):
        err_detail = (
            (payload or {}).get("error")
            or (payload or {}).get("guard_error")
            or (proc.stderr or "").strip()
            or (proc.stdout or "").strip()
            or f"'./aim mode {clean_action}' exited with status {proc.returncode}."
        )
        raise WorkspaceModeError(409, str(err_detail), payload=payload)

    if clean_action != "status":
        clear_workspace_mode_cache()

    detected = detect_workspace_os_mode(root)
    cli_data = dict(payload) if isinstance(payload, dict) else {}
    auto_mem = bool(
        cli_data.get("auto_memory")
        if "auto_memory" in cli_data
        else (cli_data.get("mode") == "vessel" or detected["os_mode"] == "joshua-vessel")
    )
    resolved_os_mode = "joshua-vessel" if auto_mem else detected["os_mode"]
    if not auto_mem and resolved_os_mode == "joshua-vessel":
        resolved_os_mode = "joshua"

    return {
        "ok": True,
        "changed": bool(cli_data.get("changed", clean_action != "status")),
        "previous_mode": cli_data.get("previous_mode"),
        "mode": cli_data.get("mode") or ("vessel" if auto_mem else "developer"),
        "auto_memory": auto_mem,
        "mode_label": cli_data.get("mode_label")
        or ("Auto Memory Mode" if auto_mem else "Developer GitOps Mode"),
        "template": cli_data.get("template")
        if "template" in cli_data
        else ((detected.get("vessel_meta") or {}).get("template") if auto_mem else None),
        "vessel_name": cli_data.get("vessel_name")
        if "vessel_name" in cli_data
        else ((detected.get("vessel_meta") or {}).get("vessel_name") if auto_mem else None),
        "workspace_dir": cli_data.get("workspace_dir") or str(root),
        "is_upstream_kernel": bool(cli_data.get("is_upstream_kernel", upstream_kernel)),
        "has_developer_snapshot": bool(cli_data.get("has_developer_snapshot", False)),
        "has_conversations_db": bool(
            cli_data.get("has_conversations_db", (root / "conversations.db").is_file())
        ),
        "has_memory_wiki": bool(cli_data.get("has_memory_wiki", (root / "memory-wiki").is_dir())),
        "cli_mode_supported": True,
        "os_mode": resolved_os_mode,
        "controlled_memory": auto_mem,
        "vessel_meta": detected["vessel_meta"] if auto_mem else None,
    }
