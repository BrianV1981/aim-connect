import base64
import datetime as dt
import glob
import hashlib
import hmac
import html
import json
import mimetypes
import os
import secrets
import shutil
import stat
import subprocess
import tempfile
import time
import urllib.parse
from typing import Literal, Optional
from pydantic import BaseModel
from fastapi import APIRouter, UploadFile, File, Depends, HTTPException, Header, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from feature_flags import is_hosted_modules_enabled
from workspace_mode import detect_workspace_os_mode
from main import verify_token, require_admin, DEFAULT_WORKSPACE, AIM_CONNECT_ROOT, HOME_DIR
from routes_sessions import _get_git_branch

router = APIRouter()
_FALLBACK_FILE_VIEW_SECRET = secrets.token_bytes(32)
_FILE_VIEW_TICKET_TTL_S = 900

PROTECTED_HOME_SUBDIRS = (
    ".ssh",
    ".gnupg",
    ".aws",
    ".kube",
    ".cloudflared",
    ".docker",
    ".netrc",
    ".grok",
    ".config/gh",
    ".local/share/opencode/auth.json",
    ".bashrc",
    ".bash_profile",
    ".bash_login",
    ".profile",
    ".zshrc",
    ".zprofile",
    ".zshenv",
    ".tmux.conf",
)
PROTECTED_SECRET_FILENAMES = frozenset({
    "totp.secret",
    "password.hash",
    "passphrase.hash",
    "tokens.json",
    "users.json",
    "webauthn.json",
    "loopback.token",
    "node_identity.json",
    "macros.json",
    "aim_connect_forensics_fts.db",
    "aim_connect_forensics_fts.db-wal",
    "aim_connect_forensics_fts.db-shm",
})
SAFE_ENV_FILENAMES = frozenset({".env.example", ".env.sample", ".env.template"})


def _is_host_code_writes_allowed() -> bool:
    return (os.environ.get("AIM_ALLOW_HOST_CODE_WRITES") or "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def _is_protected_host_code_path(abs_path: str) -> bool:
    real_repo = os.path.realpath(AIM_CONNECT_ROOT)
    protected_targets = (
        os.path.join(real_repo, "backend"),
        os.path.join(real_repo, "scripts"),
        os.path.join(real_repo, "startup.sh"),
    )
    for target in protected_targets:
        if abs_path == target or abs_path.startswith(target + os.sep):
            return True
    return False


def _is_forbidden_secret_file(abs_path: str) -> bool:
    import main as _main

    base_name = os.path.basename(abs_path)
    if base_name in PROTECTED_SECRET_FILENAMES:
        return True
    if (base_name == ".env" or base_name.startswith(".env.")) and base_name not in SAFE_ENV_FILENAMES:
        return True
    real_auth_dir = os.path.realpath(_main.AUTH_STATE_DIR)
    real_backend_dir = os.path.realpath(_main.BACKEND_DIR)
    if real_auth_dir != real_backend_dir:
        if abs_path == real_auth_dir or abs_path.startswith(real_auth_dir + os.sep):
            return True
    return False


def get_max_upload_bytes() -> int:
    raw_mb = (os.environ.get("AIM_MAX_UPLOAD_MB") or "50").strip()
    try:
        mb = max(1, int(float(raw_mb)))
    except ValueError:
        mb = 50
    return mb * 1024 * 1024

LANGUAGE_BY_EXT = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".md": "markdown",
    ".markdown": "markdown",
    ".json": "json",
    ".css": "css",
    ".html": "html",
    ".sh": "shell",
    ".yml": "yaml",
    ".yaml": "yaml",
    ".toml": "ini",
    ".sql": "sql",
}

RAW_MEDIA_MIME_BY_EXT = {
    # Images (#266)
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".bmp": "image/bmp",
    ".avif": "image/avif",
    # Audio (#270)
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".flac": "audio/flac",
    ".opus": "audio/opus",
    # Video (#270)
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".m4v": "video/mp4",
    ".ogv": "video/ogg",
}
MAX_RAW_MEDIA_BYTES = 250 * 1024 * 1024
MAX_TEXT_EDITOR_BYTES = 10 * 1024 * 1024
MAX_GIT_STATUS_FILES = 500
RANGE_STREAM_CHUNK_BYTES = 64 * 1024
BINARY_SNIFF_BYTES = 8192


def _parse_byte_range(range_header: str, file_size: int) -> Optional[tuple[int, int]]:
    """Parse single RFC 9110 Range header ('bytes=start-end', 'bytes=start-', 'bytes=-suffix')."""
    hdr = (range_header or "").strip()
    if not hdr.lower().startswith("bytes="):
        return None
    spec = hdr[6:].strip()
    if not spec or "," in spec or "-" not in spec:
        return None
    if file_size <= 0:
        raise ValueError("Unsatisfiable range on empty file")
    start_s, end_s = spec.split("-", 1)
    start_s, end_s = start_s.strip(), end_s.strip()
    if not start_s:
        if not end_s or not end_s.isdigit():
            raise ValueError("Invalid suffix byte range")
        suffix_len = int(end_s)
        if suffix_len <= 0:
            raise ValueError("Invalid zero suffix byte range")
        start = max(0, file_size - suffix_len)
        end = file_size - 1
    else:
        if not start_s.isdigit() or (end_s and not end_s.isdigit()):
            raise ValueError("Invalid byte range bounds")
        start = int(start_s)
        end = min(int(end_s), file_size - 1) if end_s else (file_size - 1)
    if start < 0 or start >= file_size or start > end:
        raise ValueError("Byte range out of bounds")
    return start, end


def _iter_file_range(file_path: str, start: int, length: int):
    with open(file_path, "rb") as f:
        f.seek(start)
        remaining = length
        while remaining > 0:
            chunk = f.read(min(RANGE_STREAM_CHUNK_BYTES, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


def _binary_file_response(safe_path: str, size_bytes: int, mtime: float) -> JSONResponse:
    _, ext = os.path.splitext(safe_path.lower())
    guessed_mime = (
        RAW_MEDIA_MIME_BY_EXT.get(ext)
        or mimetypes.guess_type(safe_path)[0]
        or "application/octet-stream"
    )
    return JSONResponse(
        status_code=415,
        content={
            "error": "Binary or non-UTF-8 file cannot be opened as UTF-8 text.",
            "is_binary": True,
            "path": safe_path,
            "size_bytes": size_bytes,
            "mtime": mtime,
            "mime_type": guessed_mime,
        },
    )


def _infer_language(path: str) -> str:
    _, ext = os.path.splitext((path or "").lower())
    return LANGUAGE_BY_EXT.get(ext, "plaintext")


def _enforce_protected_home_and_write_guards(abs_path: str, *, for_write: bool = False) -> None:
    real_home = os.path.realpath(HOME_DIR)
    for sub in PROTECTED_HOME_SUBDIRS:
        prot = os.path.realpath(os.path.join(real_home, sub))
        if abs_path == prot or abs_path.startswith(prot + os.sep):
            raise ValueError(f"Access denied: Path traversal into protected directory ({sub}).")
    if for_write and not _is_host_code_writes_allowed() and _is_protected_host_code_path(abs_path):
        raise ValueError(
            "Access denied: Path traversal into protected server runtime code (set AIM_ALLOW_HOST_CODE_WRITES=true to override)."
        )


def secure_path(p: str, base_dir: str = None, allow_home: bool = False, *, for_write: bool = False) -> str:
    eff_base = base_dir if base_dir is not None else DEFAULT_WORKSPACE
    base = os.path.realpath(eff_base)
    if not os.path.isabs(p):
        abs_path = os.path.realpath(os.path.join(base, p))
        if abs_path != base and not abs_path.startswith(base + os.sep):
            raise ValueError(f"Access denied: Path traversal detected outside of workspace ({eff_base}).")
        if _is_forbidden_secret_file(abs_path):
            raise ValueError("Access denied: Path traversal into protected secret file.")
        _enforce_protected_home_and_write_guards(abs_path, for_write=for_write)
        return abs_path

    abs_path = os.path.realpath(p)
    allowed_roots = [base]
    if allow_home:
        allowed_roots.extend([
            os.path.realpath(AIM_CONNECT_ROOT),
            os.path.realpath(HOME_DIR),
        ])
        extra_root = os.environ.get("AIM_EXTRA_ALLOWED_ROOT", "").strip()
        if extra_root:
            allowed_roots.append(os.path.realpath(extra_root))

    if not any(abs_path == r or abs_path.startswith(r + os.sep) for r in allowed_roots):
        raise ValueError(f"Access denied: Path traversal detected outside of workspace ({eff_base}).")

    if _is_forbidden_secret_file(abs_path):
        raise ValueError("Access denied: Path traversal into protected secret file.")

    _enforce_protected_home_and_write_guards(abs_path, for_write=for_write)
    return abs_path


def handle_file_error(e: Exception) -> JSONResponse:
    err_str = str(e)
    status = 500
    if isinstance(e, ValueError) and "Path traversal" in err_str:
        status = 403
    elif isinstance(e, FileNotFoundError):
        status = 404
    elif isinstance(e, PermissionError):
        status = 403
    elif isinstance(e, IsADirectoryError):
        status = 400
    elif isinstance(e, NotADirectoryError):
        status = 400
    elif isinstance(e, OSError):
        status = 400
    return JSONResponse(status_code=status, content={"error": err_str})

def _resolve_session_cwd(session: str = "", explicit_path: str = "") -> str:
    """Resolve active working directory for a tmux session or explicit path (#211)."""
    if explicit_path:
        return secure_path(explicit_path, allow_home=True)
    if session:
        res = subprocess.run(
            ["tmux", "display-message", "-p", "-t", session, "#{pane_current_path}"],
            capture_output=True,
            text=True,
        )
        if res.returncode == 0 and res.stdout.strip():
            cand = res.stdout.strip()
            if os.path.isdir(cand):
                try:
                    return secure_path(cand, allow_home=True)
                except ValueError:
                    pass
    return os.path.realpath(AIM_CONNECT_ROOT)


def _find_repo_roots(start_dir: str) -> tuple[str, str]:
    """Return (repo_root, main_repo_root) for start_dir, handling /workspace/issue-* worktrees (#211)."""
    curr = os.path.realpath(start_dir)
    repo_root = curr
    for _ in range(6):
        if (
            os.path.exists(os.path.join(curr, ".git"))
            or os.path.exists(os.path.join(curr, "HANDOFF.md"))
            or os.path.exists(os.path.join(curr, "config", "vessel.json"))
            or os.path.exists(os.path.join(curr, "VESSEL.md"))
        ):
            repo_root = curr
            break
        parent = os.path.dirname(curr)
        if parent == curr:
            break
        curr = parent

    main_repo_root = repo_root
    # If inside <main_repo>/workspace/issue-XYZ, resolve parent <main_repo> where memory-wiki/ & HANDOFF.md live
    parts = repo_root.split(os.sep)
    if len(parts) >= 3 and parts[-2] == "workspace" and parts[-1].startswith("issue-"):
        candidate_main = os.sep.join(parts[:-2]) or os.sep
        if os.path.isdir(candidate_main):
            main_repo_root = candidate_main

    return repo_root, main_repo_root


@router.get("/api/workspace/context", dependencies=[Depends(verify_token), Depends(require_admin)])
def get_workspace_context(session: str = "", path: str = ""):
    """Return session-scoped Brain files (HANDOFF.md, AGENTS.md, memory-wiki/) and active worktrees (#211)."""
    try:
        pane_path = _resolve_session_cwd(session=session, explicit_path=path)
        repo_root, main_repo_root = _find_repo_roots(pane_path)
        branch = _get_git_branch(pane_path)
        mode_info = detect_workspace_os_mode(main_repo_root)
        is_vessel_seat = mode_info["os_mode"] == "joshua-vessel"

        brain_candidates: list[tuple[str, str, str]] = []
        if is_vessel_seat:
            brain_candidates.extend(
                [
                    ("VESSEL.md", "vessel", os.path.join(main_repo_root, "VESSEL.md")),
                    ("profile.md", "profile", os.path.join(main_repo_root, "profile.md")),
                ]
            )
        brain_candidates.extend(
            [
                ("HANDOFF.md", "handoff", os.path.join(main_repo_root, "HANDOFF.md")),
                ("AGENTS.md", "agents", os.path.join(main_repo_root, "AGENTS.md")),
                ("wiki/index.md", "wiki", os.path.join(main_repo_root, "memory-wiki", "index.md")),
                ("wiki/log.md", "wiki", os.path.join(main_repo_root, "memory-wiki", "log.md")),
                ("README.md", "readme", os.path.join(repo_root, "README.md")),
            ]
        )
        # Also include memory-wiki/pages/*.md
        pages_dir = os.path.join(main_repo_root, "memory-wiki", "pages")
        if os.path.isdir(pages_dir):
            for page_path in sorted(glob.glob(os.path.join(pages_dir, "*.md"))):
                base_name = os.path.basename(page_path)
                brain_candidates.append((f"pages/{base_name}", "wiki_page", page_path))

        brain_files = []
        for label, category, fpath in brain_candidates:
            exists = os.path.isfile(fpath)
            mtime = os.path.getmtime(fpath) if exists else None
            brain_files.append({
                "label": label,
                "category": category,
                "path": fpath,
                "exists": exists,
                "mtime": mtime,
            })

        worktrees = []
        if not is_vessel_seat:
            wt_parent = os.path.join(main_repo_root, "workspace")
            if os.path.isdir(wt_parent):
                for entry in sorted(os.listdir(wt_parent)):
                    full_wt = os.path.join(wt_parent, entry)
                    if entry.startswith("issue-") and os.path.isdir(full_wt):
                        worktrees.append({
                            "name": entry,
                            "path": full_wt,
                            "branch": _get_git_branch(full_wt),
                        })

        return {
            "session": session,
            "pane_path": pane_path,
            "repo_root": repo_root,
            "main_repo_root": main_repo_root,
            "branch": branch,
            "os_mode": mode_info["os_mode"],
            "controlled_memory": mode_info["controlled_memory"],
            "vessel_meta": mode_info["vessel_meta"],
            "brain_files": brain_files,
            "worktrees": worktrees,
        }
    except Exception as e:
        return handle_file_error(e)


@router.get("/api/git/status", dependencies=[Depends(verify_token), Depends(require_admin)])
def get_git_status(session: str = "", path: str = ""):
    """Return git status --porcelain modified/untracked files for the session's active repository (#211)."""
    try:
        target_dir = _resolve_session_cwd(session=session, explicit_path=path)
        top_res = subprocess.run(
            ["git", "-C", target_dir, "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if top_res.returncode != 0:
            return {"repo_path": target_dir, "branch": "", "files": [], "is_git_repo": False}

        repo_path = top_res.stdout.strip()
        branch = _get_git_branch(repo_path)
        st_res = subprocess.run(
            ["git", "-C", repo_path, "status", "--porcelain=v1", "-unormal"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        all_files = []
        if st_res.returncode == 0:
            for line in st_res.stdout.splitlines():
                if len(line) < 4:
                    continue
                status_code = line[:2].strip() or "M"
                rel_path = line[3:].strip().strip('"')
                if " -> " in rel_path:
                    rel_path = rel_path.split(" -> ", 1)[1].strip()
                clean_rel = rel_path.rstrip("/")
                if not clean_rel:
                    continue
                abs_file = os.path.realpath(os.path.join(repo_path, clean_rel))
                is_dir_entry = rel_path.endswith("/") or os.path.isdir(abs_file)
                all_files.append({
                    "status": status_code,
                    "rel_path": rel_path,
                    "path": abs_file,
                    "is_dir": is_dir_entry,
                })
        total_files = len(all_files)
        truncated = total_files > MAX_GIT_STATUS_FILES
        files = all_files[:MAX_GIT_STATUS_FILES] if truncated else all_files
        return {
            "repo_path": repo_path,
            "branch": branch,
            "files": files,
            "total_files": total_files,
            "truncated": truncated,
            "is_git_repo": True,
        }
    except Exception as e:
        return handle_file_error(e)


@router.get("/api/git/diff", dependencies=[Depends(verify_token), Depends(require_admin)])
def get_git_diff(path: str, session: str = ""):
    """Return HEAD ('original') and working-tree ('modified') content for Monaco DiffEditor (#211)."""
    try:
        safe_path = secure_path(path, allow_home=True)
        file_dir = os.path.dirname(safe_path) if not os.path.isdir(safe_path) else safe_path
        top_res = subprocess.run(
            ["git", "-C", file_dir, "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        repo_root = top_res.stdout.strip() if top_res.returncode == 0 else file_dir
        rel_path = os.path.relpath(safe_path, repo_root)

        original = ""
        if top_res.returncode == 0:
            show_res = subprocess.run(
                ["git", "-C", repo_root, "show", f"HEAD:{rel_path}"],
                capture_output=True,
                text=True,
                timeout=3,
            )
            if show_res.returncode == 0:
                original = show_res.stdout

        modified = ""
        if os.path.isfile(safe_path):
            if os.path.getsize(safe_path) > MAX_TEXT_EDITOR_BYTES:
                return JSONResponse(
                    status_code=413,
                    content={
                        "error": "File exceeds 10 MB inline diff cap.",
                        "path": safe_path,
                    },
                )
            with open(safe_path, "r", encoding="utf-8", errors="replace") as f:
                modified = f.read()

        return {
            "path": safe_path,
            "rel_path": rel_path,
            "original": original,
            "modified": modified,
            "language": _infer_language(safe_path),
        }
    except Exception as e:
        return handle_file_error(e)


@router.get("/api/files", dependencies=[Depends(verify_token), Depends(require_admin)])
def list_files(path: str = DEFAULT_WORKSPACE) -> dict:
    try:
        safe_path = secure_path(path or DEFAULT_WORKSPACE, allow_home=True)
        items = []
        for entry in os.scandir(safe_path):
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
            except OSError:
                is_dir = False
            items.append({
                "name": entry.name,
                "is_dir": is_dir,
                "path": entry.path
            })
        # Sort directories first, then files
        items.sort(key=lambda x: (not x["is_dir"], x["name"].lower()))
        return {"path": safe_path, "items": items}
    except Exception as e:
        return handle_file_error(e)

@router.get("/api/file/stat", dependencies=[Depends(verify_token), Depends(require_admin)])
def stat_file(path: str):
    """Return lightweight mtime & byte size metadata for open-tab disk-sync checks (#397)."""
    try:
        safe_path = secure_path(path, allow_home=True)
        if os.path.isdir(safe_path):
            raise IsADirectoryError(f"Is a directory: {path}")
        if not os.path.isfile(safe_path):
            raise FileNotFoundError(f"File not found: {path}")
        st = os.stat(safe_path)
        return {
            "path": safe_path,
            "mtime": st.st_mtime,
            "size_bytes": st.st_size,
        }
    except Exception as e:
        return handle_file_error(e)


@router.get("/api/file", dependencies=[Depends(verify_token), Depends(require_admin)])
def read_file(path: str):
    try:
        safe_path = secure_path(path, allow_home=True)
        if os.path.isdir(safe_path):
            raise IsADirectoryError(f"Is a directory: {path}")
        if not os.path.isfile(safe_path):
            raise FileNotFoundError(f"File not found: {path}")
        size = os.path.getsize(safe_path)
        mtime = os.path.getmtime(safe_path)
        if size > MAX_TEXT_EDITOR_BYTES:
            _, ext = os.path.splitext(safe_path.lower())
            guessed_mime = (
                RAW_MEDIA_MIME_BY_EXT.get(ext)
                or mimetypes.guess_type(safe_path)[0]
                or "text/plain"
            )
            return JSONResponse(
                status_code=413,
                content={
                    "error": "File exceeds 10 MB inline text editor cap. Download it directly to inspect locally.",
                    "is_binary": True,
                    "path": safe_path,
                    "size_bytes": size,
                    "mtime": mtime,
                    "mime_type": guessed_mime,
                },
            )
        with open(safe_path, "rb") as bf:
            head = bf.read(BINARY_SNIFF_BYTES)
        if b"\x00" in head:
            return _binary_file_response(safe_path, size, mtime)
        try:
            with open(safe_path, "r", encoding="utf-8") as f:
                content = f.read()
        except UnicodeDecodeError:
            return _binary_file_response(safe_path, size, mtime)
        return {
            "content": content,
            "path": safe_path,
            "mtime": mtime,
            "language": _infer_language(safe_path),
        }
    except Exception as e:
        return handle_file_error(e)


@router.get("/api/file/raw", dependencies=[Depends(verify_token), Depends(require_admin)])
def read_raw_media_file(path: str, request: Request):
    """Stream allowlisted image/audio/video assets inside secure_path roots with RFC 9110 Range seeking (#266, #270)."""
    try:
        safe_path = secure_path(path, allow_home=True)
        if not os.path.isfile(safe_path):
            raise FileNotFoundError(f"File not found: {path}")
        _, ext = os.path.splitext(safe_path.lower())
        media_type = RAW_MEDIA_MIME_BY_EXT.get(ext)
        if not media_type:
            return JSONResponse(
                status_code=415,
                content={"error": f"Unsupported media preview extension: {ext or 'none'}"},
            )
        size = os.path.getsize(safe_path)
        if size > MAX_RAW_MEDIA_BYTES:
            return JSONResponse(
                status_code=413,
                content={"error": "Media file exceeds 250 MB inline preview cap."},
            )
        common_headers = {
            "Accept-Ranges": "bytes",
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
        }
        range_header = request.headers.get("range")
        if range_header:
            try:
                parsed_range = _parse_byte_range(range_header, size)
            except ValueError:
                return Response(
                    status_code=416,
                    headers={
                        **common_headers,
                        "Content-Range": f"bytes */{size}",
                    },
                )
            if parsed_range is not None:
                start, end = parsed_range
                chunk_len = end - start + 1
                return StreamingResponse(
                    _iter_file_range(safe_path, start, chunk_len),
                    status_code=206,
                    media_type=media_type,
                    headers={
                        **common_headers,
                        "Content-Range": f"bytes {start}-{end}/{size}",
                        "Content-Length": str(chunk_len),
                    },
                )
        return FileResponse(
            safe_path,
            media_type=media_type,
            headers=common_headers,
        )
    except Exception as e:
        return handle_file_error(e)


@router.get("/api/file/download", dependencies=[Depends(verify_token), Depends(require_admin)])
def download_binary_file(path: str):
    """Stream any file inside secure_path roots as an attachment for FileExplorer binary fallback (#270)."""
    try:
        safe_path = secure_path(path, allow_home=True)
        if os.path.isdir(safe_path):
            raise IsADirectoryError(f"Is a directory: {path}")
        if not os.path.isfile(safe_path):
            raise FileNotFoundError(f"File not found: {path}")
        size = os.path.getsize(safe_path)
        if size > MAX_RAW_MEDIA_BYTES:
            return JSONResponse(
                status_code=413,
                content={"error": "File exceeds 250 MB browser download cap."},
            )
        return FileResponse(
            safe_path,
            media_type="application/octet-stream",
            filename=os.path.basename(safe_path),
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'",
            },
        )
    except Exception as e:
        return handle_file_error(e)


def _get_file_view_secret() -> bytes:
    import main as _main

    seed = (getattr(_main, "E2EE_SECRET", "") or "").encode("utf-8")
    if not seed:
        seed = _FALLBACK_FILE_VIEW_SECRET
    return hashlib.sha256(seed + b"|aim-file-view-v1").digest()


def _b64_pad(s: str) -> str:
    return s + "=" * (-len(s) % 4)


def mint_admin_file_view_ticket(scope_root: str, *, user: str = "admin", ttl_seconds: int = _FILE_VIEW_TICKET_TTL_S) -> str:
    """Mint a short-lived HMAC ticket scoped to `scope_root` for local PC browser viewing (#405)."""
    real_scope = os.path.realpath(scope_root)
    payload = {
        "p": "admin-file-view",
        "u": (user or "admin").strip(),
        "scope": real_scope,
        "exp": int(time.time()) + max(30, int(ttl_seconds)),
    }
    payload_b64 = base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":")).encode("utf-8")
    ).decode("ascii").rstrip("=")
    mac = hmac.new(_get_file_view_secret(), payload_b64.encode("utf-8"), hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(mac).decode("ascii").rstrip("=")
    return f"{payload_b64}.{sig_b64}"


def _verify_admin_file_view_ticket(raw_ticket: str, target_path: str) -> dict:
    parts = (raw_ticket or "").strip().split(".")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise HTTPException(status_code=401, detail="Invalid file view ticket")
    payload_b64, sig_b64 = parts
    expected_mac = hmac.new(_get_file_view_secret(), payload_b64.encode("utf-8"), hashlib.sha256).digest()
    expected_b64 = base64.urlsafe_b64encode(expected_mac).decode("ascii").rstrip("=")
    if not hmac.compare_digest(sig_b64.rstrip("="), expected_b64):
        raise HTTPException(status_code=401, detail="Unauthorized file view ticket")
    try:
        data = json.loads(base64.urlsafe_b64decode(_b64_pad(payload_b64)).decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Malformed file view ticket") from exc
    if not isinstance(data, dict) or data.get("p") != "admin-file-view":
        raise HTTPException(status_code=401, detail="Invalid file view ticket purpose")
    try:
        exp = float(data.get("exp") or 0)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=401, detail="Invalid file view ticket expiry") from exc
    if time.time() > exp:
        raise HTTPException(status_code=401, detail="File view ticket expired")
    real_scope = os.path.realpath(str(data.get("scope") or ""))
    resolved_candidate = (
        target_path
        if os.path.isabs(target_path or "")
        else os.path.join(DEFAULT_WORKSPACE, target_path or "")
    )
    real_target = os.path.realpath(resolved_candidate)
    if not real_scope or (
        real_scope != os.sep
        and real_target != real_scope
        and not real_target.startswith(real_scope + os.sep)
    ):
        raise HTTPException(status_code=403, detail="File view ticket out of scope")
    return data


def _authorize_file_view_request(request: Request, target_path: str, vt: str = "") -> str:
    hdr_tok = (request.headers.get("x-api-token") or "").strip()
    if hdr_tok:
        verify_token(request, hdr_tok)
        require_admin(hdr_tok)
        return ""
    if vt:
        _verify_admin_file_view_ticket(vt, target_path)
        return vt
    raise HTTPException(status_code=401, detail="Unauthorized API Access")


def _resolve_windows_path(linux_path: str) -> str:
    if not shutil.which("wslpath"):
        return ""
    try:
        res = subprocess.run(
            ["wslpath", "-w", linux_path],
            capture_output=True,
            text=True,
            timeout=2,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except Exception:
        pass
    return ""


def _fmt_human_size(num_bytes: int) -> str:
    size = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{int(size)} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{int(num_bytes)} B"


def _build_view_href(target_path: str, vt: str, raw: int = 0) -> str:
    q = f"path={urllib.parse.quote(target_path, safe='')}"
    if vt:
        q += f"&vt={urllib.parse.quote(vt, safe='')}"
    if raw:
        q += "&raw=1"
    return f"/api/file/view?{q}"


def _render_file_view_shell(title: str, safe_path: str, vt: str, win_path: str, body_html: str) -> str:
    parts = [p for p in safe_path.split(os.sep) if p]
    crumb_items = []
    acc = ""
    for p in parts:
        acc = f"{acc}/{p}"
        crumb_items.append(
            f'<a href="{html.escape(_build_view_href(acc, vt), quote=True)}">{html.escape(p)}</a>'
        )
    crumbs_html = ' <span class="sep">/</span> '.join(crumb_items) or html.escape(safe_path)
    win_row = (
        f'<div class="meta-line"><span>WIN:</span><code>{html.escape(win_path)}</code></div>'
        if win_path
        else ""
    )
    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        f"<title>{html.escape(title)} — A.I.M. File Viewer</title>"
        "<style>"
        "body{margin:0;background:#060a0e;color:#e2e8f0;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:13px;}"
        ".hdr{position:sticky;top:0;z-index:5;background:#0a1118;border-bottom:1px solid rgba(0,255,163,.25);padding:12px 18px;display:flex;flex-direction:column;gap:8px;}"
        ".crumbs{display:flex;flex-wrap:wrap;align-items:center;gap:6px;font-weight:700;}"
        ".crumbs a{color:#00ffa3;text-decoration:none;} .crumbs a:hover{text-decoration:underline;} .sep{color:#64748b;}"
        ".meta{display:flex;flex-wrap:wrap;gap:12px;align-items:center;color:#94a3b8;font-size:11.5px;}"
        ".meta-line{display:inline-flex;align-items:center;gap:6px;} code{background:#111a24;padding:2px 6px;border-radius:5px;color:#cbd5e1;}"
        ".btn{display:inline-flex;align-items:center;gap:4px;padding:3px 9px;border-radius:6px;border:1px solid rgba(0,255,163,.4);background:rgba(0,255,163,.12);color:#00ffa3;text-decoration:none;cursor:pointer;font:inherit;font-size:11px;font-weight:700;}"
        ".btn:hover{background:rgba(0,255,163,.22);} .wrap{padding:16px 20px;}"
        "table{width:100%;border-collapse:collapse;} th,td{text-align:left;padding:7px 10px;border-bottom:1px solid rgba(148,163,184,.12);}"
        "th{color:#94a3b8;font-size:11px;text-transform:uppercase;letter-spacing:.08em;}"
        "td a{color:#e2e8f0;text-decoration:none;font-weight:600;} td a.dir{color:#00ffa3;} td a:hover{text-decoration:underline;}"
        "pre{margin:0;background:#090f15;border:1px solid rgba(148,163,184,.18);border-radius:8px;padding:14px 16px;overflow:auto;line-height:1.55;white-space:pre-wrap;overflow-wrap:anywhere;}"
        "</style></head><body>"
        f"<div class='hdr'><div class='crumbs'>{crumbs_html}</div>"
        "<div class='meta'>"
        f"<div class='meta-line'><span>LINUX:</span><code>{html.escape(safe_path)}</code></div>"
        f"{win_row}"
        f"<button type='button' class='btn' onclick=\"navigator.clipboard?.writeText({json.dumps(safe_path)})\">Copy Linux Path</button>"
        + (
            f"<button type='button' class='btn' onclick=\"navigator.clipboard?.writeText({json.dumps(win_path)})\">Copy Windows Path</button>"
            if win_path
            else ""
        )
        + "</div></div>"
        f"<div class='wrap'>{body_html}</div></body></html>"
    )


class PathRequest(BaseModel):
    path: str


class RenameFileRequest(BaseModel):
    path: str
    new_name: str


@router.post("/api/file/view-ticket", dependencies=[Depends(verify_token), Depends(require_admin)])
def create_file_view_ticket(req: PathRequest, request: Request):
    """Mint a short-lived local PC / Co-Pilot browser view ticket for a validated path (#405, #419)."""
    try:
        safe_path = secure_path(req.path, allow_home=True)
        if not os.path.exists(safe_path):
            raise FileNotFoundError(f"Path not found: {req.path}")
        scope_root = safe_path if os.path.isdir(safe_path) else os.path.dirname(safe_path)
        vt = mint_admin_file_view_ticket(scope_root)
        view_url = _build_view_href(safe_path, vt)
        try:
            env_port = int(os.environ.get("PORT", "8000"))
        except ValueError:
            env_port = 8000
        local_port = request.url.port if (request.url.scheme == "http" and request.url.port) else env_port
        return {
            "ticket": vt,
            "path": safe_path,
            "view_url": view_url,
            "local_view_url": f"http://127.0.0.1:{local_port}{view_url}",
        }
    except Exception as e:
        return handle_file_error(e)


@router.get("/api/file/view")
def view_file_in_browser(
    path: str,
    request: Request,
    vt: str = Query(default=""),
    raw: int = Query(default=0),
):
    """View a workspace file or directory safely in the local PC browser (#405)."""
    _authorize_file_view_request(request, path, vt=vt)
    try:
        safe_path = secure_path(path, allow_home=True)
        if not os.path.exists(safe_path):
            raise FileNotFoundError(f"Path not found: {path}")
        win_path = _resolve_windows_path(safe_path)
        base_headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}

        if os.path.isdir(safe_path):
            parent_dir = os.path.dirname(safe_path)
            rows_html = []
            if parent_dir and parent_dir != safe_path:
                try:
                    secure_path(parent_dir, allow_home=True)
                    rows_html.append(
                        f"<tr><td><a class='dir' href='{html.escape(_build_view_href(parent_dir, vt), quote=True)}'>..</a></td>"
                        "<td>folder</td><td>-</td><td>-</td></tr>"
                    )
                except Exception:
                    pass
            entries = sorted(os.scandir(safe_path), key=lambda e: (not e.is_dir(follow_symlinks=False), e.name.lower()))
            for entry in entries[:1000]:
                try:
                    st = entry.stat(follow_symlinks=False)
                    is_dir = entry.is_dir(follow_symlinks=False)
                    href = _build_view_href(entry.path, vt)
                    mtime_str = dt.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
                    size_str = "-" if is_dir else _fmt_human_size(st.st_size)
                    cls = "dir" if is_dir else "file"
                    kind = "folder" if is_dir else (os.path.splitext(entry.name)[1].lstrip(".").lower() or "file")
                    rows_html.append(
                        f"<tr><td><a class='{cls}' href='{html.escape(href, quote=True)}'>{html.escape(entry.name)}{'/' if is_dir else ''}</a></td>"
                        f"<td>{html.escape(kind)}</td><td>{html.escape(size_str)}</td><td>{html.escape(mtime_str)}</td></tr>"
                    )
                except OSError:
                    continue
            body_html = (
                "<table><thead><tr><th>Name</th><th>Type</th><th>Size</th><th>Modified</th></tr></thead>"
                f"<tbody>{''.join(rows_html) or '<tr><td colspan=4>Empty directory</td></tr>'}</tbody></table>"
            )
            return HTMLResponse(
                _render_file_view_shell(os.path.basename(safe_path) or "/", safe_path, vt, win_path, body_html),
                headers={**base_headers, "Content-Security-Policy": "default-src 'self' 'unsafe-inline'"},
            )

        _, ext = os.path.splitext(safe_path.lower())
        size = os.path.getsize(safe_path)
        if ext in RAW_MEDIA_MIME_BY_EXT:
            if size > MAX_RAW_MEDIA_BYTES:
                return JSONResponse(status_code=413, content={"error": "Media file exceeds 250 MB cap."})
            media_type = RAW_MEDIA_MIME_BY_EXT[ext]
            range_header = request.headers.get("range")
            common = {**base_headers, "Accept-Ranges": "bytes", "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"}
            if range_header:
                try:
                    parsed_range = _parse_byte_range(range_header, size)
                except ValueError:
                    return Response(
                        status_code=416,
                        headers={**common, "Content-Range": f"bytes */{size}"},
                    )
                if parsed_range is not None:
                    start, end = parsed_range
                    chunk_len = end - start + 1
                    return StreamingResponse(
                        _iter_file_range(safe_path, start, chunk_len),
                        status_code=206,
                        media_type=media_type,
                        headers={**common, "Content-Range": f"bytes {start}-{end}/{size}", "Content-Length": str(chunk_len)},
                    )
            return FileResponse(safe_path, media_type=media_type, headers=common)

        if ext == ".pdf" and raw != 1:
            return FileResponse(safe_path, media_type="application/pdf", headers=base_headers)

        if ext in (".html", ".htm") and raw != 1:
            return FileResponse(
                safe_path,
                media_type="text/html; charset=utf-8",
                headers={
                    **base_headers,
                    "Content-Security-Policy": "sandbox allow-scripts allow-forms allow-popups",
                },
            )

        if size > MAX_TEXT_EDITOR_BYTES:
            return JSONResponse(status_code=413, content={"error": "File exceeds 10 MB inline preview cap."})
        with open(safe_path, "rb") as fh:
            raw_bytes = fh.read(BINARY_SNIFF_BYTES)
        if b"\x00" in raw_bytes:
            return FileResponse(
                safe_path,
                media_type="application/octet-stream",
                filename=os.path.basename(safe_path),
                headers={**base_headers, "Content-Security-Policy": "default-src 'none'"},
            )
        if raw == 1:
            return FileResponse(
                safe_path,
                media_type="text/plain; charset=utf-8",
                headers={**base_headers, "Content-Security-Policy": "default-src 'none'"},
            )
        with open(safe_path, "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        raw_link = html.escape(_build_view_href(safe_path, vt, raw=1), quote=True)
        body_html = (
            f"<div style='margin-bottom:10px'><a class='btn' href='{raw_link}'>View Raw Text</a></div>"
            f"<pre>{html.escape(text)}</pre>"
        )
        return HTMLResponse(
            _render_file_view_shell(os.path.basename(safe_path), safe_path, vt, win_path, body_html),
            headers={**base_headers, "Content-Security-Policy": "default-src 'self' 'unsafe-inline'"},
        )
    except HTTPException:
        raise
    except Exception as e:
        return handle_file_error(e)


def _find_wsl_explorer_binary() -> str:
    """Locate Windows File Explorer binary on WSL2 even when systemd strips /mnt/c/Windows from PATH (#433)."""
    found = shutil.which("explorer.exe")
    if found:
        return found
    for candidate in ("/mnt/c/Windows/explorer.exe", "/mnt/c/WINDOWS/explorer.exe"):
        if os.path.isfile(candidate):
            return candidate
    return ""


def _discover_wsl_interop_socket() -> str:
    """Return an active WSL2 interop UNIX socket path so Windows .exe calls work from systemd services (#433)."""
    env_sock = (os.environ.get("WSL_INTEROP") or "").strip()
    if env_sock:
        try:
            if stat.S_ISSOCK(os.stat(env_sock).st_mode):
                return env_sock
        except OSError:
            pass
    try:
        candidates = glob.glob("/run/WSL/*_interop")
    except Exception:
        candidates = []
    live_sockets: list[tuple[float, str]] = []
    for sock_path in candidates:
        try:
            st = os.stat(sock_path)
            if stat.S_ISSOCK(st.st_mode):
                live_sockets.append((st.st_mtime, sock_path))
        except OSError:
            continue
    if not live_sockets:
        return ""
    live_sockets.sort(key=lambda item: item[0], reverse=True)
    return live_sockets[0][1]


def _build_host_file_manager_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Ensure WSL_INTEROP or Linux DISPLAY/WAYLAND_DISPLAY are populated for systemd-hosted file manager launches (#433)."""
    env = dict(os.environ if base_env is None else base_env)
    interop = _discover_wsl_interop_socket()
    if interop:
        env["WSL_INTEROP"] = interop
        cur_path = env.get("PATH", "")
        if os.path.isdir("/mnt/c/Windows") and "/mnt/c/Windows" not in cur_path.split(":"):
            env["PATH"] = f"{cur_path}:/mnt/c/Windows" if cur_path else "/mnt/c/Windows"
    if not env.get("DISPLAY") and os.path.exists("/tmp/.X11-unix/X0"):
        env["DISPLAY"] = ":0"
    runtime_dir = env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    if not env.get("WAYLAND_DISPLAY") and os.path.exists(os.path.join(runtime_dir, "wayland-0")):
        env["WAYLAND_DISPLAY"] = "wayland-0"
        env.setdefault("XDG_RUNTIME_DIR", runtime_dir)
    return env


@router.post("/api/file/reveal", dependencies=[Depends(verify_token), Depends(require_admin)])
def reveal_file_on_host(req: PathRequest):
    """Reveal a file or directory in the host PC file manager (WSL2 Windows File Explorer / Linux file manager) & return paths (#405, #433)."""
    try:
        safe_path = secure_path(req.path, allow_home=True)
        if not os.path.exists(safe_path):
            raise FileNotFoundError(f"Path not found: {req.path}")
        win_path = _resolve_windows_path(safe_path)
        file_uri = f"file://{urllib.parse.quote(safe_path, safe='/')}"
        revealed = False
        method = "paths_only"

        host_reveal_opt_out = (os.environ.get("AIM_ALLOW_HOST_REVEAL") or "").strip().lower() in ("0", "false", "no")
        allow_host_launch = os.environ.get("AIM_CONNECT_TEST") != "1" and not host_reveal_opt_out
        if allow_host_launch:
            launch_env = _build_host_file_manager_env()
            explorer_bin = _find_wsl_explorer_binary()
            if win_path and explorer_bin and launch_env.get("WSL_INTEROP"):
                # Pass /select, and win_path as separate argv items so Windows paths with spaces select cleanly
                cmd = [explorer_bin, "/select,", win_path] if os.path.isfile(safe_path) else [explorer_bin, win_path]
                launch_cwd = "/mnt/c" if os.path.isdir("/mnt/c") else None
                try:
                    subprocess.Popen(
                        cmd,
                        cwd=launch_cwd,
                        env=launch_env,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        start_new_session=True,
                    )
                    revealed = True
                    method = "explorer.exe"
                except OSError:
                    pass
            elif launch_env.get("DISPLAY") or launch_env.get("WAYLAND_DISPLAY"):
                dbus_bin = shutil.which("dbus-send")
                if os.path.isfile(safe_path) and dbus_bin:
                    try:
                        res = subprocess.run(
                            [
                                dbus_bin,
                                "--session",
                                "--dest=org.freedesktop.FileManager1",
                                "--type=method_call",
                                "--print-reply",
                                "/org/freedesktop/FileManager1",
                                "org.freedesktop.FileManager1.ShowItems",
                                f"array:string:{file_uri}",
                                "string:",
                            ],
                            env=launch_env,
                            capture_output=True,
                            text=True,
                            timeout=2,
                        )
                        if res.returncode == 0:
                            revealed = True
                            method = "dbus-filemanager"
                    except Exception:
                        pass
                if not revealed:
                    xdg_bin = shutil.which("xdg-open")
                    if xdg_bin:
                        target_dir = safe_path if os.path.isdir(safe_path) else os.path.dirname(safe_path)
                        try:
                            subprocess.Popen(
                                [xdg_bin, target_dir],
                                env=launch_env,
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                                start_new_session=True,
                            )
                            revealed = True
                            method = "xdg-open"
                        except OSError:
                            pass

        return {
            "revealed": revealed,
            "method": method,
            "linux_path": safe_path,
            "windows_path": win_path,
            "file_uri": file_uri,
        }
    except Exception as e:
        return handle_file_error(e)


@router.post("/api/file/rename", dependencies=[Depends(verify_token), Depends(require_admin)])
def rename_file_or_dir(req: RenameFileRequest):
    """Rename a file or directory safely within secure_path (#405)."""
    try:
        clean_name = (req.new_name or "").strip()
        if not clean_name or clean_name in (".", "..") or "/" in clean_name or "\\" in clean_name:
            return JSONResponse(status_code=400, content={"error": "Invalid target filename."})
        src = secure_path(req.path, allow_home=True, for_write=True)
        if not os.path.exists(src):
            raise FileNotFoundError(f"Path not found: {req.path}")
        dst = secure_path(os.path.join(os.path.dirname(src), clean_name), allow_home=True, for_write=True)
        if src == dst:
            return {"renamed": False, "old_path": src, "new_path": dst}
        if os.path.exists(dst):
            return JSONResponse(status_code=409, content={"error": f"Target already exists: {clean_name}"})
        os.rename(src, dst)
        return {"renamed": True, "old_path": src, "new_path": dst}
    except Exception as e:
        return handle_file_error(e)


@router.post("/api/file/duplicate", dependencies=[Depends(verify_token), Depends(require_admin)])
def duplicate_file_item(req: PathRequest):
    """Duplicate a file inside the same directory safely within secure_path (#405)."""
    try:
        src = secure_path(req.path, allow_home=True, for_write=True)
        if os.path.isdir(src):
            raise IsADirectoryError(f"Cannot duplicate directory: {req.path}")
        if not os.path.isfile(src):
            raise FileNotFoundError(f"File not found: {req.path}")
        parent = os.path.dirname(src)
        base = os.path.basename(src)
        stem, ext = os.path.splitext(base)
        if not stem:
            stem, ext = base, ""
        dst = secure_path(os.path.join(parent, f"{stem}_copy{ext}"), allow_home=True, for_write=True)
        idx = 2
        while os.path.exists(dst):
            dst = secure_path(os.path.join(parent, f"{stem}_copy_{idx}{ext}"), allow_home=True, for_write=True)
            idx += 1
        shutil.copy2(src, dst)
        return {"duplicated": True, "source_path": src, "path": dst}
    except Exception as e:
        return handle_file_error(e)


MAX_IMAGE_SAVE_BYTES = 50 * 1024 * 1024  # 50 MB decoded cap (#417)
_EDITABLE_IMAGE_EXTS = frozenset({
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".svg",
    ".ico",
    ".bmp",
    ".avif",
})
_OVERWRITABLE_RASTER_EXTS = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
_RASTER_SAVE_EXT_BY_MIME = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
}


def _sniff_raster_image_mime(raw_bytes: bytes) -> str:
    if len(raw_bytes) >= 8 and raw_bytes[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if len(raw_bytes) >= 3 and raw_bytes[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if len(raw_bytes) >= 12 and raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP":
        return "image/webp"
    return ""


def _decode_raster_image_payload(raw_b64: str) -> tuple[bytes, str]:
    payload = (raw_b64 or "").strip()
    if not payload:
        raise ValueError("Missing image_base64 payload.")
    if payload.startswith("data:"):
        header, sep, b64_part = payload.partition(",")
        if not sep or ";base64" not in header.lower():
            raise ValueError("Invalid image data URL.")
        declared_mime = header[5:].split(";", 1)[0].strip().lower()
        if declared_mime not in ("image/png", "image/jpeg", "image/jpg", "image/webp"):
            raise ValueError(f"Unsupported image MIME type: {declared_mime or 'unknown'}")
        payload = b64_part.strip()
    if len(payload) > (MAX_IMAGE_SAVE_BYTES * 4 // 3) + 128:
        raise OverflowError("Image exceeds 50 MB save limit.")
    try:
        raw_bytes = base64.b64decode(payload, validate=True)
    except Exception as exc:
        raise ValueError("Malformed base64 image payload.") from exc
    if not raw_bytes:
        raise ValueError("Decoded image payload is empty.")
    if len(raw_bytes) > MAX_IMAGE_SAVE_BYTES:
        raise OverflowError("Image exceeds 50 MB save limit.")
    detected_mime = _sniff_raster_image_mime(raw_bytes)
    if not detected_mime:
        raise ValueError("Payload is not a valid PNG, JPEG, or WebP image.")
    return raw_bytes, detected_mime


class ImageSaveRequest(BaseModel):
    path: str
    image_base64: str
    mode: Literal["overwrite", "copy"] = "overwrite"


@router.post("/api/file/image/save", dependencies=[Depends(verify_token), Depends(require_admin)])
def save_edited_image(req: ImageSaveRequest):
    """Save an inline-edited image from FileExplorer either overwriting the source or as a sibling copy (#417)."""
    tmp_path = ""
    try:
        src = secure_path(req.path, allow_home=True, for_write=True)
        if os.path.isdir(src):
            raise IsADirectoryError(f"Cannot save image over directory: {req.path}")
        if not os.path.isfile(src):
            raise FileNotFoundError(f"File not found: {req.path}")

        parent = os.path.dirname(src)
        base = os.path.basename(src)
        stem, orig_ext = os.path.splitext(base)
        orig_ext_lower = orig_ext.lower()
        if orig_ext_lower not in _EDITABLE_IMAGE_EXTS:
            return JSONResponse(
                status_code=415,
                content={"error": f"Unsupported image extension: {orig_ext_lower or 'none'}"},
            )

        try:
            img_bytes, detected_mime = _decode_raster_image_payload(req.image_base64)
        except OverflowError as exc:
            return JSONResponse(status_code=413, content={"error": str(exc)})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

        if req.mode == "overwrite":
            expected_mime = _OVERWRITABLE_RASTER_EXTS.get(orig_ext_lower)
            if not expected_mime:
                return JSONResponse(
                    status_code=415,
                    content={
                        "error": (
                            f"Direct overwrite is not supported for {orig_ext_lower} files. "
                            "Use 'Save as copy' to export a PNG copy."
                        )
                    },
                )
            if detected_mime != expected_mime:
                return JSONResponse(
                    status_code=400,
                    content={
                        "error": (
                            f"Image payload format ({detected_mime}) does not match target file ({orig_ext_lower})."
                        )
                    },
                )
            target = src
            try:
                target_mode = os.stat(src).st_mode & 0o777
            except OSError:
                target_mode = 0o644
        else:
            if not stem:
                stem = base
            if (
                orig_ext_lower in _OVERWRITABLE_RASTER_EXTS
                and _OVERWRITABLE_RASTER_EXTS[orig_ext_lower] == detected_mime
            ):
                out_ext = orig_ext
            else:
                out_ext = _RASTER_SAVE_EXT_BY_MIME[detected_mime]
            target = secure_path(os.path.join(parent, f"{stem}_copy{out_ext}"), allow_home=True, for_write=True)
            idx = 2
            while os.path.exists(target):
                target = secure_path(
                    os.path.join(parent, f"{stem}_copy_{idx}{out_ext}"),
                    allow_home=True,
                    for_write=True,
                )
                idx += 1
            target_mode = 0o644

        fd, tmp_path = tempfile.mkstemp(prefix=".imgsave_", dir=parent)
        try:
            with os.fdopen(fd, "wb") as fh:
                fd = -1
                fh.write(img_bytes)
                fh.flush()
                os.fsync(fh.fileno())
            try:
                os.chmod(tmp_path, target_mode)
            except OSError:
                pass
            os.replace(tmp_path, target)
            tmp_path = ""
        finally:
            if fd != -1:
                try:
                    os.close(fd)
                except OSError:
                    pass
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

        return {
            "status": "success",
            "mode": req.mode,
            "path": target,
            "source_path": src,
            "filename": os.path.basename(target),
            "size_bytes": len(img_bytes),
            "mtime": os.path.getmtime(target),
            "mime_type": detected_mime,
        }
    except Exception as e:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        return handle_file_error(e)

class FileSaveRequest(BaseModel):
    path: str
    content: str
    expected_mtime: Optional[float] = None

@router.put("/api/file", dependencies=[Depends(verify_token), Depends(require_admin)])
def save_file(req: FileSaveRequest):
    try:
        safe_path = secure_path(req.path, allow_home=True, for_write=True)
        if req.expected_mtime is not None and os.path.exists(safe_path):
            current_mtime = os.path.getmtime(safe_path)
            if abs(current_mtime - req.expected_mtime) > 0.001:
                return JSONResponse(
                    status_code=409,
                    content={
                        "error": "Conflict: file was modified on disk by another agent/process.",
                        "current_mtime": current_mtime,
                    },
                )
        os.makedirs(os.path.dirname(safe_path), exist_ok=True)
        with open(safe_path, "w", encoding="utf-8") as f:
            f.write(req.content)
        new_mtime = os.path.getmtime(safe_path)
        return {"status": "success", "mtime": new_mtime}
    except Exception as e:
        return handle_file_error(e)

class FileCreateRequest(BaseModel):
    path: str
    is_dir: bool

@router.post("/api/file", dependencies=[Depends(verify_token), Depends(require_admin)])
def create_file_or_dir(req: FileCreateRequest):
    try:
        safe_path = secure_path(req.path, allow_home=True, for_write=True)
        if req.is_dir:
            os.makedirs(safe_path, exist_ok=True)
        else:
            with open(safe_path, "w", encoding="utf-8") as f:
                pass
        return {"status": "success"}
    except Exception as e:
        return handle_file_error(e)

@router.delete("/api/file", dependencies=[Depends(verify_token), Depends(require_admin)])
def delete_file(path: str):
    import shutil
    try:
        safe_path = secure_path(path, allow_home=True, for_write=True)
        if os.path.isdir(safe_path):
            shutil.rmtree(safe_path)
        else:
            os.remove(safe_path)
        return {"status": "success"}
    except Exception as e:
        return handle_file_error(e)

MACROS_FILE = "macros.json"


def get_macros_file_path() -> str:
    """Store macros.json inside AUTH_STATE_DIR (/app/auth_data in Docker) with legacy cwd fallback (#358)."""
    import main as _main

    auth_dir = os.environ.get("AIM_AUTH_DIR", "").strip() or _main.AUTH_STATE_DIR
    primary = os.path.join(os.path.abspath(auth_dir), MACROS_FILE)
    if os.path.isfile(primary):
        return primary
    legacy = os.path.join(_main.BACKEND_DIR, MACROS_FILE)
    if os.path.isfile(legacy) and not os.environ.get("AIM_AUTH_DIR", "").strip():
        return legacy
    return primary


@router.get("/api/macros", dependencies=[Depends(verify_token), Depends(require_admin)])
def get_macros():
    try:
        macros_path = get_macros_file_path()
        if os.path.exists(macros_path):
            with open(macros_path, "r", encoding="utf-8") as f:
                return json.load(f)
        return []
    except Exception as e:
        return handle_file_error(e)

class MacroSaveRequest(BaseModel):
    macros: list

@router.post("/api/macros", dependencies=[Depends(verify_token), Depends(require_admin)])
def save_macros(req: MacroSaveRequest):
    try:
        import main as _main

        macros_path = get_macros_file_path()
        _main.atomic_write_json_0600(macros_path, req.macros)
        return {"status": "success"}
    except Exception as e:
        return handle_file_error(e)


def verify_upload_webhook_secret(aim_connect_webhook_secret: str = Header(None)):
    expected_secret = (os.environ.get("UPLOAD_WEBHOOK_SECRET") or "").strip()
    supplied = (aim_connect_webhook_secret or "").strip()
    if not expected_secret or not supplied or not hmac.compare_digest(
        supplied.encode("utf-8"), expected_secret.encode("utf-8")
    ):
        raise HTTPException(status_code=401, detail="Unauthorized Webhook Access")

@router.post("/api/upload", dependencies=[Depends(verify_upload_webhook_secret)])
async def upload_file(file: UploadFile = File(...), path: str = ""):
    import tempfile

    tmp_path = ""
    try:
        target = secure_path(path or file.filename, for_write=True)
        max_bytes = get_max_upload_bytes()
        os.makedirs(os.path.dirname(target), exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(prefix=".upload_", dir=os.path.dirname(target))
        total = 0
        try:
            while True:
                chunk = await file.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    os.close(fd)
                    fd = -1
                    os.unlink(tmp_path)
                    tmp_path = ""
                    return JSONResponse(
                        status_code=413,
                        content={"error": f"Upload exceeds {max_bytes // (1024 * 1024)} MB limit."},
                    )
                os.write(fd, chunk)
            os.close(fd)
            fd = -1
            os.replace(tmp_path, target)
            tmp_path = ""
        finally:
            if fd != -1:
                try:
                    os.close(fd)
                except OSError:
                    pass
        return {"status": "success", "path": target}
    except Exception as e:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        return handle_file_error(e)
