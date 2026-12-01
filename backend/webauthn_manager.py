import base64
import json
import logging
import os
import tempfile
import threading
import time
from typing import Dict, List, Optional, Tuple

_WEBAUTHN_LOCK = threading.RLock()
from webauthn import generate_registration_options, verify_registration_response
from webauthn import generate_authentication_options, verify_authentication_response
from webauthn.helpers.structs import RegistrationCredential, AuthenticationCredential, PublicKeyCredentialDescriptor
from webauthn.helpers.options_to_json import options_to_json

logger = logging.getLogger("aim-connect")
_BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
_AUTH_STATE_DIR = os.path.abspath(os.environ.get("AIM_AUTH_DIR", "").strip() or _BACKEND_DIR)
if _AUTH_STATE_DIR != _BACKEND_DIR:
    os.makedirs(_AUTH_STATE_DIR, mode=0o700, exist_ok=True)
WEBAUTHN_DB = os.environ.get("WEBAUTHN_DB", "").strip() or os.path.join(_AUTH_STATE_DIR, "webauthn.json")
RP_NAME = "AIM Connect"
CHALLENGE_TTL_S = 60.0
MAX_PENDING_CHALLENGES = 128


def _normalize_b64url(val: str) -> str:
    return (val or "").strip().replace("+", "-").replace("/", "_").rstrip("=")


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _extract_client_challenge_b64(response_json: dict) -> str:
    """Extract normalized base64url challenge from WebAuthn response.clientDataJSON (#349)."""
    if not isinstance(response_json, dict):
        return ""
    inner = response_json.get("response")
    raw_cdj = ""
    if isinstance(inner, dict):
        raw_cdj = str(inner.get("clientDataJSON") or "").strip()
    if not raw_cdj:
        raw_cdj = str(response_json.get("clientDataJSON") or "").strip()
    if not raw_cdj:
        return ""
    try:
        norm = _normalize_b64url(raw_cdj)
        padded = norm + "=" * (-len(norm) % 4)
        decoded = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
        if isinstance(decoded, dict) and isinstance(decoded.get("challenge"), str):
            return _normalize_b64url(decoded["challenge"])
    except Exception:
        return ""
    return ""


class WebAuthnManager:
    def __init__(self):
        # Keyed by (user_name, challenge_b64url) -> (challenge_bytes, issued_at_epoch) (#349)
        self.challenges: Dict[Tuple[str, str], Tuple[bytes, float]] = {}
        self.load_db()

    def _evict_challenges(self, now: float) -> None:
        expired = [
            key for key, (_, issued_at) in list(self.challenges.items())
            if now - issued_at > CHALLENGE_TTL_S
        ]
        for key in expired:
            self.challenges.pop(key, None)
        while len(self.challenges) >= MAX_PENDING_CHALLENGES:
            oldest_key = min(self.challenges.keys(), key=lambda k: self.challenges[k][1])
            self.challenges.pop(oldest_key, None)

    def _store_challenge(self, user_name: str, challenge_bytes: bytes) -> None:
        now = time.time()
        self._evict_challenges(now)
        chal_b64 = _b64url_encode(challenge_bytes)
        self.challenges[(user_name, chal_b64)] = (challenge_bytes, now)

    def _consume_challenge(self, user_name: str, response_json: dict) -> Optional[bytes]:
        now = time.time()
        self._evict_challenges(now)
        chal_b64 = _extract_client_challenge_b64(response_json)
        if not chal_b64:
            return None
        entry = self.challenges.pop((user_name, chal_b64), None)
        if entry is None:
            return None
        challenge_bytes, issued_at = entry
        if now - issued_at > CHALLENGE_TTL_S:
            return None
        return challenge_bytes
        
    def load_db(self):
        if os.path.exists(WEBAUTHN_DB):
            try:
                with open(WEBAUTHN_DB, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                self.credentials = loaded if isinstance(loaded, dict) else {}
            except (json.JSONDecodeError, OSError, ValueError) as exc:
                logger.warning("Ignoring corrupt or unreadable %s on startup: %s", WEBAUTHN_DB, exc)
                self.credentials = {}
        else:
            self.credentials = {}

    def save_db(self):
        target_path = os.path.abspath(WEBAUTHN_DB)
        parent_dir = os.path.dirname(target_path)
        os.makedirs(parent_dir, exist_ok=True)
        serialized = json.dumps(self.credentials).encode("utf-8")
        with _WEBAUTHN_LOCK:
            fd, tmp_path = tempfile.mkstemp(prefix=".tmp_webauthn_", suffix=".json", dir=parent_dir)
            try:
                os.fchmod(fd, 0o600)
                os.write(fd, serialized)
                try:
                    os.fsync(fd)
                except OSError:
                    pass
                os.close(fd)
                fd = -1
                os.replace(tmp_path, target_path)
                try:
                    os.chmod(target_path, 0o600)
                except OSError:
                    pass
            finally:
                if fd != -1:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                if os.path.exists(tmp_path):
                    try:
                        os.unlink(tmp_path)
                    except OSError:
                        pass
            
    def get_user_credentials(self, user_name: str) -> List[Dict]:
        return self.credentials.get(user_name, [])
        
    def generate_registration(self, user_name: str, rp_id: str):
        existing_creds = self.get_user_credentials(user_name)
        exclude_credentials = []
        for cred in existing_creds:
            exclude_credentials.append(
                PublicKeyCredentialDescriptor(id=base64.b64decode(cred["id"]))
            )
            
        options = generate_registration_options(
            rp_id=rp_id,
            rp_name=RP_NAME,
            user_id=user_name.encode('utf-8'),
            user_name=user_name,
            exclude_credentials=exclude_credentials,
        )
        self._store_challenge(user_name, options.challenge)
        return json.loads(options_to_json(options))
        
    def verify_registration(self, user_name: str, response_json: dict, rp_id: str, origin: str) -> bool:
        challenge = self._consume_challenge(user_name, response_json)
        if not challenge:
            return False
            
        try:
            verification = verify_registration_response(
                credential=response_json,
                expected_challenge=challenge,
                expected_origin=origin,
                expected_rp_id=rp_id,
                require_user_verification=True
            )
            
            cred_id = base64.b64encode(verification.credential_id).decode('utf-8')
            pub_key = base64.b64encode(verification.credential_public_key).decode('utf-8')
            
            if user_name not in self.credentials:
                self.credentials[user_name] = []
                
            self.credentials[user_name].append({
                "id": cred_id,
                "public_key": pub_key,
                "sign_count": verification.sign_count
            })
            self.save_db()
            return True
            
        except Exception as e:
            logger.warning("WebAuthn registration error: %s", e)
            return False
            
    def generate_authentication(self, user_name: str, rp_id: str):
        existing_creds = self.get_user_credentials(user_name)
        if not existing_creds:
            return None
            
        allow_credentials = []
        for cred in existing_creds:
            allow_credentials.append(
                PublicKeyCredentialDescriptor(id=base64.b64decode(cred["id"]))
            )
            
        options = generate_authentication_options(
            rp_id=rp_id,
            allow_credentials=allow_credentials,
        )
        self._store_challenge(user_name, options.challenge)
        return json.loads(options_to_json(options))
        
    def verify_authentication(self, user_name: str, response_json: dict, rp_id: str, origin: str) -> bool:
        challenge = self._consume_challenge(user_name, response_json)
        if not challenge:
            return False
            
        existing_creds = self.get_user_credentials(user_name)
        credential_id = response_json.get("id", "") if isinstance(response_json, dict) else ""
        stored_cred = next(
            (c for c in existing_creds if _normalize_b64url(c["id"]) == _normalize_b64url(credential_id)),
            None,
        )
        if not stored_cred:
            return False
            
        try:
            verification = verify_authentication_response(
                credential=response_json,
                expected_challenge=challenge,
                expected_origin=origin,
                expected_rp_id=rp_id,
                credential_public_key=base64.b64decode(stored_cred["public_key"]),
                credential_current_sign_count=stored_cred["sign_count"],
                require_user_verification=True
            )
            stored_cred["sign_count"] = verification.new_sign_count
            self.save_db()
            return True
            
        except Exception as e:
            logger.warning("WebAuthn auth error: %s", e)
            return False

webauthn_mgr = WebAuthnManager()
