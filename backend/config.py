"""Live runtime configuration namespace for AIM-Connect (#352).

Keeping mutable runtime flags (like ENABLE_E2EE / E2EE_SECRET) in a shared module
namespace ensures `POST /api/settings/e2ee` updates take effect immediately across
all FastAPI routers and WebSocket handlers without requiring a server restart.
"""

from __future__ import annotations

import os
import sys

ENABLE_E2EE: bool = os.getenv("ENABLE_E2EE", "false").strip().lower() == "true"
E2EE_SECRET: str = os.getenv("E2EE_SECRET", "")


def validate_e2ee_secret_value(secret: str) -> str:
    """Validate E2EE secret before persisting to .env (#352, #376).

    Rejects CR/LF/NUL control characters, quotes, backslashes, `$`, and backticks
    to prevent `.env` line-injection, quoting escapes, or shell expansion.
    """
    val = "" if secret is None else str(secret)
    if any(ch in val for ch in ("\r", "\n", "\x00", '"', "'", "\\", "$", "`")):
        raise ValueError(
            "E2EE secret cannot contain newline, NUL, quote, backslash, '$', or backtick characters."
        )
    if len(val) > 512:
        raise ValueError("E2EE secret must be 512 characters or fewer.")
    return val


def set_e2ee_runtime(enabled: bool, secret: str) -> None:
    """Atomically update live E2EE state across config and already-imported modules (#352)."""
    global ENABLE_E2EE, E2EE_SECRET
    ENABLE_E2EE = bool(enabled and secret)
    E2EE_SECRET = secret or ""
    os.environ["ENABLE_E2EE"] = "true" if ENABLE_E2EE else "false"
    os.environ["E2EE_SECRET"] = E2EE_SECRET

    for mod_name in ("main", "routes_sessions", "ws_handler"):
        mod = sys.modules.get(mod_name)
        if mod is not None:
            setattr(mod, "ENABLE_E2EE", ENABLE_E2EE)
            setattr(mod, "E2EE_SECRET", E2EE_SECRET)
            if mod_name == "ws_handler":
                setattr(mod, "_INIT_WS_ENABLE_E2EE", ENABLE_E2EE)
                setattr(mod, "_INIT_WS_E2EE_SECRET", E2EE_SECRET)
