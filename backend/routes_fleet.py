import asyncio
import logging
from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse
from dashboard_jwt import verify_dashboard_jwt
from feature_flags import ALLOWED_PUBLIC_TUI_PURPOSES, is_public_tui_ws_enabled
from ws_handler import resolve_workspace_id_for_email, legacy_sanitize_email

router = APIRouter()
logger = logging.getLogger("aim-connect")

@router.delete("/api/fleet/sessions/{agent_id}")
async def delete_fleet_session(agent_id: str, token: str = Query(None)):
    if not token:
        return JSONResponse({"error": "Unauthorized"}, status_code=401)
        
    try:
        payload = verify_dashboard_jwt(token)
    except Exception as e:
        logger.error(f"Fleet delete error: {e}")
        return JSONResponse({"error": "Token parsing failed"}, status_code=401)

    if not is_public_tui_ws_enabled():
        return JSONResponse({"error": "Public TUI fleet routes are disabled"}, status_code=403)
    purpose = str(payload.get("p") or "").strip()
    if purpose and purpose not in ALLOWED_PUBLIC_TUI_PURPOSES:
        return JSONResponse({"error": "Token purpose not permitted for fleet TUI routes"}, status_code=403)
    if payload.get("ro") is True or str(payload.get("ro") or "").strip().lower() in ("1", "true", "yes"):
        return JSONResponse({"error": "Read-only token cannot delete sessions"}, status_code=403)

    try:
        from subscriber_billing_guard import aenforce_subscriber_entitlement

        email = str(payload["e"]).strip().lower()
        await aenforce_subscriber_entitlement(email, read_only=False)

        workspace_id = resolve_workspace_id_for_email(email)
        legacy_id = legacy_sanitize_email(email)
        allowed = list(dict.fromkeys([f"agent-{workspace_id}", f"agent-{legacy_id}"]))
        if not any(agent_id == b or agent_id.startswith(b + "-") for b in allowed):
            return JSONResponse({"error": "Unauthorized access to this agent"}, status_code=403)

        # Map frontend legacy agent_id → live tmux session prefix (op_*)
        kill_target = agent_id
        for leg, real in ((f"agent-{legacy_id}", f"agent-{workspace_id}"),):
            if leg != real and (agent_id == leg or agent_id.startswith(leg + "-")):
                kill_target = real + agent_id[len(leg):]
                break

        proc = await asyncio.create_subprocess_exec("tmux", "kill-session", "-t", kill_target)
        await proc.wait()
        # Also try the raw id if different (belt and suspenders)
        if kill_target != agent_id:
            await asyncio.create_subprocess_exec("tmux", "kill-session", "-t", agent_id)
        return {"status": "killed", "agent_id": kill_target}
    except Exception as e:
        if hasattr(e, "status_code") and hasattr(e, "detail"):
            return JSONResponse({"error": e.detail}, status_code=e.status_code)
        logger.error(f"Fleet delete error: {e}")
        return JSONResponse({"error": "Token parsing failed"}, status_code=401)

@router.get("/api/fleet/sessions/{agent_id}")
async def get_fleet_sessions(agent_id: str, token: str = Query(None)):
    if not token:
        return JSONResponse({"error": "Unauthorized"}, status_code=401)
        
    try:
        payload = verify_dashboard_jwt(token)
    except Exception:
        return JSONResponse({"error": "Token Parsing Failed"}, status_code=401)

    if not is_public_tui_ws_enabled():
        return JSONResponse({"error": "Public TUI fleet routes are disabled"}, status_code=403)
    purpose = str(payload.get("p") or "").strip()
    if purpose and purpose not in ALLOWED_PUBLIC_TUI_PURPOSES:
        return JSONResponse({"error": "Token purpose not permitted for fleet TUI routes"}, status_code=403)

    try:
        from subscriber_billing_guard import aenforce_subscriber_entitlement, is_truthy_ro_claim

        email = str(payload["e"]).strip().lower()
        await aenforce_subscriber_entitlement(email, read_only=is_truthy_ro_claim(payload))

        workspace_id = resolve_workspace_id_for_email(email)
        legacy_id = legacy_sanitize_email(email)
        allowed = list(dict.fromkeys([f"agent-{workspace_id}", f"agent-{legacy_id}"]))
        if agent_id not in allowed:
            return JSONResponse({"error": "Agent ID Mismatch"}, status_code=403)

        # Prefer registry workspace for live tmux naming
        session_prefix = f"agent-{workspace_id}"
    except Exception as e:
        if hasattr(e, "status_code") and hasattr(e, "detail"):
            return JSONResponse({"error": e.detail}, status_code=e.status_code)
        return JSONResponse({"error": "Token Parsing Failed"}, status_code=401)


    sessions = []
    proc = None
    try:
        proc = await asyncio.create_subprocess_exec(
            "tmux",
            "ls",
            "-F",
            "#{session_name}",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout_b, _ = await asyncio.wait_for(proc.communicate(), timeout=5.0)
    except asyncio.TimeoutError:
        if proc is not None and proc.returncode is None:
            try:
                proc.kill()
                await proc.wait()
            except Exception:
                pass
        return {"sessions": sessions}
    except Exception:
        return {"sessions": sessions}

    if proc.returncode == 0:
        for line in stdout_b.decode("utf-8", errors="ignore").splitlines():
            # Match only sub-sessions like agent-{id}-chat-123, exclude primary harness session
            if line and line.startswith(f"{session_prefix}-"):
                sub_id_part = line[len(f"{session_prefix}-"):]
                # A regular session is just 'harness' (no hyphens). A sub-session is 'harness-subid' (has hyphen).
                if "-" in sub_id_part and sub_id_part not in ["admin-cli", "google-ai", "google-news", "google-web"]:
                    sessions.append({"id": sub_id_part, "full_name": line})
                
    return {"sessions": sessions}
