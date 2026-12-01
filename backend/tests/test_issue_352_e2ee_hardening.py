import json
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main
import routes_sessions
import ws_handler
from e2ee import decrypt_bytes, decrypt_message, encrypt_bytes, encrypt_message


WORKTREE_ROOT = Path(__file__).resolve().parents[2]


def test_python_v2_pbkdf2_and_v1_fallback_roundtrip():
    """#352: encrypt_bytes/encrypt_message emit AIM2 salted PBKDF2-HMAC-SHA256 frames by default while decrypting legacy v1 frames."""
    secret = "operator-human-passphrase-352"
    plaintext = b'{"type":"input","data":"grep auth routes_auth.py\\r"}'

    v2_cipher = encrypt_bytes(plaintext, secret)
    assert v2_cipher[:4] == b"AIM2"
    assert len(v2_cipher) == 4 + 16 + 12 + len(plaintext) + 16
    assert decrypt_bytes(v2_cipher, secret) == plaintext

    # Legacy v1 frame (12-byte IV + AES-GCM(SHA256(secret))) must still decrypt seamlessly (aim-ld compatibility)
    v1_cipher = encrypt_bytes(plaintext, secret, version="v1")
    assert v1_cipher[:4] != b"AIM2"
    assert decrypt_bytes(v1_cipher, secret) == plaintext


def test_js_e2ee_wrapper_encrypts_terminal_input_containing_auth_and_interops_with_python():
    """#352: frontend/src/e2ee.js must only send initial pre-handshake auth unencrypted, encrypt any input containing '\"auth\"', and interop with Python v2 PBKDF2."""
    secret = "cross-lang-pbkdf2-secret-352"
    py_v2_msg = encrypt_message(json.dumps({"type": "pong", "note": "from-python-v2"}), secret)

    node_script = f"""
import assert from 'node:assert/strict';
if (!globalThis.window) globalThis.window = globalThis;
if (!globalThis.btoa) globalThis.btoa = (s) => Buffer.from(s, 'binary').toString('base64');
if (!globalThis.atob) globalThis.atob = (b) => Buffer.from(b, 'base64').toString('binary');

const e2ee = await import({json.dumps(str(WORKTREE_ROOT / 'frontend' / 'src' / 'e2ee.js'))});

const sent = [];
const received = [];
const rawSocket = {{
  readyState: 1,
  addEventListener() {{}},
  send(frame) {{ sent.push(frame); }},
  close() {{}},
}};

const wrapper = new e2ee.E2EESocketWrapper(rawSocket, {json.dumps(secret)});
wrapper.onmessage = (ev) => received.push(ev.data);

// 1. Initial handshake auth frame goes out unencrypted ONCE
const authFrame = JSON.stringify({{ type: 'auth', token: 'tok_123' }});
wrapper.send(authFrame);
await new Promise((r) => setTimeout(r, 40));
assert.equal(sent.length, 1);
assert.equal(sent[0], authFrame);

// Simulate server auth_success completing handshake + Python v2 encrypted control frame
rawSocket.onmessage({{ data: JSON.stringify({{ type: 'auth_success', e2ee_enabled: true }}) }});
rawSocket.onmessage({{ data: {json.dumps(py_v2_msg)} }});
await new Promise((r) => setTimeout(r, 80));
assert.equal(received.length, 2);
assert.equal(JSON.parse(received[1]).note, 'from-python-v2');

// 2. Frame containing literal unescaped '"auth"' AND '"type"' MUST be encrypted (never sent cleartext!)
const trickyInput = JSON.stringify({{ type: 'submit', subject: 'auth', payload: 'git grep routes_auth.py\\n' }});
wrapper.send(trickyInput);
await new Promise((r) => setTimeout(r, 60));
assert.equal(sent.length, 2);
assert.notEqual(sent[1], trickyInput);
assert.ok(!sent[1].includes('routes_auth.py'), 'Cleartext terminal input leaked!');

console.log(JSON.stringify({{ jsCipherB64: sent[1], expectedPlain: trickyInput }}));
"""
    res = subprocess.run(
        ["node", "--input-type=module", "-e", node_script],
        cwd=str(WORKTREE_ROOT / "frontend"),
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert res.returncode == 0, f"Node E2EE test failed:\nSTDOUT: {res.stdout}\nSTDERR: {res.stderr}"
    out = json.loads(res.stdout.strip().splitlines()[-1])
    # Python backend must decrypt the v2 frame produced by frontend/src/e2ee.js!
    decrypted_in_py = decrypt_message(out["jsCipherB64"], secret)
    assert decrypted_in_py == out["expectedPlain"]


def test_live_e2ee_settings_toggle_syncs_config_and_rejects_env_newline_injection(monkeypatch, tmp_path):
    """#352: POST /api/settings/e2ee updates config + ws_handler live without restart and rejects \\r/\\n/quote injection."""
    import config

    env_file = tmp_path / ".env"
    env_file.write_text("ALLOW_HTTP=false\nENABLE_E2EE=false\nE2EE_SECRET=\"\"\n", encoding="utf-8")
    monkeypatch.setenv("AIM_ENV_FILE_PATH", str(env_file))

    admin_tok = "tok_admin_352"
    main.VALID_API_TOKENS[admin_tok] = {
        "expires": time.time() + 3600,
        "user": "admin",
        "role": "admin",
        "prefix": "",
    }
    saved_enable = config.ENABLE_E2EE
    saved_secret = config.E2EE_SECRET
    client = TestClient(main.app, client=("127.0.0.1", 55200))
    try:
        # 1. Reject .env newline / quote injection
        for malicious in ("bad\nALLOW_HTTP=true", "bad\r\nFOO=bar", 'bad"quote', "bad\x00null"):
            bad = client.post(
                "/api/settings/e2ee",
                headers={"x-api-token": admin_tok},
                json={"secret": malicious},
            )
            assert bad.status_code == 400

        # 2. Live enable updates config.ENABLE_E2EE and ws_handler immediately
        ok = client.post(
            "/api/settings/e2ee",
            headers={"x-api-token": admin_tok},
            json={"secret": "live-toggled-secret-352"},
        )
        assert ok.status_code == 200
        assert config.ENABLE_E2EE is True
        assert config.E2EE_SECRET == "live-toggled-secret-352"
        assert ws_handler._get_plane_a_e2ee() == (True, "live-toggled-secret-352")
        written = env_file.read_text(encoding="utf-8")
        assert "ENABLE_E2EE=true" in written
        assert 'E2EE_SECRET="live-toggled-secret-352"' in written

        # 3. Live disable turns E2EE off immediately
        off = client.post(
            "/api/settings/e2ee",
            headers={"x-api-token": admin_tok},
            json={"secret": ""},
        )
        assert off.status_code == 200
        assert config.ENABLE_E2EE is False
        assert ws_handler._get_plane_a_e2ee() == (False, "")
    finally:
        config.set_e2ee_runtime(saved_enable, saved_secret)
        main.VALID_API_TOKENS.pop(admin_tok, None)


def test_app_jsx_clears_e2ee_secret_on_logout_and_gates_verified_banner():
    """#352: App.jsx must clear aim-e2ee-secret on expireSession/logout and only print E2EE Verified when active."""
    app_jsx = (WORKTREE_ROOT / "frontend" / "src" / "App.jsx").read_text(encoding="utf-8")
    assert "localStorage.removeItem('aim-e2ee-secret')" in app_jsx
    assert "sessionStorage.removeItem('aim-e2ee-secret')" in app_jsx
    # Unconditional banner line must be gated on e2eeSecret
    assert "if (e2eeSecret)" in app_jsx or "e2eeSecret ?" in app_jsx
