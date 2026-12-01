import base64
import hashlib
import hmac
import os
import threading
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

AIM2_MAGIC = b"AIM2"
AIM2_SALT_LEN = 16
AIM_IV_LEN = 12
PBKDF2_ITERATIONS = 100_000

_CACHE_LOCK = threading.RLock()
_PBKDF2_TX_CACHE: dict[str, tuple[bytes, bytes]] = {}
_PBKDF2_RX_CACHE: dict[tuple[str, bytes], bytes] = {}


def derive_session_transport_key(agent_token: str, signing_secret: str) -> str:
    """Derive per-JWT E2EE transport key matching LeadDeeds downloadTokens.ts."""
    tok = (agent_token or "").strip()
    sec = (signing_secret or "").strip()
    if not tok or not sec:
        return ""
    return hmac.new(
        sec.encode("utf-8"),
        f"joshua-session-transport:{tok}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def derive_key(secret: str) -> bytes:
    """Legacy v1 256-bit AES key derivation using SHA-256 (kept for Mode B / aim-ld compatibility)."""
    return hashlib.sha256(secret.encode("utf-8")).digest()


def derive_pbkdf2_key(secret: str, salt: bytes, iterations: int = PBKDF2_ITERATIONS) -> bytes:
    """Derive a 256-bit AES key using PBKDF2-HMAC-SHA256 (#352)."""
    cache_key = (secret, salt)
    with _CACHE_LOCK:
        cached = _PBKDF2_RX_CACHE.get(cache_key)
        if cached is not None:
            return cached
    derived = hashlib.pbkdf2_hmac("sha256", secret.encode("utf-8"), salt, iterations, dklen=32)
    with _CACHE_LOCK:
        while len(_PBKDF2_RX_CACHE) >= 64:
            _PBKDF2_RX_CACHE.pop(next(iter(_PBKDF2_RX_CACHE)), None)
        _PBKDF2_RX_CACHE[cache_key] = derived
    return derived


def _get_or_create_tx_pbkdf2(secret: str) -> tuple[bytes, bytes]:
    with _CACHE_LOCK:
        cached = _PBKDF2_TX_CACHE.get(secret)
        if cached is not None:
            return cached
    salt = os.urandom(AIM2_SALT_LEN)
    key = derive_pbkdf2_key(secret, salt)
    with _CACHE_LOCK:
        while len(_PBKDF2_TX_CACHE) >= 32:
            _PBKDF2_TX_CACHE.pop(next(iter(_PBKDF2_TX_CACHE)), None)
        _PBKDF2_TX_CACHE[secret] = (salt, key)
    return salt, key


def encrypt_bytes(data: bytes, secret: str, version: str = "v2") -> bytes:
    """Encrypt raw bytes using AES-256-GCM (#352).

    - version='v2' (default): b'AIM2' + 16B salt + 12B IV + AES-GCM(PBKDF2-HMAC-SHA256).
    - version='v1': 12B IV + AES-GCM(SHA-256) for Mode B per-JWT transport compatibility.
    """
    iv = os.urandom(AIM_IV_LEN)
    if version == "v1":
        aesgcm = AESGCM(derive_key(secret))
        return iv + aesgcm.encrypt(iv, data, None)
    salt, key = _get_or_create_tx_pbkdf2(secret)
    aesgcm = AESGCM(key)
    ciphertext = aesgcm.encrypt(iv, data, None)
    return AIM2_MAGIC + salt + iv + ciphertext


def decrypt_bytes(data: bytes, secret: str) -> bytes:
    """Decrypt raw bytes supporting both AIM2 (PBKDF2-HMAC-SHA256) and legacy v1 frames (#352)."""
    min_v2_len = len(AIM2_MAGIC) + AIM2_SALT_LEN + AIM_IV_LEN + 16
    if len(data) >= min_v2_len and data[:4] == AIM2_MAGIC:
        salt = data[4:20]
        iv = data[20:32]
        ciphertext = data[32:]
        try:
            key = derive_pbkdf2_key(secret, salt)
            return AESGCM(key).decrypt(iv, ciphertext, None)
        except Exception:
            # 1-in-2^32 guard in case a random v1 IV collided with b'AIM2'
            pass
    key_v1 = derive_key(secret)
    iv_v1 = data[:AIM_IV_LEN]
    ciphertext_v1 = data[AIM_IV_LEN:]
    return AESGCM(key_v1).decrypt(iv_v1, ciphertext_v1, None)


def encrypt_message(message: str, secret: str, version: str = "v2") -> str:
    """Encrypt a UTF-8 string message and return Base64 ciphertext."""
    encrypted_bytes = encrypt_bytes(message.encode("utf-8"), secret, version=version)
    return base64.b64encode(encrypted_bytes).decode("utf-8")


def decrypt_message(b64_message: str, secret: str) -> str:
    """Decrypt a Base64 string message (v2 PBKDF2 or v1 fallback) and return UTF-8 text."""
    encrypted_bytes = base64.b64decode(b64_message)
    decrypted_bytes = decrypt_bytes(encrypted_bytes, secret)
    return decrypted_bytes.decode("utf-8")
