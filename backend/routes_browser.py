import asyncio
import base64
import contextlib
import errno
import hashlib
import json
import logging
import os
import re
import shutil
import signal
import struct
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

import websockets
from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import BaseModel

from main import (
    HOME_DIR,
    _get_user_from_token,
    is_token_valid,
    require_admin,
    touch_api_token,
    verify_token,
)

router = APIRouter()
logger = logging.getLogger("aim-connect")

CDP_LOOPBACK_HOST = "127.0.0.1"
TARGET_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
LEASE_NAME_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
FAVORITE_ID_RE = re.compile(r"^[a-f0-9]{12}$")
MAX_FAVORITES = 200
CLOSED_TARGET_TOMBSTONE_TTL_S = 4.0
HUD_STALE_TTL_S = 6.0

# Track live screencast bridges so DELETE /api/browser/tabs/{id} can detach DevTools
# before calling /json/close/{id}, and tombstone closed IDs against /json/list races (#249).
_ACTIVE_BROWSER_BRIDGES: set["_CdpPageBridge"] = set()
_RECENTLY_CLOSED_TARGETS: dict[str, float] = {}
_KNOWN_TAB_ORDER: list[str] = []


def _clamp_viewport_dim(val: Any, default: int, low: int = 320, high: int = 2560) -> int:
    try:
        parsed = int(float(val))
    except (TypeError, ValueError):
        return default
    return max(low, min(high, parsed))


def _prune_closed_tombstones() -> set[str]:
    now = time.monotonic()
    expired = [tid for tid, ts in _RECENTLY_CLOSED_TARGETS.items() if now - ts > CLOSED_TARGET_TOMBSTONE_TTL_S]
    for tid in expired:
        _RECENTLY_CLOSED_TARGETS.pop(tid, None)
    return set(_RECENTLY_CLOSED_TARGETS.keys())


def _get_cdp_port() -> int:
    raw = os.environ.get("AIM_BROWSER_CDP_PORT") or os.environ.get("CDP_PORT") or "9222"
    try:
        port = int(str(raw).strip())
    except ValueError:
        port = 9222
    return max(1024, min(65535, port))


def _get_state_dir() -> str:
    custom = (os.environ.get("AIM_BROWSER_STATE_DIR") or "").strip()
    path = os.path.abspath(custom) if custom else os.path.join(HOME_DIR, ".cache", "aim-browser")
    os.makedirs(path, exist_ok=True)
    return path


def _get_profile_dir() -> str:
    custom = (os.environ.get("CDP_PROFILE_DIR") or "").strip()
    path = os.path.abspath(custom) if custom else os.path.join(HOME_DIR, ".cache", "aim-browser-profile")
    os.makedirs(path, exist_ok=True)
    return path


def _get_shots_dir() -> str:
    custom = (os.environ.get("AIM_SHOTS_DIR") or "").strip()
    path = os.path.abspath(custom) if custom else os.path.join(HOME_DIR, ".cache", "aim-connect", "shots")
    os.makedirs(path, exist_ok=True)
    return path


def _is_writable_directory(path: str) -> bool:
    try:
        os.makedirs(path, exist_ok=True)
        resolved = os.path.realpath(path)
        return os.path.isdir(resolved) and os.access(resolved, os.W_OK | os.X_OK)
    except OSError:
        return False


def _browser_settings_path() -> str:
    return os.path.join(_get_state_dir(), "browser_settings.json")


def _read_browser_settings() -> dict:
    raw = _read_json_file(_browser_settings_path(), {})
    return raw if isinstance(raw, dict) else {}


def _write_browser_settings(settings: dict) -> None:
    _write_json_atomic(_browser_settings_path(), settings)


_DISALLOWED_DOWNLOAD_PREFIXES = (
    "/etc",
    "/proc",
    "/sys",
    "/dev",
    "/bin",
    "/sbin",
    "/usr",
    "/lib",
    "/lib64",
    "/boot",
    "/root",
    "/var",
    "/run",
)


def _expand_home_path(raw_path: str) -> str:
    p = (raw_path or "").strip()
    if p == "~":
        return HOME_DIR
    if p.startswith("~/"):
        return os.path.join(HOME_DIR, p[2:])
    return p


def _validate_download_dir_candidate(raw_path: str) -> str:
    """Validate a custom browser download folder path (#399)."""
    expanded = _expand_home_path(raw_path)
    if not expanded:
        return ""
    if not os.path.isabs(expanded):
        raise ValueError("Download folder must be an absolute path or start with ~/")
    if ".." in expanded.replace("\\", "/").split("/"):
        raise ValueError("Path traversal ('..') is not allowed in download folder")
    candidate = os.path.abspath(expanded)
    resolved = os.path.realpath(candidate)

    for target_check in (candidate, resolved):
        for prefix in _DISALLOWED_DOWNLOAD_PREFIXES:
            if target_check == prefix or target_check.startswith(prefix + os.sep):
                raise ValueError(f"Download folder cannot point to protected system directory ({prefix})")

    protected_home_dirs = (
        os.path.join(HOME_DIR, ".ssh"),
        os.path.join(HOME_DIR, ".gnupg"),
        os.path.join(HOME_DIR, ".aim"),
    )
    for pdir in protected_home_dirs:
        p_abs = os.path.abspath(pdir)
        p_real = os.path.realpath(pdir)
        if candidate == p_abs or candidate.startswith(p_abs + os.sep) or resolved == p_real or resolved.startswith(p_real + os.sep):
            raise ValueError("Download folder cannot point inside protected credential/state directories")

    allowed_roots = [
        os.path.abspath(HOME_DIR),
        os.path.realpath(HOME_DIR),
        "/mnt",
        os.path.abspath(tempfile.gettempdir()),
        os.path.realpath(tempfile.gettempdir()),
    ]
    extra_root = (os.environ.get("AIM_EXTRA_ALLOWED_ROOT") or "").strip()
    if extra_root:
        allowed_roots.extend([os.path.abspath(extra_root), os.path.realpath(extra_root)])

    def _is_within_allowed_roots(path_val: str) -> bool:
        return any(
            path_val == r or path_val.startswith(r + os.sep)
            for r in allowed_roots
            if r
        )

    if not (_is_within_allowed_roots(candidate) and _is_within_allowed_roots(resolved)):
        raise ValueError("Download folder must reside within your home directory, /mnt, or allowed root")

    if os.path.exists(candidate) and not os.path.isdir(candidate):
        raise ValueError("Download target exists and is not a directory")
    if not _is_writable_directory(candidate):
        raise ValueError(f"Download folder is not writable or has a broken symlink: {candidate}")
    return candidate


def _resolve_downloads_dir_with_status() -> tuple[str, str | None]:
    """Resolve browser download directory, falling back safely if primary hits ELOOP or read-only (#398, #399)."""
    custom = (os.environ.get("AIM_BROWSER_DOWNLOAD_DIR") or "").strip()
    default_dir = os.path.join(HOME_DIR, "Downloads", "aim-browser")
    saved_dir = str(_read_browser_settings().get("download_dir") or "").strip() if not custom else ""
    primary = os.path.abspath(custom) if custom else (os.path.abspath(saved_dir) if saved_dir else default_dir)
    if _is_writable_directory(primary):
        return primary, None
    fallback = os.path.join(HOME_DIR, ".cache", "aim-connect", "browser-downloads")
    os.makedirs(fallback, mode=0o700, exist_ok=True)
    warn = f"Primary download dir unavailable ({primary}); using writable fallback {fallback}."
    logger.warning(warn)
    return fallback, warn


def _get_downloads_dir() -> str:
    path, _ = _resolve_downloads_dir_with_status()
    return path


def _get_uploads_dir() -> str:
    custom = (os.environ.get("AIM_BROWSER_UPLOAD_DIR") or "").strip()
    path = os.path.abspath(custom) if custom else os.path.join(HOME_DIR, ".cache", "aim-connect", "browser-uploads")
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


def _validate_allowed_chooser_file(raw_path: str) -> str:
    """Ensure DOM.setFileInputFiles can only attach staged uploads, browser downloads, or saved shots (#330)."""
    candidate = os.path.realpath((raw_path or "").strip())
    if not candidate or not os.path.isfile(candidate):
        raise ValueError("Selected upload file does not exist")
    allowed_roots = [
        os.path.realpath(_get_uploads_dir()),
        os.path.realpath(_get_downloads_dir()),
        os.path.realpath(_get_shots_dir()),
    ]
    if not any(candidate == root or candidate.startswith(root + os.sep) for root in allowed_roots):
        raise ValueError("Selected path is outside sanctioned browser upload/download directories")
    return candidate


def _extract_png_dims(png_bytes: bytes) -> tuple[int, int]:
    if len(png_bytes) >= 24 and png_bytes[:8] == b"\x89PNG\r\n\x1a\n":
        try:
            w, h = struct.unpack(">II", png_bytes[16:24])
            if w > 0 and h > 0:
                return int(w), int(h)
        except struct.error:
            pass
    return 1280, 800


def _format_file_size(num_bytes: int) -> str:
    if num_bytes >= 1024 * 1024:
        return f"{num_bytes / (1024 * 1024):.1f} MB"
    if num_bytes >= 1024:
        return f"{round(num_bytes / 1024)} KB"
    return f"{num_bytes} B"


def _read_json_file(path: str, default: Any) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _write_json_atomic(path: str, payload: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp_path = f"{path}.{os.getpid()}.{int(time.time() * 1000)}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    try:
        os.chmod(tmp_path, 0o600)
    except OSError:
        pass
    os.replace(tmp_path, path)


LEASES_LOCK_TIMEOUT_S = 2.0
LEASES_LOCK_STALE_TTL_S = 10.0
_LEASES_LOCK_LOCAL = threading.local()


def _is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError as exc:
        if exc.errno == errno.ESRCH:
            return False
        return True


def _is_stale_leases_lock(lock_path: str, stale_ttl_s: float = LEASES_LOCK_STALE_TTL_S) -> bool:
    now_s = time.time()
    try:
        st = os.stat(lock_path)
    except FileNotFoundError:
        return False
    except OSError:
        return False

    raw = ""
    try:
        with open(lock_path, "r", encoding="utf-8", errors="ignore") as fh:
            raw = fh.read().strip()
    except OSError:
        pass

    pid = 0
    lock_ts_s = st.st_mtime
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                pid = int(parsed.get("pid") or 0)
                if parsed.get("ts"):
                    lock_ts_s = float(parsed["ts"]) / 1000.0
            elif isinstance(parsed, int):
                pid = parsed
        except Exception:
            token = raw.split()[0]
            if token.isdigit():
                pid = int(token)

    if pid > 0 and not _is_pid_alive(pid):
        return True
    if (now_s - lock_ts_s) > stale_ttl_s:
        return True
    return False


@contextlib.contextmanager
def _leases_file_lock(
    timeout_s: float = LEASES_LOCK_TIMEOUT_S,
    stale_ttl_s: float = LEASES_LOCK_STALE_TTL_S,
):
    """Acquire stale-PID-safe .leases.lock around leases.json mutations (#274, aim-browser#14)."""
    depth = getattr(_LEASES_LOCK_LOCAL, "depth", 0)
    if depth > 0:
        _LEASES_LOCK_LOCAL.depth = depth + 1
        try:
            yield
        finally:
            _LEASES_LOCK_LOCAL.depth = depth
        return

    lock_path = os.path.join(_get_state_dir(), ".leases.lock")
    deadline = time.monotonic() + max(0.05, timeout_s)
    acquired = False
    my_token = f"{os.getpid()}:{time.time_ns()}"

    while True:
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            try:
                payload = json.dumps(
                    {"pid": os.getpid(), "ts": int(time.time() * 1000), "token": my_token}
                ).encode("utf-8")
                os.write(fd, payload)
            finally:
                os.close(fd)
            acquired = True
            break
        except FileExistsError:
            if _is_stale_leases_lock(lock_path, stale_ttl_s=stale_ttl_s):
                try:
                    os.unlink(lock_path)
                    continue
                except OSError:
                    pass
            if time.monotonic() >= deadline:
                logger.warning("Timed out waiting for .leases.lock; proceeding with atomic replace")
                break
            time.sleep(0.015)

    _LEASES_LOCK_LOCAL.depth = 1
    try:
        yield
    finally:
        _LEASES_LOCK_LOCAL.depth = 0
        if acquired:
            try:
                with open(lock_path, "r", encoding="utf-8", errors="ignore") as fh:
                    cur = json.loads(fh.read() or "{}")
                if isinstance(cur, dict) and cur.get("token") == my_token:
                    os.unlink(lock_path)
            except Exception:
                try:
                    os.unlink(lock_path)
                except OSError:
                    pass


def _normalize_waiting_for_human(raw_val: Any, fallback_ts: int = 0) -> dict | None:
    if isinstance(raw_val, dict):
        reason = str(raw_val.get("reason") or "Human login / 2FA requested").strip()[:240]
        req_at = int(raw_val.get("requestedAt") or fallback_ts or 0)
        return {"reason": reason, "requestedAt": req_at}
    if isinstance(raw_val, str) and raw_val.strip():
        return {"reason": raw_val.strip()[:240], "requestedAt": int(fallback_ts or 0)}
    if raw_val is True:
        return {"reason": "Human login / 2FA requested", "requestedAt": int(fallback_ts or 0)}
    return None


def _extract_waiting_leases_summary(leases: dict[str, dict]) -> list[dict]:
    items = []
    for lease_name, meta in (leases or {}).items():
        if not isinstance(meta, dict):
            continue
        wh = _normalize_waiting_for_human(meta.get("waitingForHuman"), int(meta.get("updatedAt") or 0))
        if wh:
            items.append(
                {
                    "lease": str(lease_name),
                    "targetId": str(meta.get("targetId") or ""),
                    "actor": str(meta.get("actor") or lease_name),
                    "session": str(meta.get("session") or ""),
                    **wh,
                }
            )
    return items


def _read_leases() -> dict[str, dict]:
    raw = _read_json_file(os.path.join(_get_state_dir(), "leases.json"), {})
    return raw if isinstance(raw, dict) else {}


def _write_leases(leases: dict[str, dict]) -> None:
    with _leases_file_lock():
        _write_json_atomic(os.path.join(_get_state_dir(), "leases.json"), leases)


def _mutate_leases(
    mutator: Callable[[dict[str, dict]], tuple[dict[str, dict], bool]],
) -> dict[str, dict]:
    """Perform a lock-serialized read-modify-write cycle on leases.json (#274)."""
    with _leases_file_lock():
        current = _read_leases()
        updated, changed = mutator(dict(current))
        if changed:
            _write_json_atomic(os.path.join(_get_state_dir(), "leases.json"), updated)
        return updated


def _is_fresh_hud_entry(entry: Any, now_s: float, fallback_mtime_s: float, max_age_s: float) -> bool:
    if not isinstance(entry, dict):
        return False
    ts_val = entry.get("ts")
    if isinstance(ts_val, (int, float)) and ts_val > 0:
        return (now_s * 1000.0 - float(ts_val)) <= max_age_s * 1000.0
    return (now_s - fallback_mtime_s) <= max_age_s


def _resolve_hud_for_target(hud: dict | None, target_id: str = "") -> dict | None:
    """Resolve hud.byTarget[target_id] with clean fallback to top-level HUD (#274)."""
    if not isinstance(hud, dict):
        return None
    by_target = hud.get("byTarget") if isinstance(hud.get("byTarget"), dict) else {}
    tid = (target_id or "").strip()
    if tid and isinstance(by_target.get(tid), dict):
        chosen = dict(by_target[tid])
        chosen["byTarget"] = by_target
        return chosen
    top_tid = str(hud.get("targetId") or "").strip()
    if not tid or not top_tid or top_tid == tid:
        return hud
    # Different active target with no matching top-level entry: preserve byTarget envelope without wrong cursor coords
    if by_target:
        return {"seq": hud.get("seq", 0), "ts": hud.get("ts", 0), "targetId": "", "byTarget": by_target}
    return None


def _read_hud(max_age_s: float = HUD_STALE_TTL_S, target_id: str = "") -> dict | None:
    hud_path = os.path.join(_get_state_dir(), "hud.json")
    raw = _read_json_file(hud_path, None)
    if not isinstance(raw, dict):
        return None
    now_s = time.time()
    try:
        mtime_s = os.stat(hud_path).st_mtime
    except OSError:
        mtime_s = 0.0

    raw_by_target = raw.get("byTarget")
    clean_by_target: dict[str, dict] = {}
    if isinstance(raw_by_target, dict):
        for k, entry in raw_by_target.items():
            if k and _is_fresh_hud_entry(entry, now_s, mtime_s, max_age_s):
                clean_by_target[str(k)] = dict(entry)

    top_fresh = _is_fresh_hud_entry(raw, now_s, mtime_s, max_age_s)
    if not top_fresh and not clean_by_target:
        return None

    if top_fresh:
        base = dict(raw)
        top_tid = str(raw.get("targetId") or "").strip()
        if top_tid and top_tid not in clean_by_target:
            top_copy = {k: v for k, v in raw.items() if k != "byTarget"}
            clean_by_target[top_tid] = top_copy
    else:
        newest = max(
            clean_by_target.values(),
            key=lambda item: float(item.get("seq") or item.get("ts") or 0),
        )
        base = dict(newest)

    base["byTarget"] = clean_by_target
    return _resolve_hud_for_target(base, target_id) if target_id else base


def _favorite_id_for_url(url: str) -> str:
    return hashlib.sha1(url.strip().encode("utf-8")).hexdigest()[:12]


def _default_favorite_title(url: str, raw_title: str = "") -> str:
    cleaned = (raw_title or "").strip()
    if cleaned and cleaned.lower() not in ("(untitled)", "about:blank", "new tab"):
        return cleaned[:80]
    parsed = urllib.parse.urlparse(url)
    host = (parsed.netloc or url).replace("www.", "")
    path = parsed.path.rstrip("/")
    label = f"{host}{path}" if path else host
    return (label or url)[:80]


def _folder_id_seed(title: str) -> str:
    return hashlib.sha1(f"folder:{title.strip()}:{time.time_ns()}".encode("utf-8")).hexdigest()[:12]


def _read_favorites() -> list[dict]:
    raw = _read_json_file(os.path.join(_get_state_dir(), "favorites.json"), [])
    if not isinstance(raw, list):
        return []
    valid_folder_ids = {
        str(f.get("id"))
        for f in raw
        if isinstance(f, dict) and f.get("type") == "folder" and FAVORITE_ID_RE.match(str(f.get("id") or ""))
    }
    normalized: list[dict] = []
    for f in raw:
        if not isinstance(f, dict):
            continue
        fid = str(f.get("id") or "").strip()
        if not FAVORITE_ID_RE.match(fid):
            continue
        ftype = "folder" if f.get("type") == "folder" else "link"
        if ftype == "folder":
            title = str(f.get("title") or "").strip()[:60]
            if not title:
                continue
            normalized.append(
                {
                    "id": fid,
                    "type": "folder",
                    "title": title,
                    "url": "",
                    "folderId": "",
                    "createdAt": int(f.get("createdAt") or 0),
                }
            )
        else:
            url = str(f.get("url") or "").strip()
            if not url:
                continue
            parent = str(f.get("folderId") or "").strip()
            normalized.append(
                {
                    "id": fid,
                    "type": "link",
                    "title": _default_favorite_title(url, str(f.get("title") or "")),
                    "url": url,
                    "folderId": parent if parent in valid_folder_ids else "",
                    "createdAt": int(f.get("createdAt") or 0),
                }
            )
    return normalized


def _write_favorites(favorites: list[dict]) -> None:
    _write_json_atomic(os.path.join(_get_state_dir(), "favorites.json"), favorites[:MAX_FAVORITES])


def _normalize_nav_url(raw_url: str) -> str:
    u = (raw_url or "").strip()
    if not u:
        return "about:blank"
    bad_scheme = re.match(r"^(javascript|vbscript|data):", u, re.IGNORECASE)
    if bad_scheme:
        raise ValueError(f"Disallowed URL scheme: {bad_scheme.group(1)}")
    if u.lower().startswith("file:"):
        from feature_flags import is_hosted_modules_enabled
        from routes_files import secure_path

        if is_hosted_modules_enabled():
            raise ValueError("Disallowed URL scheme: file")
        parsed_file = urllib.parse.urlparse(u)
        if parsed_file.netloc not in ("", "localhost"):
            raise ValueError("Remote file:// hosts are not permitted")
        local_path = urllib.parse.unquote(parsed_file.path or "")
        safe_path = secure_path(local_path, allow_home=True)
        return f"file://{urllib.parse.quote(safe_path, safe='/')}"
    if u in ("about:blank", "chrome://version") or "://" in u:
        parsed = urllib.parse.urlparse(u)
        if parsed.scheme.lower() not in ("http", "https", "about", "chrome"):
            raise ValueError(f"Disallowed URL scheme: {parsed.scheme}")
        return u
    if u.startswith(("localhost", "127.0.0.1", "[::1]")):
        return f"http://{u}"
    return f"https://{u}"


def _validate_cdp_ws_url(ws_url: str, expected_port: int) -> str:
    """Enforce strict loopback anti-SSRF invariant on upstream CDP debugger URLs."""
    parsed = urllib.parse.urlparse(ws_url or "")
    if parsed.scheme != "ws":
        raise ValueError("CDP WebSocket URL must use ws:// scheme")
    if parsed.hostname not in ("127.0.0.1", "localhost"):
        raise ValueError("CDP WebSocket host must be loopback")
    if parsed.port != expected_port:
        raise ValueError(f"CDP WebSocket port mismatch ({parsed.port} != {expected_port})")
    if not parsed.path.startswith("/devtools/page/"):
        raise ValueError("CDP WebSocket path must start with /devtools/page/")
    return f"ws://{CDP_LOOPBACK_HOST}:{expected_port}{parsed.path}"


def _validate_cdp_browser_ws_url(ws_url: str, expected_port: int) -> str:
    """Enforce strict loopback anti-SSRF invariant on browser-level CDP debugger URLs (#326)."""
    parsed = urllib.parse.urlparse(ws_url or "")
    if parsed.scheme != "ws":
        raise ValueError("CDP WebSocket URL must use ws:// scheme")
    if parsed.hostname not in ("127.0.0.1", "localhost"):
        raise ValueError("CDP WebSocket host must be loopback")
    if parsed.port != expected_port:
        raise ValueError(f"CDP WebSocket port mismatch ({parsed.port} != {expected_port})")
    if not parsed.path.startswith("/devtools/browser/"):
        raise ValueError("CDP WebSocket path must start with /devtools/browser/")
    return f"ws://{CDP_LOOPBACK_HOST}:{expected_port}{parsed.path}"


def _cdp_http_text_sync(path: str, method: str = "GET", timeout: float = 2.0) -> str:
    port = _get_cdp_port()
    url = f"http://{CDP_LOOPBACK_HOST}:{port}{path}"
    req = urllib.request.Request(url, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _cdp_http_json_sync(path: str, method: str = "GET", timeout: float = 2.0) -> Any:
    raw = _cdp_http_text_sync(path, method=method, timeout=timeout)
    return json.loads(raw) if raw.strip() else {}


async def _cdp_http_text(path: str, method: str = "GET", timeout: float = 2.0) -> str:
    return await asyncio.to_thread(_cdp_http_text_sync, path, method, timeout)


async def _cdp_http_json(path: str, method: str = "GET", timeout: float = 2.0) -> Any:
    return await asyncio.to_thread(_cdp_http_json_sync, path, method, timeout)


def _merge_tabs_with_leases(raw_targets: list[dict]) -> list[dict]:
    closed_ids = _prune_closed_tombstones()
    pages = [
        t
        for t in (raw_targets or [])
        if isinstance(t, dict) and t.get("type") == "page" and t.get("id") not in closed_ids
    ]
    live_by_id = {p.get("id"): p for p in pages if p.get("id")}
    live_ids = set(live_by_id.keys())

    # Preserve stable creation order across Page.bringToFront MRU shuffles (#251)
    _KNOWN_TAB_ORDER[:] = [tid for tid in _KNOWN_TAB_ORDER if tid in live_ids]
    for p in pages:
        tid = p.get("id")
        if tid and tid not in _KNOWN_TAB_ORDER:
            _KNOWN_TAB_ORDER.append(tid)
    ordered_pages = [live_by_id[tid] for tid in _KNOWN_TAB_ORDER if tid in live_by_id]
    muted_targets = _read_muted_targets(prune_live_ids=live_ids)
    pinned_targets = _read_pinned_targets(prune_live_ids=live_ids)

    now_ms = int(time.time() * 1000)
    initial_leases = _read_leases()
    needs_prune = any(
        not isinstance(v, dict)
        or (
            v.get("targetId") not in live_ids
            and (
                v.get("targetId") in closed_ids
                or (now_ms - int(v.get("updatedAt") or 0)) > 2500
            )
        )
        for v in initial_leases.values()
    )
    if needs_prune:
        def _prune_stale(curr: dict[str, dict]) -> tuple[dict[str, dict], bool]:
            pruned_map = {
                k: v
                for k, v in curr.items()
                if isinstance(v, dict)
                and (
                    v.get("targetId") in live_ids
                    or (
                        v.get("targetId") not in closed_ids
                        and (now_ms - int(v.get("updatedAt") or 0)) <= 2500
                    )
                )
            }
            return pruned_map, len(pruned_map) != len(curr)

        leases = _mutate_leases(_prune_stale)
    else:
        leases = initial_leases

    lease_by_target: dict[str, dict] = {}
    for lease_name, meta in leases.items():
        tid = meta.get("targetId")
        if tid:
            updated_ms = int(meta.get("updatedAt") or 0)
            lease_by_target[tid] = {
                "lease": lease_name,
                "actor": meta.get("actor") or lease_name,
                "session": meta.get("session") or "",
                "updatedAt": updated_ms,
                "waitingForHuman": _normalize_waiting_for_human(meta.get("waitingForHuman"), updated_ms),
            }

    enriched = []
    # Keep pinned tabs locked on the left of the browser tab strip (#424)
    sorted_pages = [p for p in ordered_pages if p.get("id") in pinned_targets] + [
        p for p in ordered_pages if p.get("id") not in pinned_targets
    ]
    for idx, p in enumerate(sorted_pages):
        tid = p.get("id", "")
        lmeta = lease_by_target.get(tid, {})
        enriched.append(
            {
                "index": idx,
                "id": tid,
                "title": p.get("title") or "(untitled)",
                "url": p.get("url") or "about:blank",
                "lease": lmeta.get("lease", ""),
                "actor": lmeta.get("actor", ""),
                "session": lmeta.get("session", ""),
                "updatedAt": lmeta.get("updatedAt", 0),
                "waitingForHuman": lmeta.get("waitingForHuman"),
                "muted": tid in muted_targets,
                "pinned": tid in pinned_targets,
                "webSocketDebuggerUrl": p.get("webSocketDebuggerUrl", ""),
            }
        )
    return enriched


_TAB_MUTE_SCRIPT_IDS: dict[str, str] = {}
_LAST_BROWSER_ACTIVITY_TS: float = time.monotonic()

_SCREENCAST_QUALITY_PRESETS = {
    "saver": {"quality": 45, "everyNthFrame": 2},
    "balanced": {"quality": 70, "everyNthFrame": 1},
    "hd": {"quality": 88, "everyNthFrame": 1},
}


def _touch_browser_activity(now: float | None = None) -> None:
    global _LAST_BROWSER_ACTIVITY_TS
    _LAST_BROWSER_ACTIVITY_TS = time.monotonic() if now is None else float(now)


async def _maybe_reap_idle_browser(tabs: list[dict], now: float | None = None) -> bool:
    """Stop the idle :9222 daemon when idle_shutdown_minutes > 0 with zero active bridges or agent leases (#424)."""
    saved = _read_browser_settings()
    try:
        idle_mins = int(saved.get("idle_shutdown_minutes") or 0)
    except (TypeError, ValueError):
        idle_mins = 0
    if idle_mins <= 0:
        return False
    cur_now = time.monotonic() if now is None else float(now)
    if _ACTIVE_BROWSER_BRIDGES or any(bool(t.get("lease")) for t in (tabs or [])):
        _touch_browser_activity(cur_now)
        return False
    if (cur_now - _LAST_BROWSER_ACTIVITY_TS) < (idle_mins * 60):
        return False
    logger.info("Co-Pilot Browser idle for >= %dm with no active viewer or agent lease; stopping daemon", idle_mins)
    await _stop_cdp_daemon_process()
    _touch_browser_activity(cur_now)
    return True


def _pinned_targets_path() -> str:
    return os.path.join(_get_profile_dir(), "tab_pinned.json")


def _read_pinned_targets(prune_live_ids: set[str] | None = None) -> set[str]:
    raw = _read_json_file(_pinned_targets_path(), [])
    ids = {str(x).strip() for x in raw if isinstance(x, str) and TARGET_ID_RE.match(x.strip())} if isinstance(raw, list) else set()
    if prune_live_ids is not None:
        pruned = ids & prune_live_ids
        if pruned != ids:
            _write_pinned_targets(pruned)
        return pruned
    return ids


def _write_pinned_targets(target_ids: set[str]) -> None:
    try:
        _write_json_atomic(_pinned_targets_path(), sorted(target_ids))
    except Exception:
        pass


def _resolve_screencast_quality_params() -> dict[str, int]:
    saved = _read_browser_settings()
    preset = str(saved.get("screencast_quality") or "balanced").strip().lower()
    return dict(_SCREENCAST_QUALITY_PRESETS.get(preset, _SCREENCAST_QUALITY_PRESETS["balanced"]))


def _muted_targets_path() -> str:
    return os.path.join(_get_profile_dir(), "tab_audio_muted.json")


def _read_muted_targets(prune_live_ids: set[str] | None = None) -> set[str]:
    raw = _read_json_file(_muted_targets_path(), [])
    ids = {str(x).strip() for x in raw if isinstance(x, str) and TARGET_ID_RE.match(x.strip())} if isinstance(raw, list) else set()
    if prune_live_ids is not None:
        pruned = ids & prune_live_ids
        if pruned != ids:
            _write_muted_targets(pruned)
            for stale_tid in ids - pruned:
                _TAB_MUTE_SCRIPT_IDS.pop(stale_tid, None)
        return pruned
    return ids


def _write_muted_targets(target_ids: set[str]) -> None:
    try:
        _write_json_atomic(_muted_targets_path(), sorted(target_ids))
    except Exception:
        pass


def _build_tab_mute_script(muted: bool) -> str:
    """Build idempotent JS injected via CDP to mute/unmute media & WebAudio across Shadow DOM and iframes (#423)."""
    flag = "true" if muted else "false"
    return f"""(() => {{
  const wantMuted = {flag};
  const g = window;
  if (!g.__aimAudioContexts) {{
    g.__aimAudioContexts = new Set();
    const wrapCtx = (CtorName) => {{
      const Orig = g[CtorName];
      if (typeof Orig !== 'function' || Orig.__aimWrapped) return;
      const Wrapped = function(...args) {{
        const ctx = new Orig(...args);
        try {{
          g.__aimAudioContexts.add(ctx);
          if (g.__aimTabMuted && typeof ctx.suspend === 'function') {{
            ctx.suspend().catch(() => {{}});
          }}
        }} catch {{}}
        return ctx;
      }};
      Wrapped.prototype = Orig.prototype;
      Object.setPrototypeOf(Wrapped, Orig);
      Wrapped.__aimWrapped = true;
      g[CtorName] = Wrapped;
    }};
    wrapCtx('AudioContext');
    wrapCtx('webkitAudioContext');
  }}

  const collectMedia = (root, out) => {{
    if (!root || !root.querySelectorAll) return;
    try {{
      const nodes = root.querySelectorAll('audio, video');
      for (const el of nodes) out.push(el);
      const all = root.querySelectorAll('*');
      for (const el of all) {{
        if (el.shadowRoot) collectMedia(el.shadowRoot, out);
      }}
      const frames = root.querySelectorAll('iframe');
      for (const fr of frames) {{
        try {{
          if (fr.contentDocument) collectMedia(fr.contentDocument, out);
        }} catch {{}}
      }}
    }} catch {{}}
  }};

  const applyAll = (shouldMute) => {{
    const media = [];
    collectMedia(document, media);
    for (const el of media) {{
      try {{
        if (shouldMute) {{
          if (el.dataset.aimPreMute === undefined) {{
            el.dataset.aimPreMute = el.muted ? '1' : '0';
          }}
          if (!el.muted) el.muted = true;
        }} else {{
          const wasMuted = el.dataset.aimPreMute === '1';
          delete el.dataset.aimPreMute;
          if (!wasMuted) el.muted = false;
        }}
      }} catch {{}}
    }}
    for (const ctx of Array.from(g.__aimAudioContexts || [])) {{
      try {{
        if (shouldMute && typeof ctx.suspend === 'function') {{
          ctx.suspend().catch(() => {{}});
        }} else if (!shouldMute && typeof ctx.resume === 'function') {{
          ctx.resume().catch(() => {{}});
        }}
      }} catch {{}}
    }}
    return media.length;
  }};

  g.__aimTabMuted = wantMuted;
  if (!g.__aimMuteListenersInstalled) {{
    g.__aimMuteListenersInstalled = true;
    const enforce = (ev) => {{
      if (!g.__aimTabMuted) return;
      const t = ev && ev.target;
      if (t && (t.tagName === 'AUDIO' || t.tagName === 'VIDEO')) {{
        try {{
          if (t.dataset.aimPreMute === undefined) t.dataset.aimPreMute = '0';
          if (!t.muted) t.muted = true;
        }} catch {{}}
      }}
    }};
    document.addEventListener('play', enforce, true);
    document.addEventListener('volumechange', enforce, true);
  }}

  if (wantMuted && !g.__aimMuteObserver && typeof MutationObserver !== 'undefined') {{
    const startObs = () => {{
      if (!document.documentElement || g.__aimMuteObserver) return;
      const obs = new MutationObserver(() => {{
        if (g.__aimTabMuted) applyAll(true);
      }});
      obs.observe(document.documentElement, {{ childList: true, subtree: true }});
      g.__aimMuteObserver = obs;
    }};
    if (document.documentElement) startObs();
    else document.addEventListener('DOMContentLoaded', startObs, {{ once: true }});
  }} else if (!wantMuted && g.__aimMuteObserver) {{
    try {{ g.__aimMuteObserver.disconnect(); }} catch {{}}
    g.__aimMuteObserver = null;
  }}

  const count = applyAll(wantMuted);
  return {{ muted: wantMuted, mediaCount: count }};
}})()"""


async def _cdp_send_and_recv(cdp_ws, req_id: int, method: str, params: dict | None = None, timeout: float = 2.5) -> dict:
    await cdp_ws.send(json.dumps({"id": req_id, "method": method, "params": params or {}}))
    deadline = time.monotonic() + timeout
    while True:
        remaining = max(0.05, deadline - time.monotonic())
        raw = await asyncio.wait_for(cdp_ws.recv(), timeout=remaining)
        msg = json.loads(raw)
        if msg.get("id") == req_id:
            return msg


async def _apply_tab_mute_via_cdp(target_id: str, muted: bool) -> dict:
    """Apply or remove persistent per-tab mute via loopback CDP WebSocket (#423)."""
    resolved_tid, ws_url, _ = await _resolve_target_ws(target_id)
    media_count = 0
    async with websockets.connect(ws_url, max_size=4 * 1024 * 1024) as cdp_ws:
        req_id = 1
        await _cdp_send_and_recv(cdp_ws, req_id, "Page.enable", {})
        req_id += 1

        prev_script_id = _TAB_MUTE_SCRIPT_IDS.pop(resolved_tid, "")
        if prev_script_id:
            try:
                await _cdp_send_and_recv(
                    cdp_ws,
                    req_id,
                    "Page.removeScriptToEvaluateOnNewDocument",
                    {"identifier": prev_script_id},
                )
                req_id += 1
            except Exception:
                pass

        if muted:
            add_res = await _cdp_send_and_recv(
                cdp_ws,
                req_id,
                "Page.addScriptToEvaluateOnNewDocument",
                {"source": _build_tab_mute_script(True)},
            )
            req_id += 1
            ident = ((add_res.get("result") or {}).get("identifier") or "").strip()
            if ident:
                _TAB_MUTE_SCRIPT_IDS[resolved_tid] = ident

        eval_res = await _cdp_send_and_recv(
            cdp_ws,
            req_id,
            "Runtime.evaluate",
            {
                "expression": _build_tab_mute_script(muted),
                "returnByValue": True,
                "awaitPromise": False,
            },
        )
        val = ((eval_res.get("result") or {}).get("result") or {}).get("value")
        if isinstance(val, dict):
            media_count = int(val.get("mediaCount") or 0)

    current_muted = _read_muted_targets()
    if muted:
        current_muted.add(resolved_tid)
    else:
        current_muted.discard(resolved_tid)
    _write_muted_targets(current_muted)
    return {
        "target_id": resolved_tid,
        "muted": bool(muted),
        "applied": True,
        "media_count": media_count,
    }


def _build_gui_spawn_env(
    base_env: dict[str, str] | None = None,
    x11_dir: str | None = None,
) -> tuple[dict[str, str], bool]:
    """Build subprocess env with WSLg / Linux X11 & Wayland sockets injected when running under systemd (#327)."""
    env = dict(base_env if base_env is not None else os.environ)
    if os.name == "nt":
        return env, True

    resolved_x11 = x11_dir or env.get("AIM_X11_SOCKET_DIR") or "/tmp/.X11-unix"
    if not env.get("DISPLAY") and os.path.exists(os.path.join(resolved_x11, "X0")):
        env["DISPLAY"] = ":0"

    uid = os.getuid() if hasattr(os, "getuid") else 1000
    runtime_dir = env.get("XDG_RUNTIME_DIR") or f"/run/user/{uid}"
    if not env.get("WAYLAND_DISPLAY") and os.path.exists(os.path.join(runtime_dir, "wayland-0")):
        env["WAYLAND_DISPLAY"] = "wayland-0"
        env.setdefault("XDG_RUNTIME_DIR", runtime_dir)

    has_display = bool(env.get("DISPLAY") or env.get("WAYLAND_DISPLAY"))
    return env, has_display


def _clean_signin_state_path() -> str:
    return os.path.join(_get_state_dir(), "clean_signin.json")


def _get_clean_signin_status(is_pid_alive_fn: Callable[[int], bool] = _is_pid_alive) -> dict:
    raw = _read_json_file(_clean_signin_state_path(), None)
    if not isinstance(raw, dict) or not raw.get("active"):
        return {"active": False, "pid": 0, "url": ""}
    pid = int(raw.get("pid") or 0)
    if pid > 0 and is_pid_alive_fn(pid):
        return {
            "active": True,
            "pid": pid,
            "url": str(raw.get("url") or ""),
            "startedAt": int(raw.get("startedAt") or 0),
        }
    return {"active": False, "pid": 0, "url": ""}


async def _stop_cdp_daemon_process() -> bool:
    """Detach screencast bridges and gracefully stop the loopback CDP browser so SQLite cookies flush (#327, #328)."""
    for bridge in list(_ACTIVE_BROWSER_BRIDGES):
        try:
            await bridge.close()
        except Exception:
            pass

    port = _get_cdp_port()
    profile_dir = _get_profile_dir()
    pid_file = os.path.join(profile_dir, ".aim-browser-cdp.pid")

    try:
        ver = await _cdp_http_json("/json/version", timeout=1.0)
        raw_bws = (ver or {}).get("webSocketDebuggerUrl") or ""
        if raw_bws:
            bws_url = _validate_cdp_browser_ws_url(raw_bws, port)
            async with websockets.connect(bws_url, max_size=2 * 1024 * 1024) as bws:
                await bws.send(json.dumps({"id": 1, "method": "Browser.close", "params": {}}))
                await asyncio.sleep(0.15)
    except Exception:
        pass

    pid = 0
    try:
        with open(pid_file, "r", encoding="utf-8") as fh:
            pid = int((fh.read() or "").strip() or 0)
    except Exception:
        pid = 0

    if pid > 0 and _is_pid_alive(pid):
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
        for _ in range(20):
            if not _is_pid_alive(pid):
                break
            await asyncio.sleep(0.12)
        if _is_pid_alive(pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass

    for _ in range(15):
        try:
            await _cdp_http_json("/json/version", timeout=0.4)
            await asyncio.sleep(0.15)
        except Exception:
            break

    try:
        if os.path.exists(pid_file):
            os.unlink(pid_file)
    except OSError:
        pass
    return True


def _should_isolate_browser_cgroup() -> bool:
    """Return True when launching Co-Pilot Chrome under supervised systemd so Chrome OOM kills stay isolated from tmux and aim-connect.service (#425)."""
    if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("AIM_CONNECT_TEST") == "1":
        return os.environ.get("AIM_TEST_FORCE_SYSTEMD_RUN") == "1"
    if not shutil.which("systemd-run"):
        return False
    xdg_cfg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME_DIR, ".config")
    if not os.path.isfile(os.path.join(xdg_cfg, "systemd", "user", "aim-connect.service")):
        return False
    try:
        sd_probe = subprocess.run(
            ["systemctl", "--user", "show-environment"],
            capture_output=True,
            timeout=2,
        )
        return sd_probe.returncode == 0
    except Exception:
        return False


def wrap_browser_command_for_isolated_cgroup(
    browser_argv: list[str],
    *,
    use_systemd_scope: bool | None = None,
    systemd_run_bin: str | None = ...,  # type: ignore[assignment]
) -> list[str]:
    """Wrap Chrome/Chromium launch in its own transient systemd scope with OOMPolicy=continue (#425)."""
    if not browser_argv:
        return []
    should_wrap = _should_isolate_browser_cgroup() if use_systemd_scope is None else bool(use_systemd_scope)
    if not should_wrap:
        return list(browser_argv)
    resolved_bin = shutil.which("systemd-run") if systemd_run_bin is ... else systemd_run_bin
    if not resolved_bin:
        return list(browser_argv)
    return [resolved_bin, "--user", "--scope", "--quiet", "--collect", "-p", "OOMPolicy=continue", "--", *browser_argv]


async def _spawn_cdp_process(
    initial_url: str = "about:blank",
    use_headless: bool = True,
    visible_window: bool = False,
) -> dict:
    binary = _find_browser_binary()
    if not binary:
        raise HTTPException(
            status_code=503,
            detail="No Chrome/Chromium binary found on host. Install google-chrome-stable or set BROWSER_BIN.",
        )

    port = _get_cdp_port()
    profile_dir = _get_profile_dir()
    spawn_env, _ = _build_gui_spawn_env()

    args = [
        binary,
        "--disable-dev-shm-usage",
        "--password-store=basic",
        "--disable-background-timer-throttling",
        "--disable-backgrounding-occluded-windows",
        "--disable-renderer-backgrounding",
        "--disable-features=CalculateNativeWinOcclusion,IntensiveWakeUpThrottling",
        f"--remote-debugging-address={CDP_LOOPBACK_HOST}",
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--window-size=1280,800",
    ]
    if use_headless:
        args.append("--headless=new")
    elif not visible_window:
        args.append("--start-minimized")
    args.append(initial_url)

    launch_argv = wrap_browser_command_for_isolated_cgroup(args)
    proc = subprocess.Popen(
        launch_argv,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        env=spawn_env,
    )
    pid_file = os.path.join(profile_dir, ".aim-browser-cdp.pid")
    try:
        with open(pid_file, "w", encoding="utf-8") as f:
            f.write(str(proc.pid))
    except OSError:
        pass

    for _ in range(25):
        status = await _collect_browser_status()
        if status["running"]:
            return {**status, "started": True, "headless": use_headless}
        await asyncio.sleep(0.25)

    raise HTTPException(status_code=504, detail=f"Chrome CDP did not start on {CDP_LOOPBACK_HOST}:{port}")


async def _restore_saved_tabs_and_leases(saved_tabs: list[dict]) -> None:
    """Re-bind saved tab URLs and lease metadata onto a freshly restarted :9222 browser (#327)."""
    if not saved_tabs:
        return
    try:
        targets = await _cdp_http_json("/json/list", timeout=2.0)
    except Exception:
        targets = []
    pages = [t for t in (targets if isinstance(targets, list) else []) if isinstance(t, dict) and t.get("type") == "page"]
    restored_leases: dict[str, dict] = {}
    new_order: list[str] = []
    now_ms = int(time.time() * 1000)

    first = saved_tabs[0]
    if pages:
        first_tid = pages[0].get("id", "")
        if first_tid:
            new_order.append(first_tid)
            if first.get("lease"):
                restored_leases[first["lease"]] = {
                    "lease": first["lease"],
                    "targetId": first_tid,
                    "actor": first.get("actor") or first["lease"],
                    "session": first.get("session") or "",
                    "url": first.get("url") or "about:blank",
                    "title": first.get("title") or "",
                    "waitingForHuman": first.get("waitingForHuman"),
                    "updatedAt": now_ms,
                }

    for extra in saved_tabs[1:]:
        raw_u = extra.get("url") or "about:blank"
        try:
            clean_u = _normalize_nav_url(raw_u)
        except ValueError:
            clean_u = "about:blank"
        try:
            created = await _cdp_open_tab(clean_u, background=True)
            tid = created.get("id", "")
            if tid:
                new_order.append(tid)
                if extra.get("lease"):
                    restored_leases[extra["lease"]] = {
                        "lease": extra["lease"],
                        "targetId": tid,
                        "actor": extra.get("actor") or extra["lease"],
                        "session": extra.get("session") or "",
                        "url": clean_u,
                        "title": extra.get("title") or "",
                        "waitingForHuman": extra.get("waitingForHuman"),
                        "updatedAt": now_ms,
                    }
        except Exception:
            continue

    if new_order:
        _KNOWN_TAB_ORDER[:] = new_order
    if restored_leases:
        _write_leases(restored_leases)


async def _reconcile_exited_clean_signin() -> None:
    """Auto-resume :9222 when the Operator closes the desktop Clean Sign-In Chrome window directly (#327)."""
    cpath = _clean_signin_state_path()
    raw = _read_json_file(cpath, None)
    if not isinstance(raw, dict) or not raw.get("active"):
        return
    pid = int(raw.get("pid") or 0)
    if pid > 0 and _is_pid_alive(pid):
        return
    saved_tabs = raw.get("saved_tabs") if isinstance(raw.get("saved_tabs"), list) else []
    fallback_url = str(raw.get("url") or (saved_tabs[0].get("url") if saved_tabs else "about:blank") or "about:blank")
    try:
        os.unlink(cpath)
    except OSError:
        pass
    try:
        await _spawn_cdp_process(initial_url=fallback_url, use_headless=True, visible_window=False)
        if saved_tabs:
            await _restore_saved_tabs_and_leases(saved_tabs)
    except Exception:
        pass


async def _collect_browser_status(target_id: str = "", _reconcile: bool = True) -> dict:
    if _reconcile and os.path.exists(_clean_signin_state_path()):
        await _reconcile_exited_clean_signin()
    port = _get_cdp_port()
    hud = _read_hud(target_id=target_id)
    favorites = _read_favorites()
    _, has_display = _build_gui_spawn_env()
    clean_signin = _get_clean_signin_status()
    try:
        version_info = await _cdp_http_json("/json/version", timeout=1.5)
        targets = await _cdp_http_json("/json/list", timeout=1.5)
        tabs = _merge_tabs_with_leases(targets if isinstance(targets, list) else [])
        if _reconcile and await _maybe_reap_idle_browser(tabs):
            return {
                "running": False,
                "headless": True,
                "has_display": has_display,
                "clean_signin": clean_signin,
                "cdp_port": port,
                "browser": "",
                "tabs": [],
                "favorites": favorites,
                "hud": hud,
                "waiting_leases": _extract_waiting_leases_summary(_read_leases()),
                "idle_reaped": True,
            }
        ua_sig = f"{version_info.get('User-Agent', '')} {version_info.get('Browser', '')}"
        is_headless = bool(re.search(r"headlesschrome", ua_sig, re.IGNORECASE))
        waiting_leases = [
            {
                "lease": t["lease"],
                "targetId": t["id"],
                "actor": t["actor"],
                "session": t["session"],
                **t["waitingForHuman"],
            }
            for t in tabs
            if t.get("waitingForHuman")
        ]
        return {
            "running": True,
            "headless": is_headless,
            "has_display": has_display,
            "clean_signin": clean_signin,
            "cdp_port": port,
            "browser": version_info.get("Browser", "Chromium"),
            "tabs": tabs,
            "favorites": favorites,
            "hud": hud,
            "waiting_leases": waiting_leases,
        }
    except Exception:
        return {
            "running": False,
            "headless": True,
            "has_display": has_display,
            "clean_signin": clean_signin,
            "cdp_port": port,
            "browser": "",
            "tabs": [],
            "favorites": favorites,
            "hud": hud,
            "waiting_leases": _extract_waiting_leases_summary(_read_leases()),
        }


def _find_browser_binary() -> str | None:
    env_bin = (os.environ.get("BROWSER_BIN") or "").strip()
    if env_bin and (os.path.isfile(env_bin) or shutil.which(env_bin)):
        return env_bin
    for candidate in ("google-chrome-stable", "google-chrome", "chromium", "chromium-browser", "chrome"):
        resolved = shutil.which(candidate)
        if resolved:
            return resolved
    return None


class BrowserStartRequest(BaseModel):
    mode: str = "auto"  # auto | headless | headed
    url: str = "about:blank"


class OpenTabRequest(BaseModel):
    url: str = "about:blank"
    lease: str = ""
    actor: str = ""
    session: str = ""
    background: bool | None = None


class FavoriteRequest(BaseModel):
    url: str
    title: str = ""
    folderId: str = ""


class CreateFavoriteFolderRequest(BaseModel):
    title: str


class UpdateFavoriteRequest(BaseModel):
    title: str | None = None
    url: str | None = None
    folderId: str | None = None


class ReorderFavoritesRequest(BaseModel):
    ids: list[str]


@router.get("/api/browser/favorites", dependencies=[Depends(verify_token), Depends(require_admin)])
async def list_browser_favorites():
    """Return server-persisted browser favorites and folders (#250, #329)."""
    return {"favorites": _read_favorites()}


@router.post("/api/browser/favorites", dependencies=[Depends(verify_token), Depends(require_admin)])
async def save_browser_favorite(req: FavoriteRequest):
    """Upsert a browser favorite in 0600 favorites.json (#250, #329)."""
    try:
        clean_url = _normalize_nav_url(req.url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if clean_url == "about:blank":
        raise HTTPException(status_code=400, detail="Cannot bookmark about:blank")

    existing = _read_favorites()
    folder_id = (req.folderId or "").strip()
    if folder_id:
        if not any(f.get("id") == folder_id and f.get("type") == "folder" for f in existing):
            raise HTTPException(status_code=400, detail="Target folder does not exist")

    fav_id = _favorite_id_for_url(clean_url)
    entry = {
        "id": fav_id,
        "type": "link",
        "title": _default_favorite_title(clean_url, req.title),
        "url": clean_url,
        "folderId": folder_id,
        "createdAt": int(time.time() * 1000),
    }
    replaced = False
    updated: list[dict] = []
    for item in existing:
        if item.get("id") == fav_id and item.get("type") != "folder":
            next_folder = folder_id if req.folderId != "" else item.get("folderId", "")
            updated.append({**item, "type": "link", "title": entry["title"], "url": clean_url, "folderId": next_folder})
            replaced = True
        else:
            updated.append(item)
    if not replaced:
        updated.append(entry)
    _write_favorites(updated)
    normalized = _read_favorites()
    saved = next((f for f in normalized if f["id"] == fav_id), entry)
    return {"favorite": saved, "favorites": normalized}


@router.post("/api/browser/favorites/folders", dependencies=[Depends(verify_token), Depends(require_admin)])
async def create_browser_favorite_folder(req: CreateFavoriteFolderRequest):
    """Create a Chrome-style bookmark folder on the Favorites bar (#329)."""
    clean_title = (req.title or "").strip()[:60]
    if not clean_title:
        raise HTTPException(status_code=400, detail="Folder title is required")

    existing = _read_favorites()
    fid = _folder_id_seed(clean_title)
    while any(f.get("id") == fid for f in existing):
        fid = _folder_id_seed(f"{clean_title}-{time.time_ns()}")

    folder_entry = {
        "id": fid,
        "type": "folder",
        "title": clean_title,
        "url": "",
        "folderId": "",
        "createdAt": int(time.time() * 1000),
    }
    updated = [*existing, folder_entry]
    _write_favorites(updated)
    normalized = _read_favorites()
    saved = next((f for f in normalized if f["id"] == fid), folder_entry)
    return {"folder": saved, "favorites": normalized}


@router.put("/api/browser/favorites/order", dependencies=[Depends(verify_token), Depends(require_admin)])
async def reorder_browser_favorites(req: ReorderFavoritesRequest):
    """Persist drag-and-drop order of folders and bookmarks in favorites.json (#329)."""
    seen: set[str] = set()
    ordered_ids: list[str] = []
    for raw_id in req.ids or []:
        fid = (raw_id or "").strip()
        if not FAVORITE_ID_RE.match(fid):
            raise HTTPException(status_code=400, detail=f"Invalid favorite id: {raw_id!r}")
        if fid not in seen:
            seen.add(fid)
            ordered_ids.append(fid)

    existing = _read_favorites()
    by_id = {f["id"]: f for f in existing}
    reordered: list[dict] = [by_id[fid] for fid in ordered_ids if fid in by_id]
    for item in existing:
        if item["id"] not in seen:
            reordered.append(item)
    _write_favorites(reordered)
    return {"favorites": _read_favorites()}


@router.patch("/api/browser/favorites/{fav_id}", dependencies=[Depends(verify_token), Depends(require_admin)])
async def update_browser_favorite(fav_id: str, req: UpdateFavoriteRequest):
    """Rename a favorite or folder, edit its URL, or move a bookmark into/out of a folder (#329)."""
    if not FAVORITE_ID_RE.match(fav_id or ""):
        raise HTTPException(status_code=400, detail="Invalid favorite id")

    existing = _read_favorites()
    idx = next((i for i, item in enumerate(existing) if item.get("id") == fav_id), None)
    if idx is None:
        raise HTTPException(status_code=404, detail="Favorite item not found")

    target = dict(existing[idx])
    is_folder = target.get("type") == "folder"

    if req.title is not None:
        clean_t = req.title.strip()[:80]
        if not clean_t:
            raise HTTPException(status_code=400, detail="Title cannot be empty")
        target["title"] = clean_t[:60] if is_folder else clean_t

    if not is_folder and req.url is not None:
        try:
            clean_url = _normalize_nav_url(req.url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        if clean_url == "about:blank":
            raise HTTPException(status_code=400, detail="Cannot bookmark about:blank")
        target["url"] = clean_url

    if req.folderId is not None:
        if is_folder and req.folderId.strip():
            raise HTTPException(status_code=400, detail="Nested folders are not supported on the top bar")
        dest = req.folderId.strip()
        if dest and not any(f.get("id") == dest and f.get("type") == "folder" for f in existing):
            raise HTTPException(status_code=400, detail="Target folder does not exist")
        target["folderId"] = dest

    existing[idx] = target
    _write_favorites(existing)
    normalized = _read_favorites()
    saved = next((f for f in normalized if f["id"] == fav_id), target)
    return {"item": saved, "favorites": normalized}


@router.delete("/api/browser/favorites/{fav_id}", dependencies=[Depends(verify_token), Depends(require_admin)])
async def delete_browser_favorite(fav_id: str, delete_contents: bool = False):
    """Delete a favorite or folder (promoting folder bookmarks to root bar unless delete_contents=True) (#250, #329)."""
    if not FAVORITE_ID_RE.match(fav_id or ""):
        raise HTTPException(status_code=400, detail="Invalid favorite id")
    existing = _read_favorites()
    target = next((f for f in existing if f.get("id") == fav_id), None)
    if target is None:
        return {"deleted": fav_id, "favorites": existing}

    filtered: list[dict] = []
    for f in existing:
        if f.get("id") == fav_id:
            continue
        if target.get("type") == "folder" and f.get("folderId") == fav_id:
            if delete_contents:
                continue
            filtered.append({**f, "folderId": ""})
        else:
            filtered.append(f)
    _write_favorites(filtered)
    return {"deleted": fav_id, "favorites": _read_favorites()}


@router.get("/api/browser/status", dependencies=[Depends(verify_token), Depends(require_admin)])
async def get_browser_status(target_id: str = ""):
    """Return loopback CDP daemon status, leased tabs, and per-target agent HUD state (#240, #274)."""
    clean_tid = (target_id or "").strip() if TARGET_ID_RE.match((target_id or "").strip()) else ""
    return await _collect_browser_status(target_id=clean_tid)


class HostWindowRequest(BaseModel):
    action: str = "show"  # show | hide
    url: str = ""


class CleanSignInRequest(BaseModel):
    url: str = ""


class CleanSignInResumeRequest(BaseModel):
    mode: str = "headless"  # headless | headed


@router.post("/api/browser/start", dependencies=[Depends(verify_token), Depends(require_admin)])
async def start_browser_daemon(req: BrowserStartRequest | None = None):
    """Idempotently start local loopback Chromium CDP daemon on 127.0.0.1 (#240, #326, #327, #419)."""
    body = req or BrowserStartRequest()
    raw_url = (body.url or "").strip()
    try:
        initial_url = _normalize_nav_url(raw_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    _touch_browser_activity()
    current = await _collect_browser_status(_reconcile=False)
    if current["running"]:
        if raw_url and initial_url != "about:blank":
            try:
                created = await _cdp_open_tab(initial_url, background=False)
                opened_tid = (created or {}).get("id", "")
                if opened_tid:
                    refreshed = await _collect_browser_status(target_id=opened_tid)
                    return {**refreshed, "started": False, "opened_target_id": opened_tid}
            except Exception:
                pass
        return {**current, "started": False}

    use_headless = body.mode != "headed"
    visible_win = body.mode == "headed_visible"
    return await _spawn_cdp_process(initial_url=initial_url, use_headless=use_headless, visible_window=visible_win)


@router.post("/api/browser/host-window", dependencies=[Depends(verify_token), Depends(require_admin)])
async def toggle_host_browser_window(req: HostWindowRequest | None = None):
    """Pop out the live :9222 Chrome profile onto the host/WSLg desktop or dock back to headless (#327)."""
    body = req or HostWindowRequest()
    action = (body.action or "show").strip().lower()
    if action not in ("show", "hide"):
        raise HTTPException(status_code=400, detail="action must be 'show' or 'hide'")

    _, has_display = _build_gui_spawn_env()
    if action == "show" and not has_display:
        raise HTTPException(
            status_code=409,
            detail="No host GUI display (WSLg / X11 / Wayland) detected on server.",
        )

    _touch_browser_activity()
    current = await _collect_browser_status(_reconcile=False)
    saved_tabs = list(current.get("tabs") or [])
    fallback_url = "https://accounts.google.com"
    if body.url:
        try:
            fallback_url = _normalize_nav_url(body.url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    elif saved_tabs:
        fallback_url = saved_tabs[0].get("url") or "about:blank"

    if action == "show":
        if current.get("running") and not current.get("headless", True):
            try:
                _, ws_url, _ = await _resolve_target_ws(saved_tabs[0]["id"] if saved_tabs else "")
                async with websockets.connect(ws_url, max_size=4 * 1024 * 1024) as cdp_ws:
                    await cdp_ws.send(json.dumps({"id": 1, "method": "Browser.getWindowForTarget", "params": {}}))
                    win_msg = json.loads(await asyncio.wait_for(cdp_ws.recv(), timeout=2.0))
                    wid = (win_msg.get("result") or {}).get("windowId")
                    if wid is not None:
                        await cdp_ws.send(
                            json.dumps(
                                {"id": 2, "method": "Browser.setWindowBounds", "params": {"windowId": wid, "bounds": {"windowState": "normal"}}}
                            )
                        )
                        await asyncio.wait_for(cdp_ws.recv(), timeout=2.0)
                    await cdp_ws.send(json.dumps({"id": 3, "method": "Page.bringToFront", "params": {}}))
            except Exception:
                pass
            return await _collect_browser_status()

        await _stop_cdp_daemon_process()
        await _spawn_cdp_process(initial_url=fallback_url, use_headless=False, visible_window=True)
        if saved_tabs:
            await _restore_saved_tabs_and_leases(saved_tabs)
        return await _collect_browser_status()

    # action == "hide": return headed window cleanly to background --headless=new
    await _stop_cdp_daemon_process()
    await _spawn_cdp_process(initial_url=fallback_url, use_headless=True, visible_window=False)
    if saved_tabs:
        await _restore_saved_tabs_and_leases(saved_tabs)
    return await _collect_browser_status()


@router.post("/api/browser/clean-signin", dependencies=[Depends(verify_token), Depends(require_admin)])
async def start_clean_host_signin(req: CleanSignInRequest | None = None):
    """Pause :9222 CDP and open stock zero-CDP Chrome on ~/.cache/aim-browser-profile for Google OAuth/2FA (#327)."""
    body = req or CleanSignInRequest()
    spawn_env, has_display = _build_gui_spawn_env()
    if not has_display:
        raise HTTPException(
            status_code=409,
            detail="No host GUI display (WSLg / X11 / Wayland) detected on server.",
        )

    binary = _find_browser_binary()
    if not binary:
        raise HTTPException(status_code=503, detail="No Chrome/Chromium binary found on host.")

    _touch_browser_activity()
    current = await _collect_browser_status(_reconcile=False)
    saved_tabs = list(current.get("tabs") or [])
    raw_target_url = (body.url or "").strip() or (saved_tabs[0].get("url") if saved_tabs else "") or "https://accounts.google.com"
    try:
        clean_url = _normalize_nav_url(raw_target_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if clean_url == "about:blank":
        clean_url = "https://accounts.google.com"

    await _stop_cdp_daemon_process()

    profile_dir = _get_profile_dir()
    args = [
        binary,
        "--password-store=basic",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--window-size=1280,860",
        clean_url,
    ]
    launch_argv = wrap_browser_command_for_isolated_cgroup(args)
    proc = subprocess.Popen(
        launch_argv,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        env=spawn_env,
    )
    _write_json_atomic(
        _clean_signin_state_path(),
        {
            "active": True,
            "pid": proc.pid,
            "url": clean_url,
            "startedAt": int(time.time() * 1000),
            "saved_tabs": saved_tabs,
        },
    )
    return await _collect_browser_status()


@router.post("/api/browser/clean-signin/resume", dependencies=[Depends(verify_token), Depends(require_admin)])
async def resume_from_clean_signin(req: CleanSignInResumeRequest | None = None):
    """Gracefully close stock Clean Sign-In Chrome (flushing Google cookies) and resume :9222 Co-Pilot (#327)."""
    body = req or CleanSignInResumeRequest()
    cpath = _clean_signin_state_path()
    raw = _read_json_file(cpath, {})
    saved_tabs = raw.get("saved_tabs") if isinstance(raw, dict) and isinstance(raw.get("saved_tabs"), list) else []
    fallback_url = (
        (saved_tabs[0].get("url") if saved_tabs else "")
        or (raw.get("url") if isinstance(raw, dict) else "")
        or "about:blank"
    )
    pid = int(raw.get("pid") or 0) if isinstance(raw, dict) else 0
    if pid > 0 and _is_pid_alive(pid):
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
        for _ in range(25):
            if not _is_pid_alive(pid):
                break
            await asyncio.sleep(0.12)
        if _is_pid_alive(pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass

    try:
        if os.path.exists(cpath):
            os.unlink(cpath)
    except OSError:
        pass

    use_headless = (body.mode or "headless").strip().lower() != "headed"
    await _spawn_cdp_process(
        initial_url=fallback_url,
        use_headless=use_headless,
        visible_window=not use_headless,
    )
    if saved_tabs:
        await _restore_saved_tabs_and_leases(saved_tabs)
    return await _collect_browser_status()


async def _cdp_open_tab(clean_url: str, background: bool = False) -> dict:
    """Create a CDP page tab, isolating headless tabs via newWindow=True so concurrent tabs stay visible (#326, #382)."""
    port = _get_cdp_port()
    try:
        ver = await _cdp_http_json("/json/version", timeout=1.5)
    except Exception:
        ver = {}
    ua_sig = f"{(ver or {}).get('User-Agent', '')} {(ver or {}).get('Browser', '')}"
    is_headless = bool(re.search(r"headlesschrome", ua_sig, re.IGNORECASE))
    raw_bws = (ver or {}).get("webSocketDebuggerUrl") or ""

    if raw_bws and (is_headless or background):
        try:
            bws_url = _validate_cdp_browser_ws_url(raw_bws, port)
            create_params: dict[str, Any] = {
                "url": clean_url,
                "background": bool(background),
            }
            if is_headless:
                create_params["newWindow"] = True
            async with websockets.connect(bws_url, max_size=4 * 1024 * 1024) as bws:
                await bws.send(
                    json.dumps(
                        {
                            "id": 1,
                            "method": "Target.createTarget",
                            "params": create_params,
                        }
                    )
                )
                while True:
                    raw_msg = await asyncio.wait_for(bws.recv(), timeout=3.0)
                    parsed = json.loads(raw_msg)
                    if parsed.get("id") == 1:
                        tid = ((parsed.get("result") or {}).get("targetId") or "").strip()
                        if tid:
                            return {
                                "id": tid,
                                "type": "page",
                                "title": "",
                                "url": clean_url,
                                "webSocketDebuggerUrl": f"ws://{CDP_LOOPBACK_HOST}:{port}/devtools/page/{tid}",
                            }
                        break
        except Exception:
            pass

    encoded = urllib.parse.quote(clean_url, safe="")
    try:
        return await _cdp_http_json(f"/json/new?{encoded}", method="PUT", timeout=3.0)
    except Exception:
        return await _cdp_http_json(f"/json/new?{encoded}", method="GET", timeout=3.0)


@router.post("/api/browser/tabs", dependencies=[Depends(verify_token), Depends(require_admin)])
async def open_browser_tab(req: OpenTabRequest):
    """Open a new CDP page tab and optionally bind a named lease (#240, #326)."""
    try:
        clean_url = _normalize_nav_url(req.url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    lease = (req.lease or "").strip()
    if lease and not LEASE_NAME_RE.match(lease):
        raise HTTPException(status_code=400, detail="Invalid lease name")

    use_background = req.background if req.background is not None else bool(lease)
    try:
        created = await _cdp_open_tab(clean_url, background=use_background)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"CDP daemon unreachable: {exc}")

    tid = created.get("id", "")
    _touch_browser_activity()
    if tid and bool(_read_browser_settings().get("mute_new_tabs", False)):
        try:
            await _apply_tab_mute_via_cdp(tid, True)
        except Exception:
            pass
    if not lease:
        _write_json_atomic(
            os.path.join(_get_state_dir(), "operator_activity.json"),
            {"operatorActiveAt": int(time.time() * 1000)},
        )
    elif tid:
        entry = {
            "lease": lease,
            "targetId": tid,
            "actor": (req.actor or lease).strip()[:64],
            "session": (req.session or "").strip()[:64],
            "url": created.get("url") or clean_url,
            "title": created.get("title") or "",
            "updatedAt": int(time.time() * 1000),
        }

        def _upsert_lease(curr: dict[str, dict]) -> tuple[dict[str, dict], bool]:
            curr[lease] = entry
            return curr, True

        _mutate_leases(_upsert_lease)

    status = await _collect_browser_status()
    return {"tab": created, "tabs": status["tabs"]}


class ReorderTabsRequest(BaseModel):
    target_ids: list[str]


class CloseAllTabsRequest(BaseModel):
    keep_leased: bool = False
    keep_pinned: bool = True
    stop_browser: bool = False


@router.post("/api/browser/stop", dependencies=[Depends(verify_token), Depends(require_admin)])
async def stop_browser_daemon():
    """Shut down the loopback :9222 browser process completely and clear transient tab/HUD state (#328)."""
    await _stop_cdp_daemon_process()
    _KNOWN_TAB_ORDER.clear()
    _RECENTLY_CLOSED_TARGETS.clear()
    _delete_disk_tab_telemetry("")
    _write_leases({})
    hud_path = os.path.join(_get_state_dir(), "hud.json")
    try:
        if os.path.exists(hud_path):
            os.unlink(hud_path)
    except OSError:
        pass
    status = await _collect_browser_status(_reconcile=False)
    return {**status, "stopped": True}


@router.put("/api/browser/tabs/order", dependencies=[Depends(verify_token), Depends(require_admin)])
async def reorder_browser_tabs(req: ReorderTabsRequest):
    """Persist drag-and-drop tab order across /api/browser/status polls (#328)."""
    clean_ids: list[str] = []
    seen: set[str] = set()
    for raw_id in req.target_ids or []:
        tid = (raw_id or "").strip()
        if not tid or not TARGET_ID_RE.match(tid):
            raise HTTPException(status_code=400, detail=f"Invalid target_id: {raw_id!r}")
        if tid not in seen:
            seen.add(tid)
            clean_ids.append(tid)

    # Ensure _KNOWN_TAB_ORDER is hydrated from live targets first if empty
    _touch_browser_activity()
    current = await _collect_browser_status(_reconcile=False)
    live_ids = [t["id"] for t in (current.get("tabs") or []) if t.get("id")]
    merged_order = [tid for tid in clean_ids if tid in live_ids or not live_ids]
    for tid in live_ids:
        if tid not in merged_order:
            merged_order.append(tid)
    _KNOWN_TAB_ORDER[:] = merged_order

    status = await _collect_browser_status()
    return {"order": list(_KNOWN_TAB_ORDER), "tabs": status["tabs"]}


@router.post("/api/browser/tabs/close-all", dependencies=[Depends(verify_token), Depends(require_admin)])
async def close_all_browser_tabs(req: CloseAllTabsRequest | None = None):
    """Close all open CDP tabs (or all non-leased tabs when keep_leased=True) in one call (#328)."""
    body = req or CloseAllTabsRequest()
    _touch_browser_activity()
    current = await _collect_browser_status(_reconcile=False)
    tabs_to_close = [
        t
        for t in (current.get("tabs") or [])
        if t.get("id")
        and (not body.keep_leased or not t.get("lease"))
        and (not body.keep_pinned or not t.get("pinned"))
    ]
    closed_ids: list[str] = []
    now_mono = time.monotonic()

    for tab in tabs_to_close:
        tid = tab["id"]
        _RECENTLY_CLOSED_TARGETS[tid] = now_mono
        attached = [b for b in list(_ACTIVE_BROWSER_BRIDGES) if b.target_id == tid]
        for bridge in attached:
            await bridge.close()
        try:
            await _cdp_http_text(f"/json/close/{tid}", method="GET", timeout=2.0)
            closed_ids.append(tid)
            _delete_disk_tab_telemetry(tid)
        except Exception:
            _RECENTLY_CLOSED_TARGETS.pop(tid, None)
        if tid in _KNOWN_TAB_ORDER:
            _KNOWN_TAB_ORDER.remove(tid)

    if closed_ids:
        closed_set = set(closed_ids)
        remaining_muted = _read_muted_targets() - closed_set
        _write_muted_targets(remaining_muted)
        remaining_pinned = _read_pinned_targets() - closed_set
        _write_pinned_targets(remaining_pinned)
        for tid in closed_set:
            _TAB_MUTE_SCRIPT_IDS.pop(tid, None)

        def _prune_closed_leases(curr: dict[str, dict]) -> tuple[dict[str, dict], bool]:
            filtered = {k: v for k, v in curr.items() if isinstance(v, dict) and v.get("targetId") not in closed_set}
            return filtered, len(filtered) != len(curr)

        _mutate_leases(_prune_closed_leases)

    if body.stop_browser:
        await _stop_cdp_daemon_process()

    status = await _collect_browser_status()
    return {"closed_count": len(closed_ids), "closed_ids": closed_ids, "tabs": status["tabs"], "running": status["running"]}


class TabMuteRequest(BaseModel):
    muted: bool | None = None


@router.post("/api/browser/tabs/{target_id}/mute", dependencies=[Depends(verify_token), Depends(require_admin)])
async def toggle_browser_tab_mute(target_id: str, req: TabMuteRequest | None = None):
    """Mute or unmute audio in a specific Co-Pilot Browser tab via CDP (#423)."""
    if not TARGET_ID_RE.match(target_id or ""):
        raise HTTPException(status_code=400, detail="Invalid target_id")
    body = req or TabMuteRequest()
    current_muted = _read_muted_targets()
    desired = (not (target_id in current_muted)) if body.muted is None else bool(body.muted)
    try:
        return await _apply_tab_mute_via_cdp(target_id, desired)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Failed to toggle tab audio: {exc}")


class TabPinRequest(BaseModel):
    pinned: bool | None = None


@router.post("/api/browser/tabs/{target_id}/pin", dependencies=[Depends(verify_token), Depends(require_admin)])
async def toggle_browser_tab_pin(target_id: str, req: TabPinRequest | None = None):
    """Pin or unpin a Co-Pilot Browser tab (locked left, protected from close) (#424)."""
    if not TARGET_ID_RE.match(target_id or ""):
        raise HTTPException(status_code=400, detail="Invalid target_id")
    body = req or TabPinRequest()
    current_pinned = _read_pinned_targets()
    desired = (not (target_id in current_pinned)) if body.pinned is None else bool(body.pinned)
    if desired:
        current_pinned.add(target_id)
    else:
        current_pinned.discard(target_id)
    _write_pinned_targets(current_pinned)
    _touch_browser_activity()
    status = await _collect_browser_status()
    return {"target_id": target_id, "pinned": desired, "tabs": status.get("tabs") or []}


@router.post("/api/browser/tabs/{target_id}/reload", dependencies=[Depends(verify_token), Depends(require_admin)])
async def reload_browser_tab(target_id: str):
    """Reload a specific Co-Pilot Browser tab via CDP without switching active focus (#424)."""
    if not TARGET_ID_RE.match(target_id or ""):
        raise HTTPException(status_code=400, detail="Invalid target_id")
    _touch_browser_activity()
    try:
        resolved_tid, ws_url, _ = await _resolve_target_ws(target_id)
        async with websockets.connect(ws_url, max_size=4 * 1024 * 1024) as cdp_ws:
            await _cdp_send_and_recv(cdp_ws, 1, "Page.reload", {"ignoreCache": False})
        return {"target_id": resolved_tid, "reloaded": True}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Failed to reload tab: {exc}")


@router.delete("/api/browser/tabs/{target_id}", dependencies=[Depends(verify_token), Depends(require_admin)])
async def close_browser_tab(target_id: str):
    """Close a CDP tab by targetId, detaching active screencast bridges first (#240, #249)."""
    if not TARGET_ID_RE.match(target_id or ""):
        raise HTTPException(status_code=400, detail="Invalid target_id")

    # Mark closed immediately and detach any attached DevTools screencast bridge so
    # Chromium tears down the page target right away without waiting for a tab switch (#249).
    _RECENTLY_CLOSED_TARGETS[target_id] = time.monotonic()
    attached = [b for b in list(_ACTIVE_BROWSER_BRIDGES) if b.target_id == target_id]
    for bridge in attached:
        await bridge.close()

    try:
        # Note: Chromium /json/close/{id} returns plain text "Target is closing", not JSON (#251)
        await _cdp_http_text(f"/json/close/{target_id}", method="GET", timeout=2.5)
    except Exception as exc:
        _RECENTLY_CLOSED_TARGETS.pop(target_id, None)
        raise HTTPException(status_code=502, detail=f"Failed to close tab: {exc}")

    if target_id in _KNOWN_TAB_ORDER:
        _KNOWN_TAB_ORDER.remove(target_id)
    _delete_disk_tab_telemetry(target_id)
    _TAB_MUTE_SCRIPT_IDS.pop(target_id, None)
    rem_muted = _read_muted_targets()
    if target_id in rem_muted:
        rem_muted.discard(target_id)
        _write_muted_targets(rem_muted)
    rem_pinned = _read_pinned_targets()
    if target_id in rem_pinned:
        rem_pinned.discard(target_id)
        _write_pinned_targets(rem_pinned)

    def _remove_closed_lease(curr: dict[str, dict]) -> tuple[dict[str, dict], bool]:
        filtered_map = {k: v for k, v in curr.items() if isinstance(v, dict) and v.get("targetId") != target_id}
        return filtered_map, len(filtered_map) != len(curr)

    _mutate_leases(_remove_closed_lease)

    status = await _collect_browser_status()
    return {"closed": target_id, "tabs": status["tabs"]}


@router.post(
    "/api/browser/leases/{lease}/clear-human",
    dependencies=[Depends(verify_token), Depends(require_admin)],
)
async def clear_browser_lease_human_hold(lease: str):
    """Clear aim-browser waitingForHuman hold on a named lease once Operator completes sign-in/2FA (#275)."""
    clean_lease = (lease or "").strip()
    if not LEASE_NAME_RE.match(clean_lease):
        raise HTTPException(status_code=400, detail="Invalid lease name")

    cleared_flag = False

    def _clear_hold(curr: dict[str, dict]) -> tuple[dict[str, dict], bool]:
        nonlocal cleared_flag
        entry = curr.get(clean_lease)
        if isinstance(entry, dict) and "waitingForHuman" in entry:
            next_entry = dict(entry)
            next_entry.pop("waitingForHuman", None)
            next_entry["updatedAt"] = int(time.time() * 1000)
            curr[clean_lease] = next_entry
            cleared_flag = True
            return curr, True
        return curr, False

    _mutate_leases(_clear_hold)
    status = await _collect_browser_status()
    return {
        "lease": clean_lease,
        "cleared": cleared_flag,
        "tabs": status["tabs"],
        "waiting_leases": status["waiting_leases"],
    }


MAX_FULL_PAGE_HEIGHT = 12000
MAX_SAVED_SHOT_BYTES = 25 * 1024 * 1024
MAX_STAGED_UPLOAD_BYTES = 50 * 1024 * 1024
MAX_DIAGNOSTIC_MD_BYTES = 256 * 1024
MAX_BRIDGE_TELEMETRY_ITEMS = 25


class SaveDiagnosticReportRequest(BaseModel):
    kind: str = "errors"
    url: str = ""
    content_markdown: str


def _write_private_diagnostic_md(md_text: str, prefix: str, slug_raw: str) -> tuple[str, str, int]:
    clean_slug = re.sub(r"[^a-zA-Z0-9._-]", "-", slug_raw or "page").strip("-") or "page"
    ts_ms = int(time.time() * 1000)
    filename = f"{prefix}-{clean_slug[:40]}-{ts_ms}.md"
    shots_dir = _get_shots_dir()
    full_path = os.path.join(shots_dir, filename)
    encoded = md_text.encode("utf-8", errors="replace")[:MAX_DIAGNOSTIC_MD_BYTES]
    fd = os.open(full_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, encoded)
    finally:
        os.close(fd)
    try:
        os.chmod(full_path, 0o600)
    except OSError:
        pass
    return filename, full_path, len(encoded)


def _disk_telemetry_path(target_id: str) -> str:
    safe_tid = re.sub(r"[^A-Za-z0-9._-]", "_", target_id or "unknown")[:128] or "unknown"
    return os.path.join(_get_state_dir(), "telemetry", f"{safe_tid}.json")


def _delete_disk_tab_telemetry(target_id: str = "") -> int:
    """Remove per-tab disk telemetry file, or clear all cached tab telemetry when target_id is empty (#333)."""
    removed = 0
    if target_id:
        tpath = _disk_telemetry_path(target_id)
        try:
            if os.path.isfile(tpath):
                os.unlink(tpath)
                removed += 1
        except OSError:
            pass
        return removed

    tel_dir = os.path.join(_get_state_dir(), "telemetry")
    try:
        entries = list(os.scandir(tel_dir))
    except OSError:
        return 0
    for entry in entries:
        if entry.is_file() and entry.name.endswith(".json"):
            try:
                os.unlink(entry.path)
                removed += 1
            except OSError:
                pass
    return removed


def _read_disk_tab_telemetry(target_id: str) -> tuple[list[dict], list[dict]]:
    if not target_id:
        return [], []
    raw = _read_json_file(_disk_telemetry_path(target_id), None)
    if not isinstance(raw, dict):
        return [], []
    ce = [x for x in (raw.get("consoleErrors") or []) if isinstance(x, dict)][-MAX_BRIDGE_TELEMETRY_ITEMS:]
    fr = [x for x in (raw.get("failedRequests") or []) if isinstance(x, dict)][-MAX_BRIDGE_TELEMETRY_ITEMS:]
    return ce, fr


_BENIGN_NET_ERROR_SUBSTRINGS = (
    "ERR_BLOCKED_BY_ORB",
    "ERR_ABORTED",
    "ERR_BLOCKED_BY_CLIENT",
)

_BENIGN_TELEMETRY_HOST_SUFFIXES = (
    "csp.withgoogle.com",
)


def _is_benign_network_failure(error_text: str, url: str = "") -> bool:
    """Filter non-actionable Chrome ORB / aborted / adblock subresource noise (#333)."""
    upper_err = (error_text or "").upper()
    if any(code in upper_err for code in _BENIGN_NET_ERROR_SUBSTRINGS):
        return True
    if url:
        try:
            host = (urllib.parse.urlparse(url).hostname or "").lower()
            if any(host == sfx or host.endswith(f".{sfx}") for sfx in _BENIGN_TELEMETRY_HOST_SUFFIXES):
                return True
        except Exception:
            pass
    return False


class ClearTabTelemetryRequest(BaseModel):
    target_id: str = ""


@router.post("/api/browser/telemetry/clear", dependencies=[Depends(verify_token), Depends(require_admin)])
async def clear_browser_tab_telemetry(req: ClearTabTelemetryRequest | None = None):
    """Clear live bridge and persisted disk console/network telemetry even when /ws/browser is detached (#333)."""
    body = req or ClearTabTelemetryRequest()
    raw_tid = (body.target_id or "").strip()
    if raw_tid and not TARGET_ID_RE.match(raw_tid):
        raise HTTPException(status_code=400, detail="Invalid target_id")

    removed_files = _delete_disk_tab_telemetry(raw_tid)
    cleared_bridges = 0
    for bridge in list(_ACTIVE_BROWSER_BRIDGES):
        if not raw_tid or bridge.target_id == raw_tid:
            await bridge.clear_telemetry()
            cleared_bridges += 1

    return {"cleared": True, "target_id": raw_tid, "removed_files": removed_files, "cleared_bridges": cleared_bridges}


@router.post("/api/browser/diagnostics/save", dependencies=[Depends(verify_token), Depends(require_admin)])
async def save_browser_diagnostic_markdown(req: SaveDiagnosticReportRequest):
    """Persist a console/network error log or DOM inspection markdown into 0600 shots/ for composer attachment (#331)."""
    md_text = (req.content_markdown or "").strip()
    if not md_text:
        raise HTTPException(status_code=400, detail="Empty diagnostic markdown")
    host_slug = urllib.parse.urlparse(req.url or "").netloc or "browser"
    prefix = re.sub(r"[^a-z0-9_-]", "", (req.kind or "errors").lower())[:20] or "errors"
    filename, full_path, num_bytes = _write_private_diagnostic_md(md_text, prefix, host_slug)
    return {
        "filename": filename,
        "path": full_path,
        "bytes": num_bytes,
        "size": _format_file_size(num_bytes),
    }


class UploadStagingRequest(BaseModel):
    filename: str
    data_base64: str


@router.post("/api/browser/upload-staging", dependencies=[Depends(verify_token), Depends(require_admin)])
async def stage_browser_upload_file(req: UploadStagingRequest):
    """Stage a client-selected file into 0600 browser-uploads/ for <input type=file> choosers (#330)."""
    base_name = os.path.basename((req.filename or "").strip())
    safe_stem = re.sub(r"[^a-zA-Z0-9._-]", "_", base_name).strip("._") or "upload.bin"
    raw_b64 = (req.data_base64 or "").strip()
    if "," in raw_b64 and raw_b64.lower().startswith("data:"):
        raw_b64 = raw_b64.split(",", 1)[1].strip()
    if not raw_b64:
        raise HTTPException(status_code=400, detail="Empty upload payload")

    try:
        file_bytes = base64.b64decode(raw_b64, validate=True)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid base64 upload payload")

    if len(file_bytes) > MAX_STAGED_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Upload exceeds 50 MB staging limit")

    out_name = f"{int(time.time() * 1000)}-{safe_stem[:80]}"
    out_dir = _get_uploads_dir()
    full_path = os.path.join(out_dir, out_name)
    fd = os.open(full_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, file_bytes)
    finally:
        os.close(fd)
    try:
        os.chmod(full_path, 0o600)
    except OSError:
        pass
    return {
        "filename": out_name,
        "original_name": base_name or safe_stem,
        "path": full_path,
        "bytes": len(file_bytes),
        "size": _format_file_size(len(file_bytes)),
    }


class BrowserScreenshotRequest(BaseModel):
    target_id: str = ""
    session: str = ""
    full_page: bool = False


class SaveShotImageRequest(BaseModel):
    image_base64: str
    label: str = "annotated"


def _write_private_shot_png(png_bytes: bytes, prefix: str, slug_raw: str) -> tuple[str, str, int, int]:
    width, height = _extract_png_dims(png_bytes)
    clean_slug = re.sub(r"[^a-zA-Z0-9._-]", "-", slug_raw or "shot").strip("-") or "shot"
    ts_ms = int(time.time() * 1000)
    filename = f"{prefix}-{clean_slug[:40]}-{ts_ms}.png"
    shots_dir = _get_shots_dir()
    full_path = os.path.join(shots_dir, filename)

    fd = os.open(full_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, png_bytes)
    finally:
        os.close(fd)
    try:
        os.chmod(full_path, 0o600)
    except OSError:
        pass
    return filename, full_path, width, height


@router.post("/api/browser/screenshot", dependencies=[Depends(verify_token), Depends(require_admin)])
async def capture_browser_screenshot(req: BrowserScreenshotRequest | None = None):
    """Capture a viewport or full-page PNG screenshot of the active/leased CDP tab into 0600 shots/ (#258, #273)."""
    body = req or BrowserScreenshotRequest()
    if body.target_id and not TARGET_ID_RE.match(body.target_id):
        raise HTTPException(status_code=400, detail="Invalid target_id")

    try:
        chosen_id, ws_url, chosen_meta = await _resolve_target_ws(body.target_id)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"CDP target unavailable: {exc}")

    try:
        async with websockets.connect(ws_url, max_size=32 * 1024 * 1024) as cdp_ws:
            shot_params: dict[str, Any] = {"format": "png"}
            if body.full_page:
                await cdp_ws.send(json.dumps({"id": 10, "method": "Page.getLayoutMetrics", "params": {}}))
                metrics_res: dict[str, Any] = {}
                while True:
                    raw_m = await asyncio.wait_for(cdp_ws.recv(), timeout=4.0)
                    parsed_m = json.loads(raw_m)
                    if parsed_m.get("id") == 10:
                        metrics_res = parsed_m.get("result") or {}
                        break
                content_box = metrics_res.get("cssContentSize") or metrics_res.get("contentSize") or {}
                cw = _clamp_viewport_dim(content_box.get("width"), 1280, low=320, high=2560)
                ch = _clamp_viewport_dim(content_box.get("height"), 1600, low=320, high=MAX_FULL_PAGE_HEIGHT)
                shot_params = {
                    "format": "png",
                    "captureBeyondViewport": True,
                    "clip": {"x": 0, "y": 0, "width": cw, "height": ch, "scale": 1},
                }

            await cdp_ws.send(json.dumps({"id": 1, "method": "Page.captureScreenshot", "params": shot_params}))
            png_b64 = ""
            while True:
                raw_msg = await asyncio.wait_for(cdp_ws.recv(), timeout=8.0)
                parsed = json.loads(raw_msg)
                if parsed.get("id") == 1:
                    if "error" in parsed:
                        raise RuntimeError(parsed["error"].get("message", "Screenshot failed"))
                    png_b64 = (parsed.get("result") or {}).get("data") or ""
                    break
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"CDP screenshot capture failed: {exc}")

    if not png_b64:
        raise HTTPException(status_code=502, detail="CDP returned empty screenshot payload")

    png_bytes = base64.b64decode(png_b64)
    raw_url = chosen_meta.get("url") or "about:blank"
    host_slug = urllib.parse.urlparse(raw_url).netloc or "page"
    filename, full_path, width, height = _write_private_shot_png(png_bytes, "screenshot", host_slug)

    return {
        "filename": filename,
        "path": full_path,
        "url": raw_url,
        "dims": f"{width}x{height}",
        "target_id": chosen_id,
        "full_page": bool(body.full_page),
    }


@router.post("/api/browser/screenshot/save", dependencies=[Depends(verify_token), Depends(require_admin)])
async def save_annotated_or_pasted_screenshot(req: SaveShotImageRequest):
    """Persist a canvas-annotated or clipboard-pasted PNG into 0600 ~/.cache/aim-connect/shots/ (#273)."""
    raw_b64 = (req.image_base64 or "").strip()
    if not raw_b64:
        raise HTTPException(status_code=400, detail="Missing image_base64 payload")
    if "," in raw_b64 and raw_b64.lower().startswith("data:"):
        header_part, b64_part = raw_b64.split(",", 1)
        if "image/png" not in header_part.lower():
            raise HTTPException(status_code=400, detail="Only image/png data URLs are supported")
        raw_b64 = b64_part.strip()

    try:
        png_bytes = base64.b64decode(raw_b64, validate=True)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid base64 image payload")

    if len(png_bytes) > MAX_SAVED_SHOT_BYTES:
        raise HTTPException(status_code=413, detail="Image exceeds 25 MB limit")
    if len(png_bytes) < 24 or png_bytes[:8] != b"\x89PNG\r\n\x1a\n":
        raise HTTPException(status_code=400, detail="Payload is not a valid PNG image")

    filename, full_path, width, height = _write_private_shot_png(
        png_bytes, "annotated", req.label or "shot"
    )
    return {
        "filename": filename,
        "path": full_path,
        "dims": f"{width}x{height}",
        "bytes": len(png_bytes),
    }


class BrowserSettingsUpdateRequest(BaseModel):
    download_dir: str | None = None
    default_new_tab_url: str | None = None
    mute_new_tabs: bool | None = None
    idle_shutdown_minutes: int | None = None
    screencast_quality: str | None = None
    auto_control_operator_tabs: bool | None = None


def _build_browser_settings_payload() -> dict:
    env_custom = (os.environ.get("AIM_BROWSER_DOWNLOAD_DIR") or "").strip()
    saved = _read_browser_settings()
    saved_dir = str(saved.get("download_dir") or "").strip()
    default_dir = os.path.join(HOME_DIR, "Downloads", "aim-browser")
    home_dl_dir = os.path.join(HOME_DIR, "Downloads")
    eff_dir, dl_warn = _resolve_downloads_dir_with_status()
    raw_quality = str(saved.get("screencast_quality") or "balanced").strip().lower()
    if raw_quality not in _SCREENCAST_QUALITY_PRESETS:
        raw_quality = "balanced"
    try:
        idle_mins = int(saved.get("idle_shutdown_minutes") or 0)
    except (TypeError, ValueError):
        idle_mins = 0
    if idle_mins < 0:
        idle_mins = 0
    default_url = str(saved.get("default_new_tab_url") or "about:blank").strip() or "about:blank"
    payload: dict[str, Any] = {
        "download_dir": saved_dir or default_dir,
        "effective_download_dir": eff_dir,
        "default_download_dir": default_dir,
        "home_downloads_dir": home_dl_dir,
        "env_override": bool(env_custom),
        "default_new_tab_url": default_url,
        "mute_new_tabs": bool(saved.get("mute_new_tabs", False)),
        "idle_shutdown_minutes": idle_mins,
        "screencast_quality": raw_quality,
        "auto_control_operator_tabs": saved.get("auto_control_operator_tabs", True) is not False,
    }
    if dl_warn:
        payload["warning"] = dl_warn
    return payload


@router.get("/api/browser/settings", dependencies=[Depends(verify_token), Depends(require_admin)])
async def get_browser_settings():
    """Return configured Co-Pilot browser settings (#399, #424)."""
    return _build_browser_settings_payload()


@router.put("/api/browser/settings", dependencies=[Depends(verify_token), Depends(require_admin)])
async def update_browser_settings(req: BrowserSettingsUpdateRequest):
    """Persist Co-Pilot browser settings and apply live to open CDP tabs (#399, #424)."""
    cur = _read_browser_settings()
    downloads_changed = False
    screencast_changed = False

    if req.download_dir is not None:
        raw = req.download_dir.strip()
        if not raw:
            cur.pop("download_dir", None)
        else:
            try:
                cur["download_dir"] = _validate_download_dir_candidate(raw)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
        downloads_changed = True

    if req.default_new_tab_url is not None:
        raw_url = req.default_new_tab_url.strip()
        if not raw_url:
            cur["default_new_tab_url"] = "about:blank"
        else:
            try:
                cur["default_new_tab_url"] = _normalize_nav_url(raw_url)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))

    if req.mute_new_tabs is not None:
        cur["mute_new_tabs"] = bool(req.mute_new_tabs)

    if req.idle_shutdown_minutes is not None:
        mins = int(req.idle_shutdown_minutes)
        if mins != 0 and (mins < 5 or mins > 240):
            raise HTTPException(status_code=400, detail="idle_shutdown_minutes must be 0 (Never) or between 5 and 240.")
        cur["idle_shutdown_minutes"] = mins

    if req.screencast_quality is not None:
        q = req.screencast_quality.strip().lower()
        if q not in _SCREENCAST_QUALITY_PRESETS:
            raise HTTPException(status_code=400, detail="screencast_quality must be 'saver', 'balanced', or 'hd'.")
        cur["screencast_quality"] = q
        screencast_changed = True

    if req.auto_control_operator_tabs is not None:
        cur["auto_control_operator_tabs"] = bool(req.auto_control_operator_tabs)

    _write_browser_settings(cur)

    for bridge in list(_ACTIVE_BROWSER_BRIDGES):
        try:
            if downloads_changed:
                await bridge._configure_downloads()
            if screencast_changed:
                await bridge._apply_metrics_and_screencast(bridge.viewport_width, bridge.viewport_height)
        except Exception:
            pass

    return _build_browser_settings_payload()


@router.get("/api/browser/downloads", dependencies=[Depends(verify_token), Depends(require_admin)])
async def list_browser_downloads():
    """List streaming (.crdownload) and completed files in ~/Downloads/aim-browser (#258, #398)."""
    dl_dir, dl_warn = _resolve_downloads_dir_with_status()
    items = []
    now = time.time()
    try:
        entries = list(os.scandir(dl_dir))
    except OSError:
        entries = []

    entries.sort(key=lambda e: e.stat().st_mtime if e.is_file() else 0, reverse=True)
    for entry in entries[:40]:
        if not entry.is_file() or entry.name.startswith("."):
            continue
        try:
            st = entry.stat()
        except OSError:
            continue
        is_streaming = entry.name.endswith(".crdownload")
        clean_name = entry.name[: -len(".crdownload")] if is_streaming else entry.name
        age_s = max(0, int(now - st.st_mtime))
        when_str = (
            "Streaming now"
            if is_streaming
            else ("Just now" if age_s < 60 else f"{age_s // 60}m ago" if age_s < 3600 else f"{age_s // 3600}h ago")
        )
        items.append(
            {
                "id": hashlib.sha1(entry.path.encode("utf-8")).hexdigest()[:12],
                "name": clean_name,
                "raw_name": entry.name,
                "path": entry.path,
                "size": _format_file_size(st.st_size),
                "bytes": st.st_size,
                "status": "streaming" if is_streaming else "done",
                "when": when_str,
            }
        )
    return {"dir": dl_dir, "downloads": items, **({"warning": dl_warn} if dl_warn else {})}


@router.get("/api/browser/downloads/{filename}", dependencies=[Depends(verify_token), Depends(require_admin)])
async def download_browser_artifact(filename: str):
    """Download a completed file from ~/Downloads/aim-browser with strict path-traversal guard (#258)."""
    safe_name = os.path.basename(filename or "")
    if not safe_name or safe_name != filename or ".." in filename or "/" in filename or "\\" in filename:
        raise HTTPException(status_code=400, detail="Invalid filename")
    dl_dir = _get_downloads_dir()
    target_path = os.path.abspath(os.path.join(dl_dir, safe_name))
    if os.path.dirname(target_path) != dl_dir or not os.path.isfile(target_path):
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(path=target_path, filename=safe_name)


_CDP_VK_BY_KEY: dict[str, int] = {
    "Backspace": 8,
    "Tab": 9,
    "Clear": 12,
    "Enter": 13,
    "Pause": 19,
    "Escape": 27,
    " ": 32,
    "PageUp": 33,
    "PageDown": 34,
    "End": 35,
    "Home": 36,
    "ArrowLeft": 37,
    "ArrowUp": 38,
    "ArrowRight": 39,
    "ArrowDown": 40,
    "Insert": 45,
    "Delete": 46,
    "ContextMenu": 93,
}

_CDP_VK_BY_CODE: dict[str, int] = {
    "Space": 32,
    **{f"Digit{d}": 48 + d for d in range(10)},
    **{f"Key{chr(65 + i)}": 65 + i for i in range(26)},
    **{f"Numpad{d}": 96 + d for d in range(10)},
    "NumpadMultiply": 106,
    "NumpadAdd": 107,
    "NumpadSubtract": 109,
    "NumpadDecimal": 110,
    "NumpadDivide": 111,
    "NumpadEnter": 13,
    "NumpadEqual": 187,
    "Semicolon": 186,
    "Equal": 187,
    "Comma": 188,
    "Minus": 189,
    "Period": 190,
    "Slash": 191,
    "Backquote": 192,
    "BracketLeft": 219,
    "Backslash": 220,
    "BracketRight": 221,
    "Quote": 222,
    "IntlBackslash": 226,
}

_CDP_VK_BY_CHAR: dict[str, int] = {
    "!": 49,
    "@": 50,
    "#": 51,
    "$": 52,
    "%": 53,
    "^": 54,
    "&": 55,
    "*": 56,
    "(": 57,
    ")": 48,
    ";": 186,
    ":": 186,
    "=": 187,
    "+": 187,
    ",": 188,
    "<": 188,
    "-": 189,
    "_": 189,
    ".": 190,
    ">": 190,
    "/": 191,
    "?": 191,
    "`": 192,
    "~": 192,
    "[": 219,
    "{": 219,
    "\\": 220,
    "|": 220,
    "]": 221,
    "}": 221,
    "'": 222,
    '"': 222,
}


def _normalize_cdp_key_params(msg: dict[str, Any]) -> dict[str, Any]:
    """Normalize WebSocket key payloads so punctuation ASCII codes never alias VK_DELETE/VK_HOME (#278)."""
    key = str(msg.get("key") or "")
    code = str(msg.get("code") or "")
    params: dict[str, Any] = {
        "type": msg.get("eventType", "keyDown"),
        "key": key,
        "code": code,
        "modifiers": int(msg.get("modifiers", 0)),
    }
    text = msg.get("text")
    if text:
        params["text"] = str(text)
        params["unmodifiedText"] = str(msg.get("unmodifiedText") or text)

    raw_vk = int(msg.get("windowsVirtualKeyCode") or 0)
    if key in _CDP_VK_BY_KEY:
        vk = _CDP_VK_BY_KEY[key]
    elif len(key) == 1 and not ("0" <= key <= "9" or "A" <= key.upper() <= "Z" or key == " "):
        if code in _CDP_VK_BY_CODE:
            vk = _CDP_VK_BY_CODE[code]
        elif key in _CDP_VK_BY_CHAR:
            vk = _CDP_VK_BY_CHAR[key]
        elif raw_vk == ord(key.upper()):
            vk = 0
        else:
            vk = raw_vk
    elif raw_vk > 0:
        vk = raw_vk
    elif code in _CDP_VK_BY_CODE:
        vk = _CDP_VK_BY_CODE[code]
    elif len(key) == 1 and ("0" <= key <= "9" or "A" <= key.upper() <= "Z"):
        vk = ord(key.upper())
    else:
        vk = 0

    if vk > 0:
        params["windowsVirtualKeyCode"] = vk
        params["nativeVirtualKeyCode"] = vk
    return params


class _CdpPageBridge:
    """Thin async CDP WebSocket session streaming Page.startScreencast & forwarding input."""

    def __init__(
        self,
        ws_url: str,
        target_id: str,
        client_ws: WebSocket,
        viewport_width: int = 1280,
        viewport_height: int = 900,
    ):
        self.ws_url = ws_url
        self.target_id = target_id
        self.client_ws = client_ws
        self.viewport_width = _clamp_viewport_dim(viewport_width, 1280)
        self.viewport_height = _clamp_viewport_dim(viewport_height, 900, low=200, high=2160)
        self.cdp_ws: Any = None
        self._msg_id = 0
        self._pending: dict[int, asyncio.Future] = {}
        self._reader_task: asyncio.Task | None = None
        self._initial_frame_task: asyncio.Task | None = None
        self._frames_sent = 0
        self._closed = False
        init_ce, init_fr = _read_disk_tab_telemetry(target_id)
        self._console_errors: list[dict] = list(init_ce)
        self._failed_requests: list[dict] = list(init_fr)
        self._req_meta: dict[str, dict] = {}
        self._downloads: dict[str, dict] = {}
        self._dl_progress_ts: dict[str, float] = {}

    async def _push_telemetry(self) -> None:
        if self._closed:
            return
        try:
            await self.client_ws.send_text(
                json.dumps(
                    {
                        "type": "tab_telemetry",
                        "target_id": self.target_id,
                        "console_errors": self._console_errors[-MAX_BRIDGE_TELEMETRY_ITEMS:],
                        "failed_requests": self._failed_requests[-MAX_BRIDGE_TELEMETRY_ITEMS:],
                    }
                )
            )
        except Exception:
            pass

    async def clear_telemetry(self) -> None:
        self._console_errors.clear()
        self._failed_requests.clear()
        try:
            tpath = _disk_telemetry_path(self.target_id)
            if os.path.exists(tpath):
                os.unlink(tpath)
        except OSError:
            pass
        await self._push_telemetry()

    async def _configure_downloads(self) -> None:
        dl_dir, dl_warn = _resolve_downloads_dir_with_status()
        dl_params = {"behavior": "allow", "downloadPath": dl_dir, "eventsEnabled": True}
        try:
            await self.send_cmd("Browser.setDownloadBehavior", dl_params, timeout=1.5)
        except Exception:
            pass
        try:
            await self.send_cmd("Page.setDownloadBehavior", dl_params, timeout=1.5)
        except Exception as exc:
            logger.warning(f"Page.setDownloadBehavior failed on {self.target_id}: {exc}")
        if dl_warn and not self._closed:
            try:
                await self.client_ws.send_text(
                    json.dumps(
                        {
                            "type": "download_event",
                            "target_id": self.target_id,
                            "guid": "",
                            "state": "canceled",
                            "filename": "downloadPath",
                            "received_bytes": 0,
                            "total_bytes": 0,
                            "interrupt_reason": dl_warn,
                        }
                    )
                )
            except Exception:
                pass

    async def _handle_cdp_download_event(self, method: str, params: dict) -> None:
        if self._closed:
            return
        guid = str(params.get("guid") or "")
        if method in ("Page.downloadWillBegin", "Browser.downloadWillBegin"):
            filename = str(params.get("suggestedFilename") or "download").strip() or "download"
            if guid:
                self._downloads[guid] = {
                    "filename": filename,
                    "url": str(params.get("url") or "")[:240],
                }
                if len(self._downloads) > 64:
                    self._downloads.pop(next(iter(self._downloads)), None)
                self._dl_progress_ts[guid] = time.monotonic()
            payload = {
                "type": "download_event",
                "target_id": self.target_id,
                "guid": guid,
                "state": "inProgress",
                "filename": filename,
                "received_bytes": 0,
                "total_bytes": 0,
                "interrupt_reason": "",
            }
            try:
                await self.client_ws.send_text(json.dumps(payload))
            except Exception:
                pass
            return

        if method in ("Page.downloadProgress", "Browser.downloadProgress"):
            state = str(params.get("state") or "inProgress")
            now_m = time.monotonic()
            if state == "inProgress" and guid:
                last_ts = self._dl_progress_ts.get(guid, 0.0)
                if now_m - last_ts < 0.5:
                    return
                self._dl_progress_ts[guid] = now_m
            meta = self._downloads.get(guid) or {}
            filename = str(params.get("suggestedFilename") or meta.get("filename") or "download").strip() or "download"
            received = int(params.get("receivedBytes") or 0)
            total = int(params.get("totalBytes") or 0)
            interrupt_reason = str(params.get("interruptReason") or "").strip()
            if state in ("completed", "canceled") and guid:
                self._dl_progress_ts.pop(guid, None)
            payload = {
                "type": "download_event",
                "target_id": self.target_id,
                "guid": guid,
                "state": state,
                "filename": filename,
                "received_bytes": received,
                "total_bytes": total,
                "interrupt_reason": interrupt_reason,
            }
            try:
                await self.client_ws.send_text(json.dumps(payload))
            except Exception:
                pass

    async def connect_and_start(self) -> None:
        self.cdp_ws = await websockets.connect(self.ws_url, max_size=16 * 1024 * 1024)
        _ACTIVE_BROWSER_BRIDGES.add(self)
        self._reader_task = asyncio.create_task(self._reader_loop())
        await self.send_cmd("Page.enable")
        try:
            await self.send_cmd("Runtime.enable", {}, timeout=1.5)
        except Exception:
            pass
        try:
            await self.send_cmd("Network.enable", {}, timeout=1.5)
        except Exception:
            pass
        if self._console_errors or self._failed_requests:
            await self._push_telemetry()
        try:
            await self.send_cmd("DOM.enable", {}, timeout=1.5)
        except Exception:
            pass
        try:
            await self.send_cmd("Page.setInterceptFileChooserDialog", {"enabled": True}, timeout=1.5)
        except Exception:
            pass
        await self._configure_downloads()
        try:
            win = await self.send_cmd("Browser.getWindowForTarget", {}, timeout=1.5)
            wid = win.get("windowId")
            wstate = (win.get("bounds") or {}).get("windowState")
            if wid is not None and wstate == "minimized":
                await self.send_cmd(
                    "Browser.setWindowBounds",
                    {"windowId": wid, "bounds": {"windowState": "normal"}},
                    timeout=1.5,
                )
        except Exception:
            pass
        try:
            await self.send_cmd("Page.bringToFront", {}, timeout=2.0)
        except Exception:
            pass
        await self._apply_metrics_and_screencast(self.viewport_width, self.viewport_height)

    async def _apply_metrics_and_screencast(self, width: int, height: int) -> None:
        self.viewport_width = _clamp_viewport_dim(width, self.viewport_width)
        self.viewport_height = _clamp_viewport_dim(height, self.viewport_height, low=200, high=2160)
        await self.send_cmd(
            "Emulation.setDeviceMetricsOverride",
            {
                "width": self.viewport_width,
                "height": self.viewport_height,
                "deviceScaleFactor": 1,
                "mobile": False,
            },
        )
        sc_params = _resolve_screencast_quality_params()
        await self.send_cmd(
            "Page.startScreencast",
            {
                "format": "jpeg",
                "quality": sc_params["quality"],
                "maxWidth": self.viewport_width,
                "maxHeight": self.viewport_height,
                "everyNthFrame": sc_params["everyNthFrame"],
            },
        )
        if self._initial_frame_task and not self._initial_frame_task.done():
            self._initial_frame_task.cancel()
        self._initial_frame_task = asyncio.create_task(self._ensure_initial_frame())

    async def _ensure_initial_frame(self) -> None:
        """Guarantee an initial painted JPEG frame even when a static/cached tab emits zero compositor damage (#382)."""
        try:
            await asyncio.sleep(0.18)
            if self._closed or self._frames_sent > 0:
                return
            cap = await self.send_cmd(
                "Page.captureScreenshot",
                {"format": "jpeg", "quality": 70},
                timeout=2.0,
            )
            b64 = str((cap or {}).get("data") or "").strip()
            if b64 and not self._closed and self._frames_sent == 0:
                self._frames_sent += 1
                await self.client_ws.send_text(
                    json.dumps(
                        {
                            "type": "frame",
                            "target_id": self.target_id,
                            "data": b64,
                            "metadata": {
                                "deviceWidth": self.viewport_width,
                                "deviceHeight": self.viewport_height,
                                "pageScaleFactor": 1,
                            },
                        }
                    )
                )
        except BaseException:
            pass

    async def resize_viewport(self, width: int, height: int) -> None:
        w = _clamp_viewport_dim(width, self.viewport_width)
        h = _clamp_viewport_dim(height, self.viewport_height, low=200, high=2160)
        if w == self.viewport_width and h == self.viewport_height:
            return
        try:
            await self.send_cmd("Page.stopScreencast", {})
        except Exception:
            pass
        await self._apply_metrics_and_screencast(w, h)

    async def send_cmd(self, method: str, params: dict | None = None, timeout: float = 5.0) -> dict:
        if not self.cdp_ws or self._closed:
            raise RuntimeError("CDP connection not open")
        self._msg_id += 1
        cid = self._msg_id
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[cid] = fut
        await self.cdp_ws.send(json.dumps({"id": cid, "method": method, "params": params or {}}))
        try:
            return await asyncio.wait_for(fut, timeout=timeout)
        finally:
            self._pending.pop(cid, None)

    async def _reader_loop(self) -> None:
        try:
            async for raw in self.cdp_ws:
                msg = json.loads(raw)
                if "id" in msg:
                    fut = self._pending.get(msg["id"])
                    if fut and not fut.done():
                        if "error" in msg:
                            fut.set_exception(RuntimeError(msg["error"].get("message", "CDP error")))
                        else:
                            fut.set_result(msg.get("result") or {})
                    continue

                method = msg.get("method")
                params = msg.get("params") or {}
                if method == "Page.screencastFrame":
                    self._frames_sent += 1
                    session_id = params.get("sessionId")
                    if session_id is not None and not self._closed:
                        try:
                            self._msg_id += 1
                            await self.cdp_ws.send(
                                json.dumps(
                                    {
                                        "id": self._msg_id,
                                        "method": "Page.screencastFrameAck",
                                        "params": {"sessionId": session_id},
                                    }
                                )
                            )
                        except Exception:
                            pass
                    await self.client_ws.send_text(
                        json.dumps(
                            {
                                "type": "frame",
                                "target_id": self.target_id,
                                "data": params.get("data", ""),
                                "metadata": params.get("metadata") or {},
                            }
                        )
                    )
                elif method == "Page.frameNavigated":
                    frame = params.get("frame") or {}
                    if not frame.get("parentId"):
                        await self.client_ws.send_text(
                            json.dumps(
                                {
                                    "type": "navigated",
                                    "target_id": self.target_id,
                                    "url": frame.get("url", ""),
                                }
                            )
                        )
                elif method == "Page.javascriptDialogOpening":
                    await self.client_ws.send_text(
                        json.dumps(
                            {
                                "type": "js_dialog",
                                "target_id": self.target_id,
                                "dialog": {
                                    "dialogType": str(params.get("type") or "alert"),
                                    "message": str(params.get("message") or "")[:500],
                                    "defaultPrompt": str(params.get("defaultPrompt") or "")[:240],
                                },
                            }
                        )
                    )
                elif method == "Page.javascriptDialogClosed":
                    await self.client_ws.send_text(
                        json.dumps({"type": "js_dialog_closed", "target_id": self.target_id})
                    )
                elif method == "Page.fileChooserOpened":
                    await self.client_ws.send_text(
                        json.dumps(
                            {
                                "type": "file_chooser",
                                "target_id": self.target_id,
                                "mode": str(params.get("mode") or "selectSingle"),
                                "backend_node_id": params.get("backendNodeId"),
                            }
                        )
                    )
                elif method in (
                    "Page.downloadWillBegin",
                    "Browser.downloadWillBegin",
                    "Page.downloadProgress",
                    "Browser.downloadProgress",
                ):
                    await self._handle_cdp_download_event(method, params)
                elif method == "Runtime.consoleAPICalled":
                    if params.get("type") == "error":
                        parts = [
                            str(a.get("value") if a.get("value") is not None else a.get("description") or "")
                            for a in (params.get("args") or [])
                            if isinstance(a, dict)
                        ]
                        txt = " ".join(p for p in parts if p).strip()[:320]
                        if txt:
                            self._console_errors.append(
                                {"ts": int(time.time() * 1000), "source": "console.error", "text": txt}
                            )
                            self._console_errors = self._console_errors[-MAX_BRIDGE_TELEMETRY_ITEMS:]
                            await self._push_telemetry()
                elif method == "Runtime.exceptionThrown":
                    details = params.get("exceptionDetails") or {}
                    exc_obj = details.get("exception") if isinstance(details.get("exception"), dict) else {}
                    txt = str(exc_obj.get("description") or details.get("text") or "Uncaught exception").strip()[:320]
                    self._console_errors.append(
                        {
                            "ts": int(time.time() * 1000),
                            "source": "exception",
                            "text": txt,
                            "url": str(details.get("url") or "")[:200],
                        }
                    )
                    self._console_errors = self._console_errors[-MAX_BRIDGE_TELEMETRY_ITEMS:]
                    await self._push_telemetry()
                elif method == "Network.requestWillBeSent":
                    req_id = params.get("requestId")
                    req_obj = params.get("request") if isinstance(params.get("request"), dict) else {}
                    if req_id and req_obj:
                        self._req_meta[str(req_id)] = {
                            "method": str(req_obj.get("method") or "GET"),
                            "url": str(req_obj.get("url") or ""),
                        }
                        if len(self._req_meta) > 200:
                            oldest = next(iter(self._req_meta))
                            self._req_meta.pop(oldest, None)
                elif method == "Network.responseReceived":
                    resp = params.get("response") if isinstance(params.get("response"), dict) else {}
                    status_code = int(resp.get("status") or 0)
                    if status_code >= 400:
                        meta = self._req_meta.get(str(params.get("requestId") or ""), {})
                        self._failed_requests.append(
                            {
                                "ts": int(time.time() * 1000),
                                "method": meta.get("method", "GET"),
                                "url": str(resp.get("url") or meta.get("url") or "")[:240],
                                "status": status_code,
                                "statusText": str(resp.get("statusText") or "")[:80],
                            }
                        )
                        self._failed_requests = self._failed_requests[-MAX_BRIDGE_TELEMETRY_ITEMS:]
                        await self._push_telemetry()
                elif method == "Network.loadingFailed":
                    if not params.get("canceled"):
                        meta = self._req_meta.get(str(params.get("requestId") or ""), {})
                        req_url = str(meta.get("url") or "")[:240]
                        err_txt = str(params.get("errorText") or "Network loading failed")[:120]
                        if not _is_benign_network_failure(err_txt, req_url):
                            self._failed_requests.append(
                                {
                                    "ts": int(time.time() * 1000),
                                    "method": meta.get("method", "GET"),
                                    "url": req_url,
                                    "status": 0,
                                    "errorText": err_txt,
                                }
                            )
                            self._failed_requests = self._failed_requests[-MAX_BRIDGE_TELEMETRY_ITEMS:]
                            await self._push_telemetry()
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            if not self._closed:
                try:
                    await self.client_ws.send_text(
                        json.dumps({"type": "error", "message": f"CDP target disconnected: {exc}"})
                    )
                except Exception:
                    pass

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        _ACTIVE_BROWSER_BRIDGES.discard(self)
        try:
            if self.cdp_ws:
                self._msg_id += 1
                await asyncio.wait_for(
                    self.cdp_ws.send(
                        json.dumps({"id": self._msg_id, "method": "Page.stopScreencast", "params": {}})
                    ),
                    timeout=0.5,
                )
        except Exception:
            pass
        if self._initial_frame_task:
            self._initial_frame_task.cancel()
            try:
                await self._initial_frame_task
            except BaseException:
                pass
        if self._reader_task:
            self._reader_task.cancel()
            try:
                await self._reader_task
            except BaseException:
                pass
        if self.cdp_ws:
            try:
                await self.cdp_ws.close()
            except Exception:
                pass
        for fut in self._pending.values():
            if not fut.done():
                fut.cancel()
        self._pending.clear()


async def _resolve_target_ws(target_id: str = "") -> tuple[str, str, dict]:
    port = _get_cdp_port()
    targets = await _cdp_http_json("/json/list", timeout=2.0)
    tabs = _merge_tabs_with_leases(targets if isinstance(targets, list) else [])
    chosen = None
    if target_id:
        chosen = next((t for t in tabs if t["id"] == target_id), None)
    if chosen is None and tabs:
        chosen = tabs[0]
    if chosen is None:
        created = await _cdp_open_tab("about:blank", background=False)
        chosen = {
            "id": created.get("id", ""),
            "title": created.get("title") or "(untitled)",
            "url": created.get("url") or "about:blank",
            "lease": "",
            "actor": "",
            "webSocketDebuggerUrl": created.get("webSocketDebuggerUrl", ""),
        }
    ws_url = _validate_cdp_ws_url(chosen.get("webSocketDebuggerUrl", ""), port)
    return chosen["id"], ws_url, chosen


@router.websocket("/ws/browser")
async def browser_viewport_ws(websocket: WebSocket):
    """Operator-3FA-only live CDP Page.startScreencast & Co-Pilot input bridge (#240, #354)."""
    import main as _main

    if not _main.is_secure_transport(websocket):
        await websocket.close(code=1008, reason="HTTPS/WSS required")
        return
    if not _main.is_allowed_ws_origin(websocket, allow_hosted_rp=False):
        await websocket.close(code=1008, reason="Origin not allowed")
        return
    client_ip = _main.resolve_client_ip(websocket)
    if not _main.is_ip_allowed(client_ip):
        await websocket.close(code=1008, reason="IP not allowed")
        return
    if _main.check_auth_lockout(client_ip):
        await websocket.close(code=1008, reason="Too many attempts. Try again later.")
        return

    await websocket.accept()
    bridge: _CdpPageBridge | None = None
    hud_task: asyncio.Task | None = None

    try:
        raw_auth = await asyncio.wait_for(websocket.receive_text(), timeout=10.0)
        auth_msg = json.loads(raw_auth)
        token = (auth_msg.get("token") or "").strip()
        is_stale_hex_token = bool(re.fullmatch(r"[0-9a-f]{64}", token or ""))
        if auth_msg.get("type") != "auth" or not is_token_valid(token):
            if not is_stale_hex_token:
                _main.record_auth_failure(client_ip)
            await websocket.close(code=1008)
            return
        role, _ = _get_user_from_token(token)
        if role != "admin":
            await websocket.close(code=1008)
            return
        _main.reset_auth_failures(client_ip)
        _touch_browser_activity()

        requested_target = (auth_msg.get("target_id") or "").strip()
        vp_width = _clamp_viewport_dim(auth_msg.get("width"), 1280)
        vp_height = _clamp_viewport_dim(auth_msg.get("height"), 900, low=200, high=2160)
        try:
            tid, ws_url, meta = await _resolve_target_ws(requested_target)
            bridge = _CdpPageBridge(
                ws_url=ws_url,
                target_id=tid,
                client_ws=websocket,
                viewport_width=vp_width,
                viewport_height=vp_height,
            )
            await bridge.connect_and_start()
            await websocket.send_text(
                json.dumps(
                    {
                        "type": "ready",
                        "target_id": tid,
                        "title": meta.get("title", ""),
                        "url": meta.get("url", ""),
                        "lease": meta.get("lease", ""),
                        "actor": meta.get("actor", ""),
                        "session": meta.get("session", ""),
                    }
                )
            )
        except Exception as exc:
            await websocket.send_text(
                json.dumps({"type": "daemon_offline", "message": f"CDP daemon not ready: {exc}"})
            )

        async def _hud_watcher() -> None:
            last_seq = -1
            hud_path = os.path.join(_get_state_dir(), "hud.json")
            leases_path = os.path.join(_get_state_dir(), "leases.json")
            last_mtime = 0.0
            last_leases_mtime = 0.0
            try:
                last_leases_mtime = os.stat(leases_path).st_mtime
            except OSError:
                last_leases_mtime = 0.0
            while True:
                await asyncio.sleep(0.15)
                if not is_token_valid(token):
                    try:
                        await websocket.close(code=1008)
                    except Exception:
                        pass
                    return
                try:
                    lst = os.stat(leases_path)
                    if lst.st_mtime > last_leases_mtime:
                        last_leases_mtime = lst.st_mtime
                        await websocket.send_text(json.dumps({"type": "leases_updated"}))
                except FileNotFoundError:
                    if last_leases_mtime > 0.0:
                        last_leases_mtime = 0.0
                        await websocket.send_text(json.dumps({"type": "leases_updated"}))
                except Exception:
                    pass
                try:
                    st = os.stat(hud_path)
                    if st.st_mtime <= last_mtime:
                        continue
                    last_mtime = st.st_mtime
                    active_tid = bridge.target_id if bridge and not bridge._closed else ""
                    hud = _read_hud(target_id=active_tid)
                    if hud:
                        by_target = hud.get("byTarget") if isinstance(hud.get("byTarget"), dict) else {}
                        max_seq = max(
                            [int(hud.get("seq", 0))]
                            + [int(v.get("seq", 0)) for v in by_target.values() if isinstance(v, dict)]
                        )
                        if max_seq != last_seq:
                            last_seq = max_seq
                            await websocket.send_text(json.dumps({"type": "hud", "hud": hud}))
                except FileNotFoundError:
                    continue
                except Exception:
                    continue

        hud_task = asyncio.create_task(_hud_watcher())

        while True:
            raw = await websocket.receive_text()
            if not is_token_valid(token):
                await websocket.close(code=1008)
                return

            msg = json.loads(raw)
            mtype = msg.get("type")

            if mtype == "ping":
                await websocket.send_text(json.dumps({"type": "pong"}))
                continue

            if mtype == "resize_viewport":
                vp_width = _clamp_viewport_dim(msg.get("width"), vp_width)
                vp_height = _clamp_viewport_dim(msg.get("height"), vp_height, low=200, high=2160)
                if bridge and not bridge._closed:
                    await bridge.resize_viewport(vp_width, vp_height)
                continue

            # Active Operator interaction slides 4h session TTL (#247)
            touch_api_token(token)

            if mtype == "switch_target":
                next_tid = (msg.get("target_id") or "").strip()
                vp_width = _clamp_viewport_dim(msg.get("width"), vp_width)
                vp_height = _clamp_viewport_dim(msg.get("height"), vp_height, low=200, high=2160)
                if bridge:
                    await bridge.close()
                    bridge = None
                tid, ws_url, meta = await _resolve_target_ws(next_tid)
                bridge = _CdpPageBridge(
                    ws_url=ws_url,
                    target_id=tid,
                    client_ws=websocket,
                    viewport_width=vp_width,
                    viewport_height=vp_height,
                )
                await bridge.connect_and_start()
                await websocket.send_text(
                    json.dumps(
                        {
                            "type": "ready",
                            "target_id": tid,
                            "title": meta.get("title", ""),
                            "url": meta.get("url", ""),
                            "lease": meta.get("lease", ""),
                            "actor": meta.get("actor", ""),
                            "session": meta.get("session", ""),
                        }
                    )
                )
                continue

            if not bridge:
                await websocket.send_text(json.dumps({"type": "error", "message": "No active CDP target attached"}))
                continue

            if mtype == "navigate":
                nav_url = _normalize_nav_url(msg.get("url") or "")
                await bridge.send_cmd("Page.navigate", {"url": nav_url})
            elif mtype == "reload":
                await bridge.send_cmd("Page.reload", {})
            elif mtype in ("back", "forward"):
                hist = await bridge.send_cmd("Page.getNavigationHistory", {})
                idx = int(hist.get("currentIndex", 0))
                entries = hist.get("entries") or []
                next_idx = idx - 1 if mtype == "back" else idx + 1
                if 0 <= next_idx < len(entries):
                    await bridge.send_cmd("Page.navigateToHistoryEntry", {"entryId": entries[next_idx]["id"]})
            elif mtype == "mouse":
                await bridge.send_cmd(
                    "Input.dispatchMouseEvent",
                    {
                        "type": msg.get("eventType", "mousePressed"),
                        "x": float(msg.get("x", 0)),
                        "y": float(msg.get("y", 0)),
                        "button": msg.get("button", "left"),
                        "clickCount": int(msg.get("clickCount", 1)),
                        "modifiers": int(msg.get("modifiers", 0)),
                    },
                )
            elif mtype == "wheel":
                await bridge.send_cmd(
                    "Input.dispatchMouseEvent",
                    {
                        "type": "mouseWheel",
                        "x": float(msg.get("x", 0)),
                        "y": float(msg.get("y", 0)),
                        "deltaX": float(msg.get("deltaX", 0)),
                        "deltaY": float(msg.get("deltaY", 0)),
                    },
                )
            elif mtype == "key":
                await bridge.send_cmd("Input.dispatchKeyEvent", _normalize_cdp_key_params(msg))
            elif mtype == "insert_text":
                text = str(msg.get("text") or "")
                if text:
                    if msg.get("x") is not None and msg.get("y") is not None:
                        px = float(msg.get("x", 0))
                        py = float(msg.get("y", 0))
                        focus_js = f"""(() => {{
                          const raw = document.elementFromPoint({px}, {py});
                          if (!raw) return {{ focused: false }};
                          const target = raw.closest('input, textarea, [contenteditable=""], [contenteditable="true"], [contenteditable="plaintext-only"]') || raw;
                          const tag = (target.tagName || '').toLowerCase();
                          const tType = (target.type || '').toLowerCase();
                          const nonTextTypes = new Set(['checkbox', 'radio', 'button', 'submit', 'reset', 'file', 'image', 'range', 'color']);
                          const editable = target.isContentEditable || tag === 'textarea' || (tag === 'input' && !nonTextTypes.has(tType));
                          if (editable && document.activeElement !== target && typeof target.focus === 'function') {{
                            target.focus({{ preventScroll: true }});
                            return {{ focused: true }};
                          }}
                          return {{ focused: document.activeElement === target }};
                        }})()"""
                        try:
                            await bridge.send_cmd(
                                "Runtime.evaluate",
                                {"expression": focus_js, "returnByValue": True},
                                timeout=1.5,
                            )
                        except Exception:
                            pass
                    await bridge.send_cmd("Input.insertText", {"text": text})
            elif mtype == "context_probe":
                px = float(msg.get("x", 0))
                py = float(msg.get("y", 0))
                req_id = str(msg.get("request_id") or "")
                probe_js = f"""(() => {{
                  const raw = document.elementFromPoint({px}, {py});
                  const selStr = window.getSelection ? String(window.getSelection()) : '';
                  const act = document.activeElement;
                  const actSel = Boolean(
                    act && typeof act.value === 'string' && typeof act.selectionStart === 'number' &&
                    typeof act.selectionEnd === 'number' && act.selectionEnd > act.selectionStart
                  );
                  let isEditable = false;
                  let linkHref = '';
                  let imageSrc = '';
                  if (raw) {{
                    const ed = raw.closest('input, textarea, [contenteditable=""], [contenteditable="true"], [contenteditable="plaintext-only"]');
                    if (ed) {{
                      const tag = (ed.tagName || '').toLowerCase();
                      const tType = (ed.type || '').toLowerCase();
                      const nonText = new Set(['checkbox', 'radio', 'button', 'submit', 'reset', 'file', 'image', 'range', 'color']);
                      isEditable = ed.isContentEditable || tag === 'textarea' || (tag === 'input' && !nonText.has(tType));
                    }}
                    const anchor = raw.closest('a[href]');
                    if (anchor && /^https?:\\/\\//i.test(anchor.href || '')) {{
                      linkHref = String(anchor.href || '');
                    }}
                    const img = raw.tagName === 'IMG' ? raw : raw.closest('img');
                    const candSrc = img ? (img.currentSrc || img.src || '') : '';
                    if (/^https?:\\/\\//i.test(candSrc)) {{
                      imageSrc = String(candSrc);
                    }}
                  }}
                  return {{
                    isEditable,
                    hasSelection: Boolean(selStr.length > 0 || actSel),
                    linkHref: linkHref.slice(0, 2000),
                    imageSrc: imageSrc.slice(0, 2000),
                  }};
                }})()"""
                probe_val: dict[str, Any] = {}
                try:
                    eval_res = await bridge.send_cmd(
                        "Runtime.evaluate",
                        {"expression": probe_js, "returnByValue": True},
                        timeout=1.5,
                    )
                    raw_val = (eval_res.get("result") or {}).get("value")
                    if isinstance(raw_val, dict):
                        probe_val = raw_val
                except Exception:
                    probe_val = {}
                await websocket.send_text(
                    json.dumps(
                        {
                            "type": "context_probe_result",
                            "target_id": bridge.target_id,
                            "request_id": req_id,
                            "x": px,
                            "y": py,
                            "is_editable": bool(probe_val.get("isEditable")),
                            "has_selection": bool(probe_val.get("hasSelection")),
                            "link_href": str(probe_val.get("linkHref") or ""),
                            "image_src": str(probe_val.get("imageSrc") or ""),
                        }
                    )
                )
            elif mtype == "handle_dialog":
                dlg_params: dict[str, Any] = {"accept": bool(msg.get("accept", True))}
                if "promptText" in msg and msg.get("promptText") is not None:
                    dlg_params["promptText"] = str(msg["promptText"])
                try:
                    await bridge.send_cmd("Page.handleJavaScriptDialog", dlg_params)
                except Exception as exc:
                    await websocket.send_text(json.dumps({"type": "error", "message": f"Dialog handle failed: {exc}"}))
                await websocket.send_text(json.dumps({"type": "js_dialog_closed", "target_id": bridge.target_id}))
            elif mtype == "set_file_chooser":
                backend_node_id = int(msg.get("backend_node_id") or 0)
                raw_files = msg.get("files") if isinstance(msg.get("files"), list) else []
                try:
                    valid_files = [_validate_allowed_chooser_file(str(p)) for p in raw_files[:20]]
                    if backend_node_id <= 0 or not valid_files:
                        raise ValueError("Missing backend_node_id or valid staged file paths")
                    await bridge.send_cmd(
                        "DOM.setFileInputFiles",
                        {"files": valid_files, "backendNodeId": backend_node_id},
                    )
                    await websocket.send_text(
                        json.dumps(
                            {
                                "type": "file_chooser_resolved",
                                "target_id": bridge.target_id,
                                "count": len(valid_files),
                            }
                        )
                    )
                except Exception as exc:
                    await websocket.send_text(json.dumps({"type": "error", "message": f"File upload failed: {exc}"}))
            elif mtype == "copy_selection":
                try:
                    eval_res = await bridge.send_cmd(
                        "Runtime.evaluate",
                        {
                            "expression": (
                                "(() => {"
                                " const s = window.getSelection ? String(window.getSelection()) : '';"
                                " if (s) return s;"
                                " const el = document.activeElement;"
                                " if (el && typeof el.value === 'string' && typeof el.selectionStart === 'number') {"
                                "   return el.value.slice(el.selectionStart, el.selectionEnd || el.selectionStart);"
                                " }"
                                " return '';"
                                "})()"
                            ),
                            "returnByValue": True,
                        },
                        timeout=2.5,
                    )
                    copied = str(((eval_res.get("result") or {}).get("value")) or "")
                    await websocket.send_text(
                        json.dumps({"type": "clipboard_copied", "target_id": bridge.target_id, "text": copied})
                    )
                except Exception:
                    await websocket.send_text(
                        json.dumps({"type": "clipboard_copied", "target_id": bridge.target_id, "text": ""})
                    )
            elif mtype == "clear_telemetry":
                await bridge.clear_telemetry()
            elif mtype == "inspect_element":
                px = float(msg.get("x", 0))
                py = float(msg.get("y", 0))
                inspect_js = f"""(() => {{
                  const el = document.elementFromPoint({px}, {py});
                  if (!el) return null;
                  const buildSelector = (node) => {{
                    if (node.id) return `${{node.tagName.toLowerCase()}}#${{CSS.escape ? CSS.escape(node.id) : node.id}}`;
                    const parts = [];
                    let cur = node;
                    for (let d = 0; d < 4 && cur && cur.nodeType === 1 && cur !== document.body; d++) {{
                      let seg = cur.tagName.toLowerCase();
                      if (cur.id) {{
                        seg += `#${{CSS.escape ? CSS.escape(cur.id) : cur.id}}`;
                        parts.unshift(seg);
                        break;
                      }}
                      const cls = Array.from(cur.classList || []).slice(0, 2).join('.');
                      if (cls) seg += `.${{cls}}`;
                      parts.unshift(seg);
                      cur = cur.parentElement;
                    }}
                    return parts.join(' > ') || node.tagName.toLowerCase();
                  }};
                  const r = el.getBoundingClientRect();
                  const cs = window.getComputedStyle(el);
                  return {{
                    url: location.href,
                    tag: el.tagName.toLowerCase(),
                    id: el.id || '',
                    selector: buildSelector(el),
                    classes: Array.from(el.classList || []).join(' '),
                    role: el.getAttribute('role') || '',
                    ariaLabel: el.getAttribute('aria-label') || '',
                    dataTestId: el.getAttribute('data-testid') || '',
                    text: String(el.innerText || el.value || '').trim().slice(0, 240),
                    outerHTML: String(el.outerHTML || '').slice(0, 420),
                    rect: {{ x: Math.round(r.left), y: Math.round(r.top), width: Math.round(r.width), height: Math.round(r.height) }},
                    styles: {{
                      display: cs.display,
                      position: cs.position,
                      zIndex: cs.zIndex,
                      color: cs.color,
                      backgroundColor: cs.backgroundColor,
                    }},
                  }};
                }})()"""
                try:
                    res = await bridge.send_cmd(
                        "Runtime.evaluate",
                        {"expression": inspect_js, "returnByValue": True},
                        timeout=3.0,
                    )
                    el_info = (res.get("result") or {}).get("value")
                    if not isinstance(el_info, dict):
                        raise RuntimeError("No DOM element found at clicked coordinates")
                    md_lines = [
                        f"# Picked Browser Element (`{el_info.get('selector', '')}`)",
                        f"- **URL:** `{el_info.get('url', '')}`",
                        f"- **Selector:** `{el_info.get('selector', '')}`",
                        f"- **Tag / Classes:** `<{el_info.get('tag', '')}>` · `{el_info.get('classes', '')}`",
                        f"- **Bounds:** `{el_info.get('rect', {})}`",
                        f"- **Computed Styles:** `{el_info.get('styles', {})}`",
                    ]
                    if el_info.get("text"):
                        md_lines.append(f"- **Visible Text:** {el_info['text']!r}")
                    if el_info.get("outerHTML"):
                        md_lines.extend(["", "```html", str(el_info["outerHTML"]), "```"])
                    md_doc = "\n".join(md_lines) + "\n"
                    host_slug = urllib.parse.urlparse(str(el_info.get("url") or "")).netloc or "element"
                    fname, fpath, fbytes = _write_private_diagnostic_md(md_doc, "element", host_slug)
                    await websocket.send_text(
                        json.dumps(
                            {
                                "type": "element_inspected",
                                "target_id": bridge.target_id,
                                "element": el_info,
                                "filename": fname,
                                "path": fpath,
                                "size": _format_file_size(fbytes),
                            }
                        )
                    )
                except Exception as exc:
                    await websocket.send_text(json.dumps({"type": "error", "message": f"Pick Element failed: {exc}"}))
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        logger.debug("Browser WS closed: %s", exc)
    finally:
        if hud_task:
            hud_task.cancel()
            try:
                await hud_task
            except BaseException:
                pass
        if bridge:
            await bridge.close()
