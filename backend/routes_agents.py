import os
import json
import re
import asyncio
import subprocess
import time
import glob
import base64
import hmac
import hashlib
import smtplib
import ssl
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formatdate, make_msgid, parseaddr
from typing import Mapping
from pydantic import BaseModel
from fastapi import APIRouter, Depends, Header, HTTPException, UploadFile, File, Request, Query
from fastapi.responses import HTMLResponse, FileResponse
from main import (
    AIM_CONNECT_ROOT, verify_token, require_admin, AGENT_WORKSPACES_DIR, HOME_DIR, atomic_write_0600,
)
from ws_handler import resolve_workspace_id_for_email, legacy_sanitize_email
from grok_auth import grok_auth_path, grok_auth_ready, grok_auth_state
from sandbox_smtp import (
    get_gateway_signing_secret,
    smtp_configured,
    smtp_values,
    verify_sandbox_relay_token,
)
from dashboard_jwt import (
    consume_download_ticket_jti,
    extract_bearer_or_query_token,
    verify_dashboard_jwt,
)
from feature_flags import require_hosted_modules_enabled
import logging

router = APIRouter()
logger = logging.getLogger("aim-connect")

grok_oauth_processes = {}
MAX_GROK_OAUTH_PROCS = 64
GROK_OAUTH_TTL_S = 600.0


def _prune_grok_oauth_processes(now: float | None = None) -> None:
    ts = time.time() if now is None else now
    stale = [
        wid for wid, entry in list(grok_oauth_processes.items())
        if ts - float(entry.get("created_at") or 0.0) > GROK_OAUTH_TTL_S
        and entry.get("status") in ("success", "failed")
    ]
    for wid in stale:
        grok_oauth_processes.pop(wid, None)
    while len(grok_oauth_processes) >= MAX_GROK_OAUTH_PROCS:
        grok_oauth_processes.pop(next(iter(grok_oauth_processes)), None)
_sandbox_relay_timestamps: dict[str, list[float]] = {}
SANDBOX_RELAY_MAX_PER_HOUR = 15
SANDBOX_RELAY_WINDOW_S = 3600
SANDBOX_RELAY_MAX_BODY_BYTES = 512 * 1024

_verify_dashboard_jwt = verify_dashboard_jwt

@router.post(
    "/api/sync_csv/{agent_id}",
    dependencies=[Depends(require_hosted_modules_enabled), Depends(verify_token), Depends(require_admin)],
)
async def sync_csv(agent_id: str, file: UploadFile = File(...)):
    """
    Multi-Tenant Database Ingestion:
    Receives a CSV/Data file and drops it into the agent's insulated _ingest folder,
    then triggers the Subconscious Daemon to vectorize and chunk the data into the Engram DB.
    """
    base_agent_name = agent_id.replace('@', '_').replace('.', '_')
    workspace_dir = f"{AGENT_WORKSPACES_DIR}/agent-{base_agent_name}"
    
    if not os.path.exists(workspace_dir):
        raise HTTPException(status_code=404, detail=f"Sovereign workspace for {agent_id} not found.")
        
    ingest_dir = os.path.join(workspace_dir, "brain", "memory-wiki", "_ingest")
    os.makedirs(ingest_dir, exist_ok=True)
    
    # Save the raw file to the _ingest folder
    safe_filename = re.sub(r'[^a-zA-Z0-9_\-\.]', '_', file.filename)
    file_path = os.path.join(ingest_dir, safe_filename)
    
    content = await file.read()
    with open(file_path, "wb") as f:
        f.write(content)
        
    try:
        # Run in background so we don't block the API response
        subprocess.Popen(
            [os.path.join(HOME_DIR, ".local", "bin", "agy"), "wiki", "process"],
            cwd=workspace_dir
        )
    except Exception as e:
        logger.error(f"Failed to trigger Subconscious Daemon for {agent_id}: {e}")
        
    return {
        "status": "success",
        "message": f"Successfully dropped {safe_filename} into {agent_id}'s _ingest folder. The Subconscious Daemon is now vectorizing it into the Engram DB.",
        "file": file_path
    }

class IntegrationRequest(BaseModel):
    gmail_address: str
    gmail_app_password: str

@router.get("/api/integrations/{agent_id}", dependencies=[Depends(verify_token), Depends(require_admin)])
def get_integrations(agent_id: str):
    base_agent_name = agent_id.replace('@', '_').replace('.', '_')
    if not base_agent_name.startswith("agent-"):
        base_agent_name = "agent-" + base_agent_name
    env_path = f"{AGENT_WORKSPACES_DIR}/{base_agent_name}/.env"
    
    data = {"gmail_address": "", "has_password": False}
    if os.path.exists(env_path):
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("GMAIL_ADDRESS="):
                    data["gmail_address"] = line.split("=", 1)[1].strip().strip('"\'')
                elif line.startswith("GMAIL_APP_PASSWORD="):
                    val = line.split("=", 1)[1].strip().strip('"\'')
                    if val:
                        data["has_password"] = True
    return data

@router.post("/api/integrations/{agent_id}", dependencies=[Depends(verify_token), Depends(require_admin)])
def save_integrations(agent_id: str, req: IntegrationRequest):
    base_agent_name = agent_id.replace('@', '_').replace('.', '_')
    if not base_agent_name.startswith("agent-"):
        base_agent_name = "agent-" + base_agent_name
    if not _AGENT_SLUG_RE.fullmatch(base_agent_name):
        raise HTTPException(status_code=400, detail="Invalid Agent ID")
    real_root = os.path.realpath(AGENT_WORKSPACES_DIR)
    workspace_dir = os.path.realpath(os.path.join(real_root, base_agent_name))
    if os.path.commonpath([real_root, workspace_dir]) != real_root or workspace_dir == real_root:
        raise HTTPException(status_code=403, detail="Workspace boundary violation")
    
    if not os.path.exists(workspace_dir):
        raise HTTPException(status_code=404, detail="Agent workspace not found")
        
    env_path = os.path.join(workspace_dir, ".env")
    
    lines = []
    if os.path.exists(env_path):
        with open(env_path, "r", encoding="utf-8") as f:
            lines = f.readlines()
            
    new_lines = []
    found_email = False
    found_pass = False
    
    for line in lines:
        if line.startswith("GMAIL_ADDRESS="):
            sanitized_addr = req.gmail_address.replace('"', '').replace("'", '').replace('\n', '').replace('\r', '').replace('\\', '')
            new_lines.append(f'GMAIL_ADDRESS="{sanitized_addr}"\n')
            found_email = True
        elif line.startswith("GMAIL_APP_PASSWORD="):
            if req.gmail_app_password: # Only update if provided
                sanitized_pass = req.gmail_app_password.replace('"', '').replace("'", '').replace('\n', '').replace('\r', '').replace('\\', '')
                new_lines.append(f'GMAIL_APP_PASSWORD="{sanitized_pass}"\n')
            else:
                new_lines.append(line)
            found_pass = True
        else:
            new_lines.append(line)
            
    if not found_email:
        sanitized_addr = req.gmail_address.replace('"', '').replace("'", '').replace('\n', '').replace('\r', '').replace('\\', '')
        new_lines.append(f'GMAIL_ADDRESS="{sanitized_addr}"\n')
    if not found_pass and req.gmail_app_password:
        sanitized_pass = req.gmail_app_password.replace('"', '').replace("'", '').replace('\n', '').replace('\r', '').replace('\\', '')
        new_lines.append(f'GMAIL_APP_PASSWORD="{sanitized_pass}"\n')
        
    atomic_write_0600(env_path, "".join(new_lines))
        
    return {"status": "success"}

def _workspace_dir_from_token(token: str, *, require_public_tui: bool = False) -> tuple[str, str]:
    """JWT email → (workspace_id, absolute workspace dir). Always registry op_* (#797 P0-01)."""
    from subscriber_billing_guard import enforce_subscriber_entitlement_sync, is_truthy_ro_claim

    payload = _verify_dashboard_jwt(token)
    if require_public_tui:
        from feature_flags import ALLOWED_PUBLIC_TUI_PURPOSES, is_public_tui_ws_enabled

        if not is_public_tui_ws_enabled():
            raise HTTPException(
                status_code=403,
                detail="Public TUI / Grok OAuth routes are disabled (set AIM_ENABLE_PUBLIC_TUI_WS=true to enable).",
            )
        purpose = str(payload.get("p") or "").strip()
        if purpose and purpose not in ALLOWED_PUBLIC_TUI_PURPOSES:
            raise HTTPException(status_code=403, detail="Token purpose is not permitted for TUI OAuth routes.")
    email = str(payload.get("e") or "").strip().lower()
    enforce_subscriber_entitlement_sync(email, read_only=is_truthy_ro_claim(payload))
    wid = resolve_workspace_id_for_email(email)
    return wid, os.path.join(AGENT_WORKSPACES_DIR, f"agent-{wid}")


async def _aworkspace_dir_from_token(token: str, *, require_public_tui: bool = False) -> tuple[str, str]:
    """Async variant of _workspace_dir_from_token using non-blocking billing lookup (#801 P1-20)."""
    from subscriber_billing_guard import aenforce_subscriber_entitlement, is_truthy_ro_claim

    payload = _verify_dashboard_jwt(token)
    if require_public_tui:
        from feature_flags import ALLOWED_PUBLIC_TUI_PURPOSES, is_public_tui_ws_enabled

        if not is_public_tui_ws_enabled():
            raise HTTPException(
                status_code=403,
                detail="Public TUI / Grok OAuth routes are disabled (set AIM_ENABLE_PUBLIC_TUI_WS=true to enable).",
            )
        purpose = str(payload.get("p") or "").strip()
        if purpose and purpose not in ALLOWED_PUBLIC_TUI_PURPOSES:
            raise HTTPException(status_code=403, detail="Token purpose is not permitted for TUI OAuth routes.")
    email = str(payload.get("e") or "").strip().lower()
    await aenforce_subscriber_entitlement(email, read_only=is_truthy_ro_claim(payload))
    wid = resolve_workspace_id_for_email(email)
    return wid, os.path.join(AGENT_WORKSPACES_DIR, f"agent-{wid}")


@router.get("/api/joshua/ready", dependencies=[Depends(require_hosted_modules_enabled)])
async def joshua_ready(token: str = "", harness: str = "opencode"):
    """Pre-chat gate: is this harness allowed to take a line? (#189)"""
    wid, workspace_dir = await _aworkspace_dir_from_token(token)
    h = (harness or "opencode").strip().lower()
    if h == "grok":
        state = grok_auth_state(workspace_dir)
        ready = state == "ok"
        return {
            "ready": ready,
            "harness": "grok",
            "workspace_id": wid,
            "grok_auth": state,
            "reason": "ok" if ready else f"grok_auth_{state}",
        }
    # OpenCode / admin-cli: process gate is WS auth_success (frontend). Disk is ready.
    return {
        "ready": True,
        "harness": h,
        "workspace_id": wid,
        "grok_auth": grok_auth_state(workspace_dir),
        "reason": "ok",
    }


@router.post("/api/grok/oauth/init", dependencies=[Depends(require_hosted_modules_enabled)])
async def init_grok_oauth(agent_id: str = "", token: str = "", force: str = ""):
    wid, workspace_dir = await _aworkspace_dir_from_token(token, require_public_tui=True)
    os.makedirs(os.path.join(workspace_dir, "grok_data"), exist_ok=True)
    auth_file = grok_auth_path(workspace_dir)
    # Do not throw away a good token unless the operator asked to force reauth.
    if grok_auth_ready(workspace_dir) and str(force).lower() not in ("1", "true", "yes"):
        return {"already_ready": True, "workspace_id": wid}
    if os.path.exists(auth_file) and str(force).lower() in ("1", "true", "yes"):
        try:
            os.remove(auth_file)
        except Exception:
            pass
    
    import main as _main

    raw_tmpfs: list[str] = ["/tmp", os.path.abspath(HOME_DIR)]
    for mask_p in (AIM_CONNECT_ROOT, getattr(_main, "AUTH_STATE_DIR", ""), AGENT_WORKSPACES_DIR):
        if mask_p:
            m_abs = os.path.abspath(str(mask_p))
            if m_abs != "/":
                raw_tmpfs.append(m_abs)
    ordered_tmpfs = sorted(dict.fromkeys(raw_tmpfs), key=lambda p: (p.count("/"), len(p)))
    grok_tmpfs_args: list[str] = []
    for t_dir in ordered_tmpfs:
        grok_tmpfs_args.extend(["--tmpfs", t_dir])

    grok_argv = [
        "bwrap",
        "--unshare-pid",
        "--die-with-parent",
        "--ro-bind", "/", "/",
        "--dev", "/dev",
        "--proc", "/proc",
        *grok_tmpfs_args,
        "--dir", f"{HOME_DIR}/.local",
        "--ro-bind-try", f"{HOME_DIR}/.local/bin", f"{HOME_DIR}/.local/bin",
        "--bind", f"{workspace_dir}/grok_data", f"{HOME_DIR}/.grok",
        "--ro-bind-try", f"{HOME_DIR}/.grok/bin", f"{HOME_DIR}/.grok/bin",
        "--ro-bind-try", f"{HOME_DIR}/.grok/downloads", f"{HOME_DIR}/.grok/downloads",
        "--bind", workspace_dir, workspace_dir,
        "--ro-bind-try", f"{workspace_dir}/shared_database", f"{workspace_dir}/shared_database",
        "--ro-bind-try", f"{workspace_dir}/.env", f"{workspace_dir}/.env",
        "--chdir", workspace_dir,
        "--",
        f"{HOME_DIR}/.grok/bin/grok",
        "login",
        "--device-auth",
    ]

    try:
        proc = await asyncio.create_subprocess_exec(
            *grok_argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except Exception as e:
        logger.error(f"Failed to spawn grok login: {e}")
        return {"error": str(e)}
        
    _prune_grok_oauth_processes()
    grok_oauth_processes[wid] = {"process": proc, "status": "pending", "created_at": time.time()}
    
    url = None
    code = None
    captured_output = []
    
    start_time = time.time()
    while time.time() - start_time < 15.0:
        try:
            line_bytes = await asyncio.wait_for(proc.stdout.readline(), timeout=1.0)
            if not line_bytes:
                break
            line = line_bytes.decode('utf-8', errors='ignore').strip()
            if line:
                captured_output.append(line)
            
            if "https://" in line:
                url_match = re.search(r'(https://[^\s]+)', line)
                if url_match:
                    url = url_match.group(1)
            
            code_match = re.search(r'\b([A-Z0-9]{4}-[A-Z0-9]{4})\b', line)
            if code_match:
                code = code_match.group(1)
                
            if url and code:
                break
        except asyncio.TimeoutError:
            continue

    async def wait_for_auth():
        auth_file = os.path.join(workspace_dir, "grok_data", "auth.json")
        start_wait = time.time()
        success = False
        while time.time() - start_wait < 300: # Wait up to 5 minutes
            if os.path.exists(auth_file) and os.path.getsize(auth_file) > 100:
                success = True
                break
            try:
                await asyncio.wait_for(proc.wait(), timeout=2.0)
                if proc.returncode == 0:
                    success = True
                break
            except asyncio.TimeoutError:
                pass

        if success:
            grok_oauth_processes[wid]["status"] = "success"
        else:
            grok_oauth_processes[wid]["status"] = "failed"
            
        try:
            proc.terminate()
        except:
            pass
            
    asyncio.create_task(wait_for_auth())
    
    if url and code:
        logger.info("GROK_DEVICE_AUTH seat=%s code_issued=1", wid)
        return {"url": url, "code": code, "workspace_id": wid}
    logger.warning("GROK_DEVICE_AUTH seat=%s parse_failed=1", wid)
    return {"error": "Failed to parse device code from Grok CLI.", "output": "\n".join(captured_output), "workspace_id": wid}

@router.get("/api/grok/oauth/status", dependencies=[Depends(require_hosted_modules_enabled)])
async def get_grok_oauth_status(agent_id: str = "", token: str = ""):
    wid, workspace_dir = await _aworkspace_dir_from_token(token, require_public_tui=True)
    if grok_auth_ready(workspace_dir):
        return {"status": "success", "workspace_id": wid, "source": "disk"}
    mem = grok_oauth_processes.get(wid)
    if mem:
        return {"status": mem["status"], "workspace_id": wid, "source": "memory"}
    return {"status": grok_auth_state(workspace_dir), "workspace_id": wid, "source": "disk"}

_HISTORY_CSP_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
    "X-Content-Type-Options": "nosniff",
}
_AGENT_SLUG_RE = re.compile(r"^agent-[a-zA-Z0-9_.-]{1,128}$")


def _path_has_symlink_component(base_dir: str, candidate_path: str) -> bool:
    """Return True if candidate_path or any relative parent component under base_dir is a symlink (#350)."""
    abs_base = os.path.abspath(base_dir)
    abs_cand = os.path.abspath(candidate_path)
    if os.path.islink(abs_cand):
        return True
    try:
        rel = os.path.relpath(abs_cand, abs_base)
    except ValueError:
        return True
    if rel.startswith(".."):
        return True
    cur = abs_base
    for part in Path_parts(rel):
        cur = os.path.join(cur, part)
        if os.path.islink(cur):
            return True
    return False


def Path_parts(rel: str) -> list[str]:
    return [p for p in rel.split(os.sep) if p and p != "."]


@router.get("/history/{agent_id}", dependencies=[Depends(require_hosted_modules_enabled)])
async def get_history(agent_id: str, token: str = Query(None), limit: int = Query(3, description="Number of reincarnations to show")):
    import html as escape_html

    try:
        from subscriber_billing_guard import aenforce_subscriber_entitlement, is_truthy_ro_claim

        payload = _verify_dashboard_jwt(token)
        await aenforce_subscriber_entitlement(
            str(payload.get("e") or ""),
            read_only=is_truthy_ro_claim(payload),
        )
    except HTTPException as exc:
        safe_detail = escape_html.escape(str(exc.detail or ""), quote=True)
        return HTMLResponse(
            f"<h1 style='color:red; font-family:monospace; text-align:center; padding: 50px;'>{exc.status_code}: {safe_detail}</h1>",
            status_code=exc.status_code,
            headers=_HISTORY_CSP_HEADERS,
        )

    try:
        email = payload["e"]

        # #184: filesystem seat id is op_* (registry). Dashboard still builds
        # agent-{sanitized_email}-* for history/fleet. Accept either form for auth,
        # but always open the registry-resolved workspace on disk.
        workspace_id = resolve_workspace_id_for_email(email)
        legacy_id = legacy_sanitize_email(email)
        expected_bases = [f"agent-{workspace_id}", f"agent-{legacy_id}"]
        expected_bases = list(dict.fromkeys(expected_bases))

        if not any(agent_id == b or agent_id.startswith(b + "-") for b in expected_bases):
            return HTMLResponse(
                "<h1 style='color:red; font-family:monospace; text-align:center; padding: 50px;'>403 FORBIDDEN: Agent ID Mismatch.</h1>",
                status_code=403,
                headers=_HISTORY_CSP_HEADERS,
            )

        workspace_dir = f"{AGENT_WORKSPACES_DIR}/agent-{workspace_id}"
        agent_brain_dir = os.path.join(workspace_dir, "brain")

        sub_id = None
        for base in expected_bases:
            if agent_id == base:
                sub_id = None
                break
            if agent_id.startswith(base + "-"):
                sub_id = agent_id[len(base) + 1 :] or None
                break

    except Exception:
        return HTMLResponse(
            "<h1 style='color:red; font-family:monospace; text-align:center; padding: 50px;'>401 UNAUTHORIZED: Token Parsing Failed.</h1>",
            status_code=401,
            headers=_HISTORY_CSP_HEADERS,
        )

    safe_agent_id = escape_html.escape(str(agent_id or ""), quote=True)
    safe_workspace_id = escape_html.escape(str(workspace_id or ""), quote=True)
    html = f"<html><head><title>A.I.M. History: {safe_agent_id}</title><style>body{{font-family: 'Courier New', Courier, monospace; background: #080c0a; color: #e0f2e9; padding: 2rem; max-width: 900px; margin: 0 auto; line-height: 1.6;}} h2{{color: #00ff88; text-transform: uppercase; border-bottom: 1px solid #00ff88; padding-bottom: 10px; letter-spacing: 2px; text-shadow: 0 0 5px rgba(0,255,136,0.5);}} .user{{background: #111a15; padding: 1.5rem; border-radius: 4px; margin-bottom: 1rem; border-left: 3px solid #0088ff; color: #a0c4ff;}} .agent{{background: #0d1410; padding: 1.5rem; border-radius: 4px; margin-bottom: 2rem; border-left: 3px solid #00ff88; white-space: pre-wrap; box-shadow: -2px 0 10px rgba(0, 255, 136,0.1);}} strong{{color: #fff; text-transform: uppercase; letter-spacing: 1px;}} .meta{{font-size: 0.8rem; color: #00ff88; margin-bottom: 15px; opacity: 0.7;}} .boundary{{text-align: center; color: #00ff88; padding: 15px 0; border-top: 1px dashed #00FFA3; border-bottom: 1px dashed #00FFA3; margin: 40px 0; letter-spacing: 3px; font-size: 0.9rem; opacity: 0.6;}}</style></head><body><h2>A.I.M. Sovereign Data Core</h2><div class='meta'>TARGET IDENTIFIER: {safe_agent_id}<br/>WORKSPACE: agent-{safe_workspace_id}<br/>ACCESS LEVEL: ADMINISTRATOR</div>"
    
    opencode_db_path = None
    grok_chat_path = None

    # Normalize harness: primary sessions use "opencode" | "grok" | "admin-cli"
    harness_key = (sub_id or "opencode").split("-")[0] if sub_id else "opencode"
    if harness_key in ("opencode", "chat") or (sub_id and sub_id.startswith("opencode")):
        harness_key = "opencode"
    elif harness_key == "grok" or (sub_id and sub_id.startswith("grok")):
        harness_key = "grok"
    elif harness_key in ("admin-cli", "agy") or (sub_id and ("admin-cli" in sub_id or sub_id.startswith("chat"))):
        harness_key = "admin-cli"

    if harness_key == "grok":
        # Unified workspace: grok_data is at workspace root level
        grok_sessions = glob.glob(os.path.join(workspace_dir, "grok_data", "sessions", "*", "*", "chat_history.jsonl"))
        if grok_sessions:
            grok_chat_path = max(grok_sessions, key=os.path.getmtime)
    elif harness_key == "opencode":
        # Unified workspace: opencode_data is at workspace root level
        opencode_db_path_candidate = os.path.join(workspace_dir, "opencode_data", "opencode.db")
        if os.path.exists(opencode_db_path_candidate):
            opencode_db_path = opencode_db_path_candidate

    import html as escape_html
    if grok_chat_path:
        with open(grok_chat_path, 'r', encoding='utf-8') as f:
            for line in f:
                if not line.strip(): continue
                try:
                    data = json.loads(line)
                    
                    if data.get("synthetic_reason") == "system_reminder" or data.get("type") == "system":
                        continue
                        
                    role = data.get("type", data.get("role"))
                    content_blocks = data.get("content", [])
                    if not content_blocks: continue
                    text = ""
                    if isinstance(content_blocks, str):
                        text = content_blocks + "\n"
                    elif isinstance(content_blocks, list):
                        for b in content_blocks:
                            if isinstance(b, dict) and b.get("type") == "text":
                                text += b.get("text", "") + "\n"
                    
                    import re
                    text = re.sub(r'</?user_query>', '', text)
                    text = re.sub(r'<system-reminder>.*?</system-reminder>', '', text, flags=re.DOTALL)
                    
                    if not text.strip(): continue
                    safe_content = escape_html.escape(text.strip())
                    
                    if role == "user":
                        html += f"<div class='user'><strong>[OPERATOR INPUT]</strong><br/><br/>{safe_content}</div>"
                    elif role in ["assistant", "model"]:
                        html += f"<div class='agent'><strong>[A.I.M. SYSTEM RESPONSE]</strong><br/><br/>{safe_content}</div>"
                except Exception:
                    pass
    elif opencode_db_path:
        import sqlite3
        conn = sqlite3.connect(f"file:{opencode_db_path}?mode=ro", uri=True)
        cursor = conn.cursor()
        query = """
        SELECT m.data, p.data, m.time_created
        FROM message m
        JOIN part p ON m.id = p.message_id
        ORDER BY m.time_created ASC, p.time_created ASC
        """
        rows = cursor.execute(query).fetchall()
        for msg_data, part_data, time_created in rows:
            try:
                m_json = json.loads(msg_data)
                p_json = json.loads(part_data)
                
                if p_json.get("type") == "text" and "text" in p_json:
                    role = m_json.get("role")
                    content = p_json.get("text")
                    safe_content = escape_html.escape(content)
                    
                    if role == "user":
                        html += f"<div class='user'><strong>[OPERATOR INPUT]</strong><br/><br/>{safe_content}</div>"
                    elif role == "assistant":
                        html += f"<div class='agent'><strong>[A.I.M. SYSTEM RESPONSE]</strong><br/><br/>{safe_content}</div>"
            except Exception:
                pass
        conn.close()
    else:
        if not os.path.exists(agent_brain_dir):
            return HTMLResponse(
                f"<html><head><title>A.I.M. History: {safe_agent_id}</title><style>body{{font-family: 'Courier New', Courier, monospace; background: #080c0a; color: #e0f2e9; padding: 2rem; max-width: 900px; margin: 0 auto; line-height: 1.6;}}</style></head><body><h2>A.I.M. Sovereign Data Core</h2><h1 style='color:#00ff88; text-align:center; padding: 50px; font-weight: normal; font-size: 1.2rem; border: 1px dashed #00ff88; border-radius: 4px; background: rgba(0,255,136,0.05);'>NO DATA CORE ESTABLISHED YET.</h1></body></html>",
                status_code=404,
                headers=_HISTORY_CSP_HEADERS,
            )

        log_files = glob.glob(os.path.join(agent_brain_dir, "*", ".system_generated", "logs", "transcript.jsonl"))
        if not log_files:
            return HTMLResponse("<h1>Agent brain is empty.</h1>", status_code=404, headers=_HISTORY_CSP_HEADERS)

        log_files.sort(key=os.path.getmtime, reverse=True)
        target_files = log_files[:limit]
        target_files.reverse()

        for i, log_file in enumerate(target_files):
            import datetime
            mtime = os.path.getmtime(log_file)
            dt_str = escape_html.escape(
                datetime.datetime.fromtimestamp(mtime).strftime('%Y-%m-%d %H:%M:%S'),
                quote=True,
            )

            if i > 0:
                html += f"<div class='boundary'>--- SYSTEM REBOOT: CONTEXT DROPPED ---<br/>REINCARNATION INITIATED: {dt_str}</div>"
            else:
                html += f"<div style='text-align: center; color: #00ff88; padding: 10px 0; margin-bottom: 30px; letter-spacing: 3px; font-size: 0.9rem; opacity: 0.5;'>--- BEGIN SESSION ARCHIVE: {dt_str} ---</div>"

            with open(log_file, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    try:
                        entry = json.loads(line)
                        if entry.get("type") == "USER_INPUT":
                            content = escape_html.escape(str(entry.get("content", "")), quote=True)
                            html += f"<div class='user'><strong>[OPERATOR INPUT]</strong><br/><br/>{content}</div>"
                        elif entry.get("source") == "MODEL" and entry.get("type") == "PLANNER_RESPONSE":
                            raw_content = entry.get("content")
                            tool_calls = entry.get("tool_calls")
                            if raw_content and not tool_calls:
                                content = escape_html.escape(str(raw_content), quote=True)
                                html += f"<div class='agent'><strong>[A.I.M. SYSTEM RESPONSE]</strong><br/><br/>{content}</div>"
                    except Exception:
                        pass

    html += "</body></html>"
    return HTMLResponse(html, headers=_HISTORY_CSP_HEADERS)

_ALLOWED_MODE_B_DOWNLOAD_SUBDIRS: dict[str, frozenset[str]] = {
    "exports": frozenset({".csv", ".xlsx"}),
    "sent_reports": frozenset({".md", ".csv", ".xlsx"}),
}


def _is_allowed_mode_b_download_relpath(rel_path: str) -> bool:
    """Permit only `exports/*.{csv,xlsx}` and `sent_reports/*.{md,csv,xlsx}` (#369 / CONN-025)."""
    norm = (rel_path or "").replace("\\", "/").strip()
    if not norm:
        return False
    parts = [p for p in norm.split("/") if p]
    if len(parts) != 2:
        return False
    subdir, fname = parts[0], parts[1]
    if subdir.startswith(".") or fname.startswith("."):
        return False
    allowed_exts = _ALLOWED_MODE_B_DOWNLOAD_SUBDIRS.get(subdir)
    if not allowed_exts:
        return False
    ext = os.path.splitext(fname)[1].lower()
    return ext in allowed_exts


_ALLOWED_DOWNLOAD_PURPOSES = frozenset({
    "file-download",
    "ai-analyst",
    "mcp-access",
    "web-session",
    "ai-database",
})
_DOWNLOAD_SECURITY_HEADERS: dict[str, str] = {
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "sandbox",
}


@router.get("/download/{agent_id}", dependencies=[Depends(require_hosted_modules_enabled)])
async def download_file(
    agent_id: str,
    filepath: str = Query(...),
    token: str = Query(None),
    authorization: str | None = Header(default=None),
):
    import html as escape_html

    eff_token = extract_bearer_or_query_token(token=token or "", authorization=authorization)
    try:
        from subscriber_billing_guard import aenforce_subscriber_entitlement, is_truthy_ro_claim

        payload = _verify_dashboard_jwt(
            eff_token,
            allowed_purposes=_ALLOWED_DOWNLOAD_PURPOSES,
        )
        await aenforce_subscriber_entitlement(
            str(payload.get("e") or ""),
            read_only=is_truthy_ro_claim(payload),
        )
    except HTTPException as exc:
        safe_detail = escape_html.escape(str(exc.detail or ""), quote=True)
        return HTMLResponse(
            f"<h1>{exc.status_code}: {safe_detail}</h1>",
            status_code=exc.status_code,
            headers=_DOWNLOAD_SECURITY_HEADERS,
        )

    if not _AGENT_SLUG_RE.fullmatch(agent_id or ""):
        return HTMLResponse(
            "<h1>400 BAD REQUEST: Invalid Agent ID.</h1>",
            status_code=400,
            headers=_DOWNLOAD_SECURITY_HEADERS,
        )

    try:
        email = payload["e"]
        workspace_id = resolve_workspace_id_for_email(email)
        legacy_id = legacy_sanitize_email(email)
        allowed = list(dict.fromkeys([f"agent-{workspace_id}", f"agent-{legacy_id}"]))
        if not any(agent_id == b or agent_id.startswith(b + "-") for b in allowed):
            return HTMLResponse(
                "<h1>403 FORBIDDEN: Agent ID Mismatch.</h1>",
                status_code=403,
                headers=_DOWNLOAD_SECURITY_HEADERS,
            )

        workspace_dir = f"{AGENT_WORKSPACES_DIR}/agent-{workspace_id}"
    except HTTPException:
        raise
    except Exception:
        return HTMLResponse(
            "<h1>401 UNAUTHORIZED: Token Parsing Failed.</h1>",
            status_code=401,
            headers=_DOWNLOAD_SECURITY_HEADERS,
        )

    if not filepath or "\x00" in filepath or "\\" in filepath:
        return HTMLResponse(
            "<h1>400 BAD REQUEST: Invalid File Path.</h1>",
            status_code=400,
            headers=_DOWNLOAD_SECURITY_HEADERS,
        )

    if filepath.startswith("/"):
        return HTMLResponse(
            "<h1>403 FORBIDDEN: Absolute File Paths Blocked.</h1>",
            status_code=403,
            headers=_DOWNLOAD_SECURITY_HEADERS,
        )

    real_base = os.path.realpath(workspace_dir)
    raw_target = os.path.abspath(os.path.join(workspace_dir, filepath))

    if _path_has_symlink_component(workspace_dir, raw_target):
        return HTMLResponse(
            "<h1>403 FORBIDDEN: Symlink Escape Blocked.</h1>",
            status_code=403,
            headers=_DOWNLOAD_SECURITY_HEADERS,
        )

    real_target = os.path.realpath(raw_target)
    try:
        inside_workspace = os.path.commonpath([real_base, real_target]) == real_base and real_target != real_base
    except ValueError:
        inside_workspace = False

    if not inside_workspace:
        return HTMLResponse(
            "<h1>403 FORBIDDEN: Path Traversal Detected.</h1>",
            status_code=403,
            headers=_DOWNLOAD_SECURITY_HEADERS,
        )

    rel_target = os.path.relpath(real_target, real_base).replace("\\", "/")
    if not _is_allowed_mode_b_download_relpath(rel_target):
        return HTMLResponse(
            "<h1>403 FORBIDDEN: File path is not in an allowlisted export directory.</h1>",
            status_code=403,
            headers=_DOWNLOAD_SECURITY_HEADERS,
        )

    purpose = str(payload.get("p") or "").strip()
    if purpose == "file-download":
        bound_aid = str(payload.get("aid") or "").strip()
        if bound_aid and bound_aid != agent_id:
            return HTMLResponse(
                "<h1>403 FORBIDDEN: Ticket agent mismatch.</h1>",
                status_code=403,
                headers=_DOWNLOAD_SECURITY_HEADERS,
            )
        bound_fp = str(payload.get("fp") or "").replace("\\", "/").strip().lstrip("/")
        if not bound_fp or bound_fp != rel_target:
            return HTMLResponse(
                "<h1>403 FORBIDDEN: Ticket file path mismatch.</h1>",
                status_code=403,
                headers=_DOWNLOAD_SECURITY_HEADERS,
            )

    if not os.path.isfile(real_target) or os.path.islink(real_target):
        return HTMLResponse(
            "<h1>404 NOT FOUND: File does not exist.</h1>",
            status_code=404,
            headers=_DOWNLOAD_SECURITY_HEADERS,
        )

    if purpose == "file-download":
        jti = str(payload.get("jti") or "").strip()
        exp_ts = float(payload.get("exp") or 0.0)
        if not consume_download_ticket_jti(jti, exp_ts):
            return HTMLResponse(
                "<h1>401 UNAUTHORIZED: Download ticket already consumed or expired.</h1>",
                status_code=401,
                headers=_DOWNLOAD_SECURITY_HEADERS,
            )

    filename = os.path.basename(real_target)
    return FileResponse(real_target, filename=filename, headers=_DOWNLOAD_SECURITY_HEADERS)


class SandboxEmailRelayRequest(BaseModel):
    to: str
    subject: str
    plain_text: str = ""
    html_text: str = ""


def _is_unproxied_sandbox_loopback(request: Request) -> bool:
    """Allow ONLY direct unproxied loopback calls; reject any tunnel/proxy headers (#233 / LD-038)."""
    if not request or not request.client:
        return False
    if request.client.host not in ("127.0.0.1", "::1", "testclient"):
        return False
    for hdr in ("cf-connecting-ip", "cf-ray", "x-forwarded-for", "x-real-ip", "cdn-loop"):
        if request.headers.get(hdr):
            return False
    host_hdr = (request.headers.get("host") or "").split(":")[0].strip().lower()
    return host_hdr in ("127.0.0.1", "localhost", "testserver", "::1", "[::1]")


def _send_sandbox_relay_mime(
    msg: MIMEMultipart, recipient: str, smtp_cfg: Mapping[str, str]
) -> None:
    host = smtp_cfg["LEADDEED_SMTP_HOST"]
    port = int(smtp_cfg["LEADDEED_SMTP_PORT"])
    user = smtp_cfg["LEADDEED_SMTP_USER"]
    password = smtp_cfg["LEADDEED_SMTP_PASS"]
    use_ssl = (
        smtp_cfg.get("LEADDEED_SMTP_SECURE", "").strip().lower() in ("1", "true", "yes")
        or port == 465
    )
    raw_from = smtp_cfg.get("LEADDEED_MAIL_FROM") or user
    envelope_from = parseaddr(raw_from)[1] or user
    ctx = ssl.create_default_context()
    if use_ssl:
        with smtplib.SMTP_SSL(host, port, context=ctx, timeout=20) as client:
            client.login(user, password)
            client.sendmail(envelope_from, [recipient], msg.as_string())
    else:
        with smtplib.SMTP(host, port, timeout=20) as client:
            client.ehlo()
            client.starttls(context=ctx)
            client.ehlo()
            client.login(user, password)
            client.sendmail(envelope_from, [recipient], msg.as_string())


@router.post("/api/sandbox/email-relay")
async def sandbox_email_relay(
    req: SandboxEmailRelayRequest,
    request: Request,
    authorization: str | None = Header(default=None),
):
    """Loopback-only HMAC-authenticated SMTP relay for customer bwrap sandboxes (#233)."""
    if not _is_unproxied_sandbox_loopback(request):
        raise HTTPException(
            status_code=403,
            detail="Forbidden: sandbox email relay is restricted to direct local loopback.",
        )

    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer relay token")

    raw_token = authorization[7:].strip()
    signing_secret = get_gateway_signing_secret()
    bound_operator_email = verify_sandbox_relay_token(raw_token, signing_secret)
    if not bound_operator_email:
        raise HTTPException(status_code=401, detail="Invalid sandbox relay token")

    raw_to = req.to or ""
    raw_subject = req.subject or ""
    if "\r" in raw_to or "\n" in raw_to or "\r" in raw_subject or "\n" in raw_subject:
        raise HTTPException(status_code=400, detail="Header newline characters are forbidden")

    requested_to = raw_to.strip().lower()
    if not requested_to or requested_to != bound_operator_email.lower():
        raise HTTPException(
            status_code=403,
            detail="Recipient override blocked: delivery locked to bound operator email",
        )

    subject = raw_subject.strip()
    if not subject or len(subject) > 500:
        raise HTTPException(status_code=400, detail="Subject is required and must be <= 500 chars")

    plain_text = req.plain_text or ""
    html_text = req.html_text or ""
    if not plain_text.strip() and not html_text.strip():
        raise HTTPException(status_code=400, detail="Email body cannot be empty")

    total_bytes = len(plain_text.encode("utf-8")) + len(html_text.encode("utf-8"))
    if total_bytes > SANDBOX_RELAY_MAX_BODY_BYTES:
        raise HTTPException(status_code=400, detail="Email body exceeds 512 KB limit")

    now = time.time()
    cutoff = now - SANDBOX_RELAY_WINDOW_S
    recent = [ts for ts in _sandbox_relay_timestamps.get(bound_operator_email, []) if ts > cutoff]
    if len(recent) >= SANDBOX_RELAY_MAX_PER_HOUR:
        _sandbox_relay_timestamps[bound_operator_email] = recent
        raise HTTPException(
            status_code=429,
            detail="Sandbox email relay rate limit exceeded (max 15 per hour)",
        )
    recent.append(now)
    _sandbox_relay_timestamps[bound_operator_email] = recent

    if not smtp_configured():
        raise HTTPException(status_code=503, detail="Host SMTP is not configured")

    smtp_cfg = smtp_values()
    from_addr = (smtp_cfg.get("LEADDEED_MAIL_FROM") or smtp_cfg["LEADDEED_SMTP_USER"]).strip()
    if "\r" in from_addr or "\n" in from_addr:
        raise HTTPException(status_code=500, detail="Invalid host LEADDEED_MAIL_FROM")

    parsed_from_addr = parseaddr(from_addr)[1] or smtp_cfg["LEADDEED_SMTP_USER"]
    msg_domain = parsed_from_addr.rsplit("@", 1)[-1].strip() if "@" in parsed_from_addr else None

    msg = MIMEMultipart("alternative")
    if plain_text:
        msg.attach(MIMEText(plain_text, "plain", "utf-8"))
    if html_text:
        msg.attach(MIMEText(html_text, "html", "utf-8"))
    msg["Subject"] = subject
    msg["From"] = from_addr
    msg["To"] = bound_operator_email
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=msg_domain)

    try:
        await asyncio.to_thread(_send_sandbox_relay_mime, msg, bound_operator_email, smtp_cfg)
    except Exception as exc:
        logger.error("Sandbox email relay delivery failed for %s: %s", bound_operator_email, exc)
        raise HTTPException(status_code=502, detail="SMTP relay delivery failed")

    return {"ok": True, "to": bound_operator_email}

