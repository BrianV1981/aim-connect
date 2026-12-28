"""Structured rotating logging, faulthandler, crash hooks, and diagnostics endpoints (#425).

Provides:
- Persistent rotating file logs (`aim-connect.log` INFO+, `errors.log` WARNING+) with 0700/0600 perms.
- Bounded in-memory ring buffer for recent warning/error/client-crash events.
- Python `faulthandler` + POSIX `SIGUSR1` live thread stack dumps (`faulthandler.log`).
- Global `sys` / `threading` / `asyncio` / FastAPI unhandled exception capture with `X-Request-Id`.
- Authenticated `POST /api/diagnostics/client-error`, admin `GET /api/diagnostics/recent`,
  and admin `POST /api/diagnostics/thread-dump`.
"""

from __future__ import annotations

import asyncio
import collections
import faulthandler
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import re
import signal
import sys
import tempfile
import threading
import time
import traceback
import urllib.parse
import uuid
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

logger = logging.getLogger("aim-connect")

_PROCESS_START_MONOTONIC = time.monotonic()
_PROCESS_START_EPOCH = time.time()

_RING_LOCK = threading.Lock()
_RECENT_EVENTS: collections.deque[dict[str, Any]] = collections.deque(maxlen=200)

_CLIENT_ERR_RATE_LOCK = threading.Lock()
_CLIENT_ERR_TIMESTAMPS: dict[str, collections.deque[float]] = {}
CLIENT_ERROR_RATE_WINDOW_S = 60.0
CLIENT_ERROR_RATE_LIMIT = 30
MAX_CLIENT_RATE_IPS = 2048

_DIAG_STATE_LOCK = threading.Lock()
_ACTIVE_LOG_DIR: Path | None = None
_FAULTHANDLER_FILE: Any = None
_FAULTHANDLER_ACTIVE = False
_HOOKS_INSTALLED = False
_ORIG_SYS_EXCEPTHOOK = sys.excepthook
_ORIG_THREADING_EXCEPTHOOK = getattr(threading, "excepthook", None)

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

_SENSITIVE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{8,}"), r"\1[REDACTED]"),
    (
        re.compile(
            r"(?i)(\b(?:x-api-token|x-aim-loopback-token|authorization|aim-token|api[_-]?key|token|password|passphrase|secret|cookie)\b\s*[:=]\s*['\"]?)([^\s'\",;&}{]{4,})"
        ),
        r"\1[REDACTED]",
    ),
)

_MAX_MESSAGE_LEN = 2000
_MAX_STACK_LEN = 8000
_MAX_COMPONENT_STACK_LEN = 4000
_MAX_URL_LEN = 512
_MAX_UA_LEN = 300
_MAX_SHORT_LEN = 128


def redact_sensitive_text(text: str | None) -> str:
    """Scrub bearer tokens, API keys, passwords, and cookie values before logging (#425)."""
    if not text:
        return ""
    cleaned = str(text)
    for pattern, repl in _SENSITIVE_PATTERNS:
        cleaned = pattern.sub(repl, cleaned)
    return cleaned


def _sanitize_url_no_query(raw_url: str | None) -> str:
    """Keep scheme/host/path only so query params or hash tokens never reach error logs."""
    raw = (raw_url or "").strip()
    if not raw:
        return ""
    try:
        parsed = urllib.parse.urlsplit(raw)
        if parsed.scheme and parsed.netloc:
            clean = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
        else:
            clean = parsed.path or raw.split("?", 1)[0].split("#", 1)[0]
    except Exception:
        clean = raw.split("?", 1)[0].split("#", 1)[0]
    return redact_sensitive_text(clean)[:_MAX_URL_LEN]


def _truncate(text: Any, limit: int) -> str:
    if text is None:
        return ""
    return redact_sensitive_text(str(text))[:limit]


def _chmod_best_effort(path: Path, mode: int) -> None:
    try:
        os.chmod(path, mode)
    except OSError:
        pass


class _SecureRotatingFileHandler(RotatingFileHandler):
    """RotatingFileHandler that enforces 0600 permissions on created/rotated log files."""

    def _open(self):
        stream = super()._open()
        _chmod_best_effort(Path(self.baseFilename), 0o600)
        return stream


class _RingBufferHandler(logging.Handler):
    """Capture WARNING+ backend records into the bounded in-memory diagnostics ring buffer."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            if getattr(record, "_aim_client_event", False):
                return
            msg = redact_sensitive_text(record.getMessage())[:_MAX_MESSAGE_LEN]
            exc_text = ""
            if record.exc_info:
                exc_text = redact_sensitive_text(
                    "".join(traceback.format_exception(*record.exc_info))
                )[:_MAX_STACK_LEN]
            event = {
                "id": uuid.uuid4().hex[:12],
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(record.created)),
                "epoch": round(record.created, 3),
                "source": "backend",
                "level": record.levelname,
                "logger": record.name,
                "message": msg,
                "request_id": getattr(record, "request_id", "") or "",
            }
            if exc_text:
                event["stack"] = exc_text
            with _RING_LOCK:
                _RECENT_EVENTS.append(event)
        except Exception:
            pass


def _try_prepare_writable_dir(candidate: Path) -> Path | None:
    try:
        candidate.mkdir(parents=True, exist_ok=True)
        _chmod_best_effort(candidate, 0o700)
        probe = candidate / f".write_probe_{os.getpid()}"
        with open(probe, "w", encoding="utf-8"):
            pass
        try:
            probe.unlink()
        except OSError:
            pass
        return candidate
    except OSError:
        return None


def resolve_log_dir(default_root: str | None = None) -> Path:
    """Resolve a writable diagnostics log directory with Mode B sandbox fallback (#425).

    Order: AIM_LOG_DIR -> <AIM_AUTH_DIR>/logs -> <AIM_CONNECT_ROOT>/logs -> <tempdir>/aim-connect-logs.
    """
    candidates: list[Path] = []
    override = (os.environ.get("AIM_LOG_DIR") or "").strip()
    if override:
        candidates.append(Path(override).expanduser().resolve())
    auth_dir = (os.environ.get("AIM_AUTH_DIR") or "").strip()
    if auth_dir:
        candidates.append(Path(auth_dir).expanduser().resolve() / "logs")
    root = default_root or os.environ.get(
        "AIM_CONNECT_ROOT",
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..")),
    )
    candidates.append(Path(root).resolve() / "logs")
    candidates.append(Path(tempfile.gettempdir()) / f"aim-connect-logs-{os.getuid() if hasattr(os, 'getuid') else 'user'}")

    for cand in candidates:
        ready = _try_prepare_writable_dir(cand)
        if ready is not None:
            return ready
    return candidates[-1]


def _detach_existing_diag_handlers(target_logger: logging.Logger) -> None:
    for h in list(target_logger.handlers):
        if getattr(h, "_aim_diag_handler", False):
            target_logger.removeHandler(h)
            try:
                h.close()
            except Exception:
                pass


def configure_logging(
    log_dir: str | Path | None = None,
    *,
    default_root: str | None = None,
    enable_faulthandler: bool | None = None,
    max_bytes: int = 5 * 1024 * 1024,
    backup_count: int = 5,
) -> dict[str, Any]:
    """Configure rotating file logs, in-memory error ring, and faulthandler idempotently (#425)."""
    global _ACTIVE_LOG_DIR, _FAULTHANDLER_FILE, _FAULTHANDLER_ACTIVE

    is_test = bool(os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("AIM_CONNECT_TEST") == "1")
    if log_dir is not None:
        explicit = Path(log_dir).resolve()
        target_dir = _try_prepare_writable_dir(explicit) or resolve_log_dir(default_root=default_root)
    else:
        target_dir = resolve_log_dir(default_root=default_root)

    app_log_path = target_dir / "aim-connect.log"
    err_log_path = target_dir / "errors.log"
    fh_log_path = target_dir / "faulthandler.log"

    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s (%(threadName)s) - %(message)s"
    )

    with _DIAG_STATE_LOCK:
        root_logger = logging.getLogger()
        if root_logger.level > logging.INFO or root_logger.level == logging.NOTSET:
            root_logger.setLevel(logging.INFO)
        logger.setLevel(logging.INFO)

        _detach_existing_diag_handlers(logger)
        _detach_existing_diag_handlers(root_logger)

        ring_handler = _RingBufferHandler(level=logging.WARNING)
        ring_handler._aim_diag_handler = True  # type: ignore[attr-defined]
        logger.addHandler(ring_handler)

        try:
            app_handler = _SecureRotatingFileHandler(
                str(app_log_path),
                maxBytes=max(4096, int(max_bytes)),
                backupCount=max(1, int(backup_count)),
                encoding="utf-8",
            )
            app_handler.setLevel(logging.INFO)
            app_handler.setFormatter(formatter)
            app_handler._aim_diag_handler = True  # type: ignore[attr-defined]

            err_handler = _SecureRotatingFileHandler(
                str(err_log_path),
                maxBytes=max(4096, int(max_bytes)),
                backupCount=max(1, int(backup_count)),
                encoding="utf-8",
            )
            err_handler.setLevel(logging.WARNING)
            err_handler.setFormatter(formatter)
            err_handler._aim_diag_handler = True  # type: ignore[attr-defined]

            logger.addHandler(app_handler)
            logger.addHandler(err_handler)

            for p in (app_log_path, err_log_path):
                p.touch(exist_ok=True)
                _chmod_best_effort(p, 0o600)
        except OSError as exc:
            logger.warning("File log handlers disabled (dir %s not writable): %s", target_dir, exc)

        _ACTIVE_LOG_DIR = target_dir

        should_fh = (not is_test) if enable_faulthandler is None else bool(enable_faulthandler)
        if should_fh:
            try:
                if _FAULTHANDLER_FILE is not None:
                    try:
                        _FAULTHANDLER_FILE.close()
                    except Exception:
                        pass
                fh_stream = open(fh_log_path, "a", encoding="utf-8")
                _chmod_best_effort(fh_log_path, 0o600)
                faulthandler.enable(file=fh_stream, all_threads=True)
                if hasattr(signal, "SIGUSR1") and hasattr(faulthandler, "register"):
                    faulthandler.register(signal.SIGUSR1, file=fh_stream, all_threads=True, chain=False)
                _FAULTHANDLER_FILE = fh_stream
                _FAULTHANDLER_ACTIVE = True
            except Exception as exc:
                logger.warning("Failed to enable faulthandler on %s: %s", fh_log_path, exc)
                _FAULTHANDLER_ACTIVE = False

    return {
        "log_dir": str(target_dir),
        "app_log": str(app_log_path),
        "error_log": str(err_log_path),
        "faulthandler_log": str(fh_log_path),
        "faulthandler_enabled": _FAULTHANDLER_ACTIVE,
    }


def install_global_exception_hooks(loop: asyncio.AbstractEventLoop | None = None) -> None:
    """Install sys, threading, and optional asyncio uncaught exception hooks (#425)."""
    global _HOOKS_INSTALLED

    def _sys_hook(exc_type, exc_value, exc_tb):
        if issubclass(exc_type, (KeyboardInterrupt, SystemExit)):
            _ORIG_SYS_EXCEPTHOOK(exc_type, exc_value, exc_tb)
            return
        logger.critical(
            "Uncaught process exception: %s",
            redact_sensitive_text(str(exc_value)),
            exc_info=(exc_type, exc_value, exc_tb),
        )
        _ORIG_SYS_EXCEPTHOOK(exc_type, exc_value, exc_tb)

    def _thread_hook(args):
        if issubclass(args.exc_type, SystemExit):
            return
        tname = getattr(getattr(args, "thread", None), "name", "unknown")
        logger.error(
            "Uncaught exception in thread '%s': %s",
            tname,
            redact_sensitive_text(str(args.exc_value)),
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )
        if _ORIG_THREADING_EXCEPTHOOK is not None:
            _ORIG_THREADING_EXCEPTHOOK(args)

    with _DIAG_STATE_LOCK:
        if not _HOOKS_INSTALLED:
            sys.excepthook = _sys_hook
            if hasattr(threading, "excepthook"):
                threading.excepthook = _thread_hook
            _HOOKS_INSTALLED = True

    if loop is not None:
        def _asyncio_hook(_loop, context: dict[str, Any]):
            exc = context.get("exception")
            msg = redact_sensitive_text(str(context.get("message") or "Unhandled asyncio exception"))
            if exc is not None:
                logger.error(
                    "Unhandled asyncio exception: %s",
                    msg,
                    exc_info=(type(exc), exc, exc.__traceback__),
                )
            else:
                logger.error("Unhandled asyncio exception: %s", msg)

        loop.set_exception_handler(_asyncio_hook)


def capture_thread_dump() -> dict[str, Any]:
    """Capture live Python stack traces for all threads and write a summary to errors.log (#425)."""
    frames = sys._current_frames()
    thread_map = {t.ident: t for t in threading.enumerate()}
    threads_out: list[dict[str, Any]] = []
    for ident, frame in frames.items():
        t_obj = thread_map.get(ident)
        stack_lines = traceback.format_stack(frame)
        threads_out.append(
            {
                "ident": ident,
                "name": t_obj.name if t_obj else f"thread-{ident}",
                "daemon": bool(t_obj.daemon) if t_obj else False,
                "stack": "".join(stack_lines)[-8000:],
            }
        )

    snapshot = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime()),
        "pid": os.getpid(),
        "thread_count": len(threads_out),
        "threads": threads_out,
    }

    log_dir = _ACTIVE_LOG_DIR
    if log_dir is not None:
        dump_path = log_dir / "faulthandler.log"
        try:
            with open(dump_path, "a", encoding="utf-8") as f:
                f.write(f"\n=== THREAD DUMP {snapshot['ts']} PID={snapshot['pid']} threads={snapshot['thread_count']} ===\n")
                for t in threads_out:
                    f.write(f"--- Thread {t['name']} (ident={t['ident']}, daemon={t['daemon']}) ---\n")
                    f.write(t["stack"])
                    if not t["stack"].endswith("\n"):
                        f.write("\n")
            _chmod_best_effort(dump_path, 0o600)
        except OSError:
            pass

    logger.warning(
        "Live thread dump captured (pid=%d, threads=%d)",
        snapshot["pid"],
        snapshot["thread_count"],
    )
    return snapshot


def get_process_diagnostics() -> dict[str, Any]:
    """Return lightweight process health and log file metadata for admin diagnostics (#425)."""
    rss_kb = 0
    threads_proc = threading.active_count()
    oom_score_adj: int | None = None
    try:
        with open("/proc/self/status", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    parts = line.split()
                    if len(parts) >= 2 and parts[1].isdigit():
                        rss_kb = int(parts[1])
                elif line.startswith("Threads:"):
                    parts = line.split()
                    if len(parts) >= 2 and parts[1].isdigit():
                        threads_proc = int(parts[1])
    except OSError:
        pass
    try:
        with open("/proc/self/oom_score_adj", "r", encoding="utf-8") as f:
            raw_oom = f.read().strip()
            if raw_oom:
                oom_score_adj = int(raw_oom)
    except (OSError, ValueError):
        pass

    log_dir = _ACTIVE_LOG_DIR
    files_info: dict[str, int] = {}
    if log_dir is not None:
        for fname in ("aim-connect.log", "errors.log", "faulthandler.log"):
            fpath = log_dir / fname
            try:
                files_info[fname] = fpath.stat().st_size if fpath.is_file() else 0
            except OSError:
                files_info[fname] = 0

    return {
        "pid": os.getpid(),
        "uptime_s": round(max(0.0, time.monotonic() - _PROCESS_START_MONOTONIC), 1),
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(_PROCESS_START_EPOCH)),
        "rss_mb": round(rss_kb / 1024.0, 2) if rss_kb else 0.0,
        "threads": threads_proc,
        "oom_score_adj": oom_score_adj,
        "faulthandler_enabled": bool(_FAULTHANDLER_ACTIVE or faulthandler.is_enabled()),
        "log_dir": str(log_dir) if log_dir is not None else "",
        "log_files": files_info,
    }


def get_recent_events(limit: int = 50) -> list[dict[str, Any]]:
    capped = max(1, min(200, int(limit)))
    with _RING_LOCK:
        items = list(_RECENT_EVENTS)
    return items[-capped:][::-1]


def clear_diagnostics_state_for_tests() -> None:
    """Reset in-memory ring buffer and rate limiter buckets for isolated unit tests."""
    with _RING_LOCK:
        _RECENT_EVENTS.clear()
    with _CLIENT_ERR_RATE_LOCK:
        _CLIENT_ERR_TIMESTAMPS.clear()


def _check_client_error_rate_limit(client_ip: str, now: float | None = None) -> bool:
    """Return True if client_ip is within CLIENT_ERROR_RATE_LIMIT per minute; False if exceeded."""
    ts = time.monotonic() if now is None else now
    key = client_ip or "unknown"
    with _CLIENT_ERR_RATE_LOCK:
        if key not in _CLIENT_ERR_TIMESTAMPS and len(_CLIENT_ERR_TIMESTAMPS) >= MAX_CLIENT_RATE_IPS:
            _CLIENT_ERR_TIMESTAMPS.pop(next(iter(_CLIENT_ERR_TIMESTAMPS)), None)
        bucket = _CLIENT_ERR_TIMESTAMPS.setdefault(key, collections.deque())
        cutoff = ts - CLIENT_ERROR_RATE_WINDOW_S
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= CLIENT_ERROR_RATE_LIMIT:
            return False
        bucket.append(ts)
        return True


def record_client_error(
    payload: dict[str, Any],
    *,
    client_ip: str = "",
    user: str = "",
    request_id: str = "",
) -> dict[str, Any]:
    """Sanitize, ring-buffer, and log a frontend crash/error report (#425)."""
    now = time.time()
    source = _truncate(payload.get("source") or "window.error", 64) or "window.error"
    message = _truncate(payload.get("message") or "Unknown client error", _MAX_MESSAGE_LEN)
    stack = _truncate(payload.get("stack") or "", _MAX_STACK_LEN)
    component_stack = _truncate(payload.get("component_stack") or "", _MAX_COMPONENT_STACK_LEN)
    clean_url = _sanitize_url_no_query(payload.get("url"))
    build_id = _truncate(payload.get("build_id") or "", _MAX_SHORT_LEN)
    user_agent = _truncate(payload.get("user_agent") or "", _MAX_UA_LEN)
    session_name = _truncate(payload.get("session") or "", _MAX_SHORT_LEN)

    event = {
        "id": uuid.uuid4().hex[:12],
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(now)),
        "epoch": round(now, 3),
        "source": f"frontend:{source}",
        "level": "ERROR",
        "logger": "aim-connect.frontend",
        "message": message,
        "url": clean_url,
        "build_id": build_id,
        "session": session_name,
        "user": _truncate(user, 64),
        "client_ip": _truncate(client_ip, 64),
        "user_agent": user_agent,
        "request_id": request_id,
    }
    if stack:
        event["stack"] = stack
    if component_stack:
        event["component_stack"] = component_stack

    with _RING_LOCK:
        _RECENT_EVENTS.append(event)

    summary = {
        "event_id": event["id"],
        "source": event["source"],
        "message": message,
        "url": clean_url,
        "build_id": build_id,
        "session": session_name,
        "user": event["user"],
        "request_id": request_id,
    }
    if stack:
        summary["stack"] = stack[:2000]
    if component_stack:
        summary["component_stack"] = component_stack[:1000]

    logger.error(
        "FRONTEND_CRASH %s",
        json.dumps(summary, ensure_ascii=False),
        extra={"_aim_client_event": True, "request_id": request_id},
    )
    return event


class ClientErrorReport(BaseModel):
    source: str = "window.error"
    message: str
    stack: str = ""
    component_stack: str = ""
    url: str = ""
    build_id: str = ""
    user_agent: str = ""
    session: str = ""


def build_diagnostics_router(
    *,
    verify_token_dep,
    verify_token_or_loopback_dep,
    require_admin_or_loopback_dep,
    resolve_client_ip_fn,
    get_token_identity_fn,
) -> APIRouter:
    """Create the /api/diagnostics router bound to main.py auth dependencies (#425)."""
    router = APIRouter(prefix="/api/diagnostics", tags=["diagnostics"])

    @router.post("/client-error", dependencies=[Depends(verify_token_dep)])
    def post_client_error(report: ClientErrorReport, request: Request):
        client_ip = resolve_client_ip_fn(request)
        if not _check_client_error_rate_limit(client_ip):
            raise HTTPException(status_code=429, detail="Client error report rate limit exceeded")
        token = request.headers.get("x-api-token")
        _, _, username = get_token_identity_fn(token)
        req_id = getattr(request.state, "request_id", "") or ""
        event = record_client_error(
            report.model_dump(),
            client_ip=client_ip,
            user=username,
            request_id=req_id,
        )
        return {"ok": True, "event_id": event["id"]}

    @router.get(
        "/recent",
        dependencies=[Depends(verify_token_or_loopback_dep), Depends(require_admin_or_loopback_dep)],
    )
    def get_diagnostics_recent(limit: int = Query(50, ge=1, le=200)):
        return {
            "process": get_process_diagnostics(),
            "events": get_recent_events(limit=limit),
        }

    @router.post(
        "/thread-dump",
        dependencies=[Depends(verify_token_or_loopback_dep), Depends(require_admin_or_loopback_dep)],
    )
    def post_thread_dump():
        return capture_thread_dump()

    return router


def install_fastapi_diagnostics(app: FastAPI) -> None:
    """Attach X-Request-Id middleware, global 500 traceback logging, and asyncio exception hook (#425)."""
    if getattr(app.state, "_aim_diagnostics_installed", False):
        return
    app.state._aim_diagnostics_installed = True

    _asyncio_hook_installed = False

    @app.middleware("http")
    async def _request_id_and_error_middleware(request: Request, call_next):
        nonlocal _asyncio_hook_installed
        if not _asyncio_hook_installed:
            try:
                install_global_exception_hooks(loop=asyncio.get_running_loop())
            except RuntimeError:
                install_global_exception_hooks()
            _asyncio_hook_installed = True
        incoming = (request.headers.get("x-request-id") or "").strip()
        req_id = incoming if _REQUEST_ID_RE.match(incoming) else uuid.uuid4().hex[:12]
        request.state.request_id = req_id
        start_ts = time.monotonic()
        try:
            response = await call_next(request)
        except Exception:
            elapsed_ms = round((time.monotonic() - start_ts) * 1000.0, 1)
            logger.exception(
                "Unhandled exception on %s %s (request_id=%s, elapsed_ms=%s)",
                request.method,
                request.url.path,
                req_id,
                elapsed_ms,
                extra={"request_id": req_id},
            )
            return JSONResponse(
                status_code=500,
                content={"detail": "Internal Server Error", "request_id": req_id},
                headers={"X-Request-Id": req_id},
            )
        response.headers["X-Request-Id"] = req_id
        if response.status_code >= 500:
            elapsed_ms = round((time.monotonic() - start_ts) * 1000.0, 1)
            logger.error(
                "HTTP %d on %s %s (request_id=%s, elapsed_ms=%s)",
                response.status_code,
                request.method,
                request.url.path,
                req_id,
                elapsed_ms,
                extra={"request_id": req_id},
            )
        return response

    @app.exception_handler(Exception)
    async def _global_exception_handler(request: Request, exc: Exception):
        req_id = getattr(request.state, "request_id", "") or uuid.uuid4().hex[:12]
        logger.error(
            "Unhandled FastAPI exception on %s %s (request_id=%s): %s",
            request.method,
            request.url.path,
            req_id,
            redact_sensitive_text(str(exc)),
            exc_info=(type(exc), exc, exc.__traceback__),
            extra={"request_id": req_id},
        )
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal Server Error", "request_id": req_id},
            headers={"X-Request-Id": req_id},
        )
