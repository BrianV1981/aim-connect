"""Inbound Agent Email security & verification engine (#378).

Implements the 5 mandatory guardrails for `@agents.<domain>` Cloudflare Email Worker webhooks:
1. Constant-time HMAC-SHA256 verification against dedicated `AIM_INBOUND_EMAIL_WEBHOOK_SECRET`
   (must be distinct from `AIM_GATEWAY_SIGNING_SECRET`), 300s timestamp skew guard, & SQLite replay dedup.
2. Mail-loop & bounce storm breaker (`MAIL FROM: <>`, `Auto-Submitted`, `Precedence: bulk|junk|list|auto_reply`,
   `X-Auto-Response-Suppress`, and self-originating `@agents.<domain>` / parent / `AIM_MAIL_FROM` addresses).
3. Strict single-address RFC 5322 `From:` parsing + cryptographic domain alignment (`dmarc=pass`, OR
   `From:`-aligned `dkim=pass`, OR `From:`-aligned `spf=pass`) + verified `seat_email` lock.
4. Zero-LLM-invocation `reject` (`403`) or `quarantine` (`202` into `0600` SQLite table) for unverified mail.
5. Per-seat hourly inbound email rate limiting (`AIM_INBOUND_EMAIL_MAX_PER_HOUR`, default `10/hr`) and
   header-injection-safe outbound `Reply-To` / `In-Reply-To` / `References` threading helpers.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import sqlite3
import threading
import time
from email.utils import getaddresses, parseaddr
from pathlib import Path
from typing import Any, Mapping

from fastapi import HTTPException

from feature_flags import PLACEHOLDER_GATEWAY_SECRETS
from sandbox_smtp import get_gateway_signing_secret, smtp_values

_STATE_DB_LOCK = threading.Lock()
DEFAULT_MAX_SKEW_S = 300
DEFAULT_INBOUND_MAX_PER_HOUR = 10
INBOUND_RATE_WINDOW_S = 3600.0
OUTBOUND_SEND_RETENTION_S = 30 * 86400.0
INBOUND_STATUS_PROCESSING = "processing"
INBOUND_STATUS_COMPLETED = "completed"
INBOUND_STATUS_FAILED_BEFORE_SEND = "failed_before_send"
INBOUND_STATUS_SENT_UNCERTAIN = "sent_uncertain"
OUTBOUND_STATUS_PENDING = "pending"
OUTBOUND_STATUS_SENT = "sent"
OUTBOUND_STATUS_FAILED = "failed"
OUTBOUND_STATUS_UNCERTAIN = "uncertain"
_SAFE_OP_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,96}$")
_SAFE_MSG_ID_TOKEN_RE = re.compile(r"<[^<>\r\n\s]{1,280}>")
_LOOP_LOCALPARTS = frozenset(
    {"mailer-daemon", "postmaster", "noreply", "no-reply", "do-not-reply", "donotreply", "bounces", "bounce"}
)
_LOOP_PRECEDENCE_VALUES = frozenset({"bulk", "junk", "list", "auto_reply", "auto-reply"})


def get_inbound_webhook_secret(environ: Mapping[str, str] | None = None) -> str:
    """Return dedicated AIM_INBOUND_EMAIL_WEBHOOK_SECRET, failing closed if missing or identical to gateway JWT secret."""
    src = os.environ if environ is None else environ
    sec = (src.get("AIM_INBOUND_EMAIL_WEBHOOK_SECRET") or "").strip()
    if not sec or sec in PLACEHOLDER_GATEWAY_SECRETS or len(sec) < 24:
        raise HTTPException(
            status_code=503,
            detail="Inbound email webhook secret (AIM_INBOUND_EMAIL_WEBHOOK_SECRET) is not configured.",
        )
    gw_sec = get_gateway_signing_secret(src)
    if gw_sec and hmac.compare_digest(sec.encode("utf-8"), gw_sec.encode("utf-8")):
        raise HTTPException(
            status_code=503,
            detail="AIM_INBOUND_EMAIL_WEBHOOK_SECRET must be distinct from AIM_GATEWAY_SIGNING_SECRET.",
        )
    return sec


def get_inbound_email_domain(environ: Mapping[str, str] | None = None) -> str:
    src = os.environ if environ is None else environ
    return (src.get("AIM_INBOUND_EMAIL_DOMAIN") or "").strip().lower().lstrip("@")


def build_seat_inbound_address(operator_id: str, environ: Mapping[str, str] | None = None) -> str:
    """Return `joshua+<operator_id>@<AIM_INBOUND_EMAIL_DOMAIN>` when inbound email domain is configured."""
    dom = get_inbound_email_domain(environ)
    clean_op = re.sub(r"[^a-zA-Z0-9_-]", "_", (operator_id or "").strip())
    if not dom or not clean_op:
        return ""
    return f"joshua+{clean_op}@{dom}"


def sanitize_header_value(raw: str, max_len: int = 280) -> str:
    return re.sub(r"[\r\n\x00]+", " ", str(raw or "")).strip()[:max_len]


def build_threaded_reply_headers(
    *,
    operator_id: str,
    incoming_subject: str,
    incoming_message_id: str,
    incoming_references: str,
    environ: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Construct sanitized Subject, Reply-To, In-Reply-To, References, & Auto-Submitted headers (#378)."""
    clean_subj = sanitize_header_value(incoming_subject, max_len=220) or "J.O.S.H.U.A. Territory Inquiry"
    if not re.match(r"^re\s*:", clean_subj, flags=re.IGNORECASE):
        reply_subj = f"Re: {clean_subj}"
    else:
        reply_subj = clean_subj

    out: dict[str, str] = {
        "Subject": reply_subj[:250],
        "Auto-Submitted": "auto-replied",
    }
    seat_inbox = build_seat_inbound_address(operator_id, environ)
    if seat_inbox:
        out["Reply-To"] = seat_inbox

    msg_ids_in = _SAFE_MSG_ID_TOKEN_RE.findall(sanitize_header_value(incoming_message_id, 300))
    ref_ids = _SAFE_MSG_ID_TOKEN_RE.findall(sanitize_header_value(incoming_references, 1500))
    if msg_ids_in:
        in_reply_to = msg_ids_in[0]
        out["In-Reply-To"] = in_reply_to
        merged_refs = list(dict.fromkeys([*ref_ids[-8:], in_reply_to]))
        out["References"] = " ".join(merged_refs)
    elif ref_ids:
        out["References"] = " ".join(list(dict.fromkeys(ref_ids[-8:])))
    return out


def verify_webhook_hmac_signature(
    *,
    raw_body: bytes,
    timestamp_header: str,
    signature_header: str,
    environ: Mapping[str, str] | None = None,
    now: float | None = None,
) -> None:
    """Verify X-AIM-Email-Timestamp (±300s) and constant-time HMAC-SHA256 X-AIM-Email-Signature (#378)."""
    secret = get_inbound_webhook_secret(environ)
    src = os.environ if environ is None else environ
    try:
        max_skew = max(30, int(src.get("AIM_INBOUND_EMAIL_MAX_SKEW_S") or DEFAULT_MAX_SKEW_S))
    except ValueError:
        max_skew = DEFAULT_MAX_SKEW_S

    ts_raw = (timestamp_header or "").strip()
    sig_raw = (signature_header or "").strip()
    if not ts_raw or not sig_raw.startswith("sha256="):
        raise HTTPException(status_code=401, detail="Missing webhook signature or timestamp.")
    try:
        ts_val = int(ts_raw)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail="Invalid webhook timestamp.") from exc

    cur_now = time.time() if now is None else now
    if abs(cur_now - ts_val) > max_skew:
        raise HTTPException(status_code=401, detail="Stale webhook timestamp outside allowed window.")

    supplied_hex = sig_raw[len("sha256=") :].strip().lower()
    signing_input = ts_raw.encode("utf-8") + b"." + raw_body
    expected_hex = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).hexdigest().lower()
    if not hmac.compare_digest(supplied_hex, expected_hex):
        raise HTTPException(status_code=401, detail="Invalid webhook HMAC signature.")


def _open_inbound_state_db(auth_state_dir: str | Path) -> sqlite3.Connection:
    base_dir = Path(auth_state_dir).resolve()
    base_dir.mkdir(parents=True, exist_ok=True)
    db_path = base_dir / "inbound_email_state.db"
    is_new = not db_path.exists()
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    try:
        os.chmod(db_path, 0o600)
    except OSError:
        if is_new:
            pass
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS processed_inbound_emails (
            dedup_key TEXT PRIMARY KEY,
            message_sha256 TEXT NOT NULL,
            message_id TEXT NOT NULL,
            received_at REAL NOT NULL,
            status TEXT NOT NULL DEFAULT 'completed',
            updated_at REAL NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_processed_inbound_ts
            ON processed_inbound_emails(received_at);

        CREATE TABLE IF NOT EXISTS inbound_seat_rate_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            seat_email TEXT NOT NULL,
            created_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_inbound_rate_seat_ts
            ON inbound_seat_rate_events(seat_email, created_at);

        CREATE TABLE IF NOT EXISTS quarantine_emails (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            received_at REAL NOT NULL,
            envelope_from TEXT NOT NULL,
            header_from TEXT NOT NULL,
            recipient TEXT NOT NULL,
            subject TEXT NOT NULL,
            auth_results TEXT NOT NULL,
            reason TEXT NOT NULL,
            plain_excerpt TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS outbound_email_sends (
            send_key TEXT PRIMARY KEY,
            seat_email TEXT NOT NULL,
            context_id TEXT NOT NULL,
            step_key TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('pending','sent','failed','uncertain')),
            message_id TEXT NOT NULL DEFAULT '',
            error TEXT NOT NULL DEFAULT '',
            attempts INTEGER NOT NULL DEFAULT 1,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_outbound_email_updated
            ON outbound_email_sends(updated_at);
        """
    )
    existing_cols = {
        str(row[1]) for row in conn.execute("PRAGMA table_info(processed_inbound_emails)").fetchall()
    }
    if "status" not in existing_cols:
        conn.execute(
            "ALTER TABLE processed_inbound_emails ADD COLUMN status TEXT NOT NULL DEFAULT 'completed'"
        )
    if "updated_at" not in existing_cols:
        conn.execute(
            "ALTER TABLE processed_inbound_emails ADD COLUMN updated_at REAL NOT NULL DEFAULT 0"
        )
    if "status" not in existing_cols or "updated_at" not in existing_cols:
        conn.commit()
    try:
        os.chmod(db_path, 0o600)
    except OSError:
        pass
    return conn


def _inbound_dedup_keys(
    message_sha256: str,
    message_id: str,
    recipient: str,
) -> tuple[list[str], str, str, str]:
    clean_sha = (message_sha256 or "").strip().lower()[:128]
    clean_mid = (message_id or "").strip()[:300]
    clean_rcpt = (recipient or "").strip().lower()[:254]
    keys: list[str] = []
    if clean_sha:
        keys.append(f"sha256:{clean_sha}")
    if clean_mid:
        keys.append(f"msgid:{clean_rcpt}:{clean_mid}")
    return keys, clean_sha, clean_mid, clean_rcpt


def check_and_record_replay_dedup(
    auth_state_dir: str | Path,
    *,
    message_sha256: str,
    message_id: str,
    recipient: str,
    now: float | None = None,
) -> bool:
    """Claim fresh inbound work (`processing`) or allow retry only after `failed_before_send`."""
    cur_now = time.time() if now is None else now
    keys, clean_sha, clean_mid, _clean_rcpt = _inbound_dedup_keys(message_sha256, message_id, recipient)
    if not keys:
        return False

    with _STATE_DB_LOCK:
        conn = _open_inbound_state_db(auth_state_dir)
        try:
            conn.execute("DELETE FROM processed_inbound_emails WHERE received_at < ?", (cur_now - 7 * 86400,))
            placeholders = ",".join("?" for _ in keys)
            rows = conn.execute(
                f"SELECT dedup_key, status FROM processed_inbound_emails WHERE dedup_key IN ({placeholders})",
                tuple(keys),
            ).fetchall()
            if rows:
                statuses = {str(row[1]) for row in rows}
                if statuses == {INBOUND_STATUS_FAILED_BEFORE_SEND}:
                    conn.execute(
                        f"UPDATE processed_inbound_emails SET status = ?, updated_at = ?, received_at = ? "
                        f"WHERE dedup_key IN ({placeholders})",
                        (INBOUND_STATUS_PROCESSING, cur_now, cur_now, *keys),
                    )
                    existing_keys = {str(row[0]) for row in rows}
                    for k in keys:
                        if k not in existing_keys:
                            conn.execute(
                                "INSERT INTO processed_inbound_emails "
                                "(dedup_key, message_sha256, message_id, received_at, status, updated_at) "
                                "VALUES (?, ?, ?, ?, ?, ?)",
                                (k, clean_sha, clean_mid, cur_now, INBOUND_STATUS_PROCESSING, cur_now),
                            )
                    conn.commit()
                    return True
                conn.commit()
                return False
            for k in keys:
                conn.execute(
                    "INSERT INTO processed_inbound_emails "
                    "(dedup_key, message_sha256, message_id, received_at, status, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (k, clean_sha, clean_mid, cur_now, INBOUND_STATUS_PROCESSING, cur_now),
                )
            conn.commit()
            return True
        finally:
            conn.close()


def mark_inbound_email_state(
    auth_state_dir: str | Path,
    *,
    message_sha256: str,
    message_id: str,
    recipient: str,
    status: str,
    now: float | None = None,
) -> None:
    """Update inbound processing state for all dedup keys of one message."""
    if status not in {
        INBOUND_STATUS_PROCESSING,
        INBOUND_STATUS_COMPLETED,
        INBOUND_STATUS_FAILED_BEFORE_SEND,
        INBOUND_STATUS_SENT_UNCERTAIN,
    }:
        raise ValueError(f"Unknown inbound email state: {status!r}")
    keys, _sha, _mid, _rcpt = _inbound_dedup_keys(message_sha256, message_id, recipient)
    if not keys:
        return
    cur_now = time.time() if now is None else now
    with _STATE_DB_LOCK:
        conn = _open_inbound_state_db(auth_state_dir)
        try:
            placeholders = ",".join("?" for _ in keys)
            conn.execute(
                f"UPDATE processed_inbound_emails SET status = ?, updated_at = ? "
                f"WHERE dedup_key IN ({placeholders})",
                (status, cur_now, *keys),
            )
            conn.commit()
        finally:
            conn.close()


def derive_outbound_send_key(seat_email: str, context_id: str, step_key: str) -> str:
    """Return a deterministic idempotency key for one logical outbound email send."""
    material = "\x00".join(
        [
            (seat_email or "").strip().lower()[:254],
            (context_id or "").strip()[:256],
            (step_key or "").strip()[:256],
        ]
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def reserve_outbound_email_send(
    auth_state_dir: str | Path,
    *,
    seat_email: str,
    context_id: str,
    step_key: str,
    now: float | None = None,
) -> dict[str, Any]:
    """Atomically reserve one outbound send; never auto-resend pending/sent/uncertain work."""
    clean_seat = (seat_email or "").strip().lower()[:254]
    clean_ctx = (context_id or "").strip()[:256]
    clean_step = (step_key or "").strip()[:256]
    if not clean_seat or not clean_ctx or not clean_step:
        return {
            "allowed": False,
            "send_key": "",
            "status": OUTBOUND_STATUS_FAILED,
            "message_id": "",
            "error": "missing_idempotency_context",
        }
    cur_now = time.time() if now is None else now
    send_key = derive_outbound_send_key(clean_seat, clean_ctx, clean_step)
    with _STATE_DB_LOCK:
        conn = _open_inbound_state_db(auth_state_dir)
        try:
            conn.execute(
                "DELETE FROM outbound_email_sends WHERE updated_at < ?",
                (cur_now - OUTBOUND_SEND_RETENTION_S,),
            )
            row = conn.execute(
                "SELECT status, message_id, error FROM outbound_email_sends WHERE send_key = ?",
                (send_key,),
            ).fetchone()
            if row is not None:
                status = str(row[0])
                if status == OUTBOUND_STATUS_FAILED:
                    conn.execute(
                        "UPDATE outbound_email_sends "
                        "SET status = ?, error = '', attempts = attempts + 1, updated_at = ? "
                        "WHERE send_key = ?",
                        (OUTBOUND_STATUS_PENDING, cur_now, send_key),
                    )
                    conn.commit()
                    return {
                        "allowed": True,
                        "send_key": send_key,
                        "status": OUTBOUND_STATUS_PENDING,
                        "message_id": str(row[1] or ""),
                        "error": "",
                    }
                conn.commit()
                return {
                    "allowed": False,
                    "send_key": send_key,
                    "status": status,
                    "message_id": str(row[1] or ""),
                    "error": str(row[2] or ""),
                }
            conn.execute(
                "INSERT INTO outbound_email_sends "
                "(send_key, seat_email, context_id, step_key, status, message_id, error, "
                "attempts, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, '', '', 1, ?, ?)",
                (
                    send_key,
                    clean_seat,
                    clean_ctx,
                    clean_step,
                    OUTBOUND_STATUS_PENDING,
                    cur_now,
                    cur_now,
                ),
            )
            conn.commit()
            return {
                "allowed": True,
                "send_key": send_key,
                "status": OUTBOUND_STATUS_PENDING,
                "message_id": "",
                "error": "",
            }
        finally:
            conn.close()


def mark_outbound_email_send(
    auth_state_dir: str | Path,
    *,
    send_key: str,
    status: str,
    message_id: str = "",
    error: str = "",
    now: float | None = None,
) -> None:
    """Persist final/ambiguous state for a reserved outbound email send."""
    if status not in {
        OUTBOUND_STATUS_PENDING,
        OUTBOUND_STATUS_SENT,
        OUTBOUND_STATUS_FAILED,
        OUTBOUND_STATUS_UNCERTAIN,
    }:
        raise ValueError(f"Unknown outbound email state: {status!r}")
    if not send_key:
        return
    cur_now = time.time() if now is None else now
    with _STATE_DB_LOCK:
        conn = _open_inbound_state_db(auth_state_dir)
        try:
            conn.execute(
                "UPDATE outbound_email_sends "
                "SET status = ?, message_id = ?, error = ?, updated_at = ? "
                "WHERE send_key = ?",
                (
                    status,
                    sanitize_header_value(message_id, 300),
                    sanitize_header_value(error, 300),
                    cur_now,
                    send_key,
                ),
            )
            conn.commit()
        finally:
            conn.close()


def quarantine_unverified_email(
    auth_state_dir: str | Path,
    *,
    envelope_from: str,
    header_from: str,
    recipient: str,
    subject: str,
    auth_results: str,
    reason: str,
    plain_body: str,
    now: float | None = None,
) -> None:
    cur_now = time.time() if now is None else now
    with _STATE_DB_LOCK:
        conn = _open_inbound_state_db(auth_state_dir)
        try:
            conn.execute("DELETE FROM quarantine_emails WHERE received_at < ?", (cur_now - 30 * 86400,))
            conn.execute(
                """
                INSERT INTO quarantine_emails
                    (received_at, envelope_from, header_from, recipient, subject, auth_results, reason, plain_excerpt)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cur_now,
                    sanitize_header_value(envelope_from, 254),
                    sanitize_header_value(header_from, 254),
                    sanitize_header_value(recipient, 254),
                    sanitize_header_value(subject, 220),
                    sanitize_header_value(auth_results, 600),
                    sanitize_header_value(reason, 220),
                    str(plain_body or "")[:2000],
                ),
            )
            conn.commit()
        finally:
            conn.close()


def check_and_increment_inbound_rate_limit(
    auth_state_dir: str | Path,
    seat_email: str,
    *,
    environ: Mapping[str, str] | None = None,
    now: float | None = None,
) -> bool:
    src = os.environ if environ is None else environ
    try:
        max_per_hr = max(1, int(src.get("AIM_INBOUND_EMAIL_MAX_PER_HOUR") or DEFAULT_INBOUND_MAX_PER_HOUR))
    except ValueError:
        max_per_hr = DEFAULT_INBOUND_MAX_PER_HOUR
    cur_now = time.time() if now is None else now
    clean_seat = seat_email.strip().lower()
    with _STATE_DB_LOCK:
        conn = _open_inbound_state_db(auth_state_dir)
        try:
            conn.execute("DELETE FROM inbound_seat_rate_events WHERE created_at < ?", (cur_now - INBOUND_RATE_WINDOW_S,))
            cnt_row = conn.execute(
                "SELECT COUNT(*) FROM inbound_seat_rate_events WHERE seat_email = ? AND created_at >= ?",
                (clean_seat, cur_now - INBOUND_RATE_WINDOW_S),
            ).fetchone()
            cnt = int(cnt_row[0] or 0) if cnt_row else 0
            if cnt >= max_per_hr:
                conn.commit()
                return False
            conn.execute(
                "INSERT INTO inbound_seat_rate_events (seat_email, created_at) VALUES (?, ?)",
                (clean_seat, cur_now),
            )
            conn.commit()
            return True
        finally:
            conn.close()


def parse_single_rfc5322_address(raw_header: str) -> str | None:
    """Parse strictly ONE valid RFC 5322 email address; reject empty or multi-From smuggling."""
    raw = (raw_header or "").strip()
    if not raw or "\r" in raw or "\n" in raw:
        return None
    addrs = [addr.strip().lower() for _name, addr in getaddresses([raw]) if addr and addr.strip()]
    if len(addrs) != 1:
        return None
    addr = addrs[0]
    if addr.count("@") != 1:
        return None
    local, dom = addr.split("@", 1)
    if not local or not dom or "." not in dom or " " in addr:
        return None
    return addr


def detect_mail_loop_or_bounce(
    *,
    envelope_from: str,
    headers: Mapping[str, Any],
    environ: Mapping[str, str] | None = None,
) -> str | None:
    """Return non-empty reason string if message is a DSN bounce, auto-reply, bulk mail, or self-originating loop."""
    norm_headers = {str(k).lower().strip(): str(v or "").strip() for k, v in (headers or {}).items()}
    env_raw = (envelope_from or "").strip()
    if not env_raw or env_raw == "<>":
        return "empty_envelope_bounce"

    env_addr = parseaddr(env_raw)[1].strip().lower()
    if not env_addr or "@" not in env_addr:
        return "invalid_envelope_sender"
    if env_addr.split("@", 1)[0] in _LOOP_LOCALPARTS:
        return "daemon_or_noreply_envelope"

    raw_from = norm_headers.get("from", "")
    parsed_from = parseaddr(raw_from)[1].strip().lower()
    if parsed_from and "@" in parsed_from and parsed_from.split("@", 1)[0] in _LOOP_LOCALPARTS:
        return "daemon_or_noreply_header_from"

    auto_sub = norm_headers.get("auto-submitted", "").lower()
    if auto_sub and auto_sub != "no":
        return f"auto_submitted:{auto_sub}"

    precedence = norm_headers.get("precedence", "").lower()
    if precedence in _LOOP_PRECEDENCE_VALUES:
        return f"precedence:{precedence}"

    if norm_headers.get("x-auto-response-suppress", ""):
        return "x_auto_response_suppress"

    inbound_dom = get_inbound_email_domain(environ)
    self_domains: set[str] = set()
    if inbound_dom:
        self_domains.add(inbound_dom)
        parts = inbound_dom.split(".")
        if len(parts) >= 3 and parts[0] == "agents":
            self_domains.add(".".join(parts[1:]))

    smtp_cfg = smtp_values(environ)
    outbound_from = parseaddr(smtp_cfg.get("LEADDEED_MAIL_FROM") or smtp_cfg.get("LEADDEED_SMTP_USER") or "")[1].strip().lower()

    for cand in (env_addr, parsed_from):
        if not cand or "@" not in cand:
            continue
        if outbound_from and cand == outbound_from:
            return "self_outbound_sender"
        cand_dom = cand.rsplit("@", 1)[1]
        if cand_dom in self_domains:
            return f"self_domain:{cand_dom}"

    return None


def domains_align(authenticated_domain: str, header_from_domain: str) -> bool:
    """RFC 7489 relaxed domain alignment between authenticated domain and RFC 5322 From domain."""
    auth_d = (authenticated_domain or "").strip().lower().lstrip("@").rstrip(".")
    from_d = (header_from_domain or "").strip().lower().lstrip("@").rstrip(".")
    if not auth_d or not from_d or "." not in auth_d or "." not in from_d:
        return False
    if auth_d == from_d:
        return True
    # Subdomain alignment only when the shared parent has >= 2 labels (never match bare `.com`)
    if auth_d.endswith("." + from_d) and from_d.count(".") >= 1:
        return True
    if from_d.endswith("." + auth_d) and auth_d.count(".") >= 1:
        return True
    return False


def verify_aligned_email_authentication(
    *,
    header_from_email: str,
    envelope_from: str,
    authentication_results: str,
) -> tuple[bool, str]:
    """Verify cryptographic DMARC, From-aligned DKIM, or From-aligned SPF pass (#378 Guardrail 2.2)."""
    if "@" not in (header_from_email or ""):
        return False, "invalid_header_from"
    from_domain = header_from_email.rsplit("@", 1)[1].strip().lower()
    auth_res = (authentication_results or "").strip()
    if not auth_res:
        return False, "missing_authentication_results"

    clauses = [c.strip() for c in auth_res.split(";") if c.strip()]
    # 1. Check dmarc=pass (aligned by definition; verify header.from if explicitly annotated)
    for clause in clauses:
        if re.search(r"\bdmarc\s*=\s*pass\b", clause, flags=re.IGNORECASE):
            m_hf = re.search(r"\bheader\.from\s*=\s*([^\s;]+)", clause, flags=re.IGNORECASE)
            if not m_hf or domains_align(m_hf.group(1), from_domain):
                return True, "dmarc_pass"

    # 2. Check aligned dkim=pass (requires explicit header.d= or header.i= matching from_domain)
    for clause in clauses:
        if re.search(r"\bdkim\s*=\s*pass\b", clause, flags=re.IGNORECASE):
            m_hd = re.search(r"\bheader\.d\s*=\s*([^\s;]+)", clause, flags=re.IGNORECASE)
            m_hi = re.search(r"\bheader\.i\s*=\s*[^\s;@]*@([^\s;]+)", clause, flags=re.IGNORECASE)
            dkim_dom = m_hd.group(1) if m_hd else (m_hi.group(1) if m_hi else "")
            if dkim_dom and domains_align(dkim_dom, from_domain):
                return True, "aligned_dkim_pass"

    # 3. Check aligned spf=pass (envelope MAIL FROM domain AND optional smtp.mailfrom must align with from_domain)
    env_addr = parseaddr(envelope_from or "")[1].strip().lower()
    env_dom = env_addr.rsplit("@", 1)[1] if "@" in env_addr else ""
    for clause in clauses:
        if re.search(r"\bspf\s*=\s*pass\b", clause, flags=re.IGNORECASE):
            m_mf = re.search(r"\bsmtp\.mailfrom\s*=\s*([^\s;]+)", clause, flags=re.IGNORECASE)
            spf_dom = ""
            if m_mf:
                raw_mf = m_mf.group(1).strip().lower()
                spf_dom = raw_mf.rsplit("@", 1)[1] if "@" in raw_mf else raw_mf
            eff_spf_dom = spf_dom or env_dom
            if eff_spf_dom and env_dom and domains_align(env_dom, from_domain) and domains_align(eff_spf_dom, from_domain):
                return True, "aligned_spf_pass"

    return False, "unaligned_or_failed_spf_dkim_dmarc"


def _read_authoritative_seat_emails(
    ws_dir: Path,
    operator_id: str,
    auth_state_dir: str | Path,
) -> tuple[str, set[str]]:
    """Return `(primary_seat_email, allowed_sender_emails)` from server-controlled files only (never LLM-writable files)."""
    primary_email = ""
    allowed: set[str] = set()

    # 1. Server-managed allowlist in AUTH_STATE_DIR/inbound_seat_allowlist.json (outside ws_dir)
    allowlist_file = Path(auth_state_dir).resolve() / "inbound_seat_allowlist.json"
    if allowlist_file.is_file():
        try:
            data = json.loads(allowlist_file.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get(operator_id), dict):
                entry = data[operator_id]
                se = str(entry.get("seat_email") or "").strip().lower()
                if se and "@" in se:
                    primary_email = se
                    allowed.add(se)
                for extra in entry.get("allowed_senders") or []:
                    ex_clean = str(extra or "").strip().lower()
                    if ex_clean and "@" in ex_clean:
                        allowed.add(ex_clean)
        except Exception:
            pass

    # 2. Provisioned workspace .env (`OPERATOR_EMAIL=...` written by provisioning ETL; LLM has no tool to write .env)
    ws_env = ws_dir / ".env"
    if ws_env.is_file() and not ws_env.is_symlink():
        try:
            for line in ws_env.read_text(encoding="utf-8", errors="ignore").splitlines():
                s = line.strip()
                if s.startswith("OPERATOR_EMAIL="):
                    val = s.split("=", 1)[1].strip().strip("\"'").lower()
                    if val and "@" in val:
                        if not primary_email:
                            primary_email = val
                        allowed.add(val)
        except Exception:
            pass

    # 3. Fallback: active conversations.db seat_email (populated by JWT-authenticated web sessions)
    conv_db = ws_dir / "conversations.db"
    if not primary_email and conv_db.is_file() and not conv_db.is_symlink():
        try:
            conn = sqlite3.connect(f"file:{conv_db}?mode=ro", uri=True, timeout=3.0)
            try:
                row = conn.execute(
                    "SELECT seat_email FROM threads WHERE operator_id = ? AND seat_email LIKE '%@%' ORDER BY updated_at DESC LIMIT 1",
                    (operator_id,),
                ).fetchone()
                if row and row[0]:
                    se = str(row[0]).strip().lower()
                    primary_email = se
                    allowed.add(se)
            finally:
                conn.close()
        except Exception:
            pass

    return primary_email, allowed


def resolve_verified_target_seat(
    *,
    recipient_address: str,
    verified_from_email: str,
    workspaces_root: Path,
    auth_state_dir: str | Path,
    resolve_wid_fn,
    environ: Mapping[str, str] | None = None,
) -> tuple[str, Path, str] | None:
    """Resolve `(operator_id, ws_dir, primary_seat_email)` ONLY when `verified_from_email` is authorized for that seat."""
    rcpt = parseaddr(recipient_address or "")[1].strip().lower()
    if not rcpt or "@" not in rcpt:
        return None
    local_part, rcpt_dom = rcpt.split("@", 1)
    expected_dom = get_inbound_email_domain(environ)
    if expected_dom and rcpt_dom != expected_dom:
        return None

    candidate_op_id = ""
    if "+" in local_part:
        prefix, tag = local_part.split("+", 1)
        if prefix in ("joshua", "analyst", "agent") and _SAFE_OP_ID_RE.fullmatch(tag):
            candidate_op_id = tag[len("agent-") :] if tag.startswith("agent-") else tag
    elif local_part in ("joshua", "analyst"):
        # Catch-all joshua@agents.<domain>: resolve directly from verified From email
        candidate_op_id = re.sub(r"[^a-zA-Z0-9_-]", "_", resolve_wid_fn(verified_from_email) or "")
    elif _SAFE_OP_ID_RE.fullmatch(local_part):
        candidate_op_id = local_part[len("agent-") :] if local_part.startswith("agent-") else local_part

    if not candidate_op_id or ".." in candidate_op_id:
        return None

    real_root = workspaces_root.resolve()
    ws_dir = (real_root / f"agent-{candidate_op_id}").resolve()
    if not ws_dir.is_relative_to(real_root) or not ws_dir.is_dir():
        return None

    primary_seat_email, allowed_senders = _read_authoritative_seat_emails(ws_dir, candidate_op_id, auth_state_dir)
    if not primary_seat_email or verified_from_email.lower() not in allowed_senders:
        return None

    return candidate_op_id, ws_dir, primary_seat_email
