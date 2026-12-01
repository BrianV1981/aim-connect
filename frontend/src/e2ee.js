const AIM2_MAGIC = new Uint8Array([0x41, 0x49, 0x4d, 0x32]); // "AIM2"
const PBKDF2_ITERATIONS = 100000;
const RX_SALT_CACHE_LIMIT = 32;

function bytesToHex(bytes) {
  let out = '';
  for (let i = 0; i < bytes.length; i++) {
    out += bytes[i].toString(16).padStart(2, '0');
  }
  return out;
}

function hasAim2Prefix(bytes) {
  return (
    bytes.byteLength >= 44 &&
    bytes[0] === AIM2_MAGIC[0] &&
    bytes[1] === AIM2_MAGIC[1] &&
    bytes[2] === AIM2_MAGIC[2] &&
    bytes[3] === AIM2_MAGIC[3]
  );
}

export async function deriveLegacyV1Key(secret) {
  const enc = new TextEncoder();
  const hash = await window.crypto.subtle.digest('SHA-256', enc.encode(secret));
  return window.crypto.subtle.importKey(
    'raw',
    hash,
    { name: 'AES-GCM', length: 256 },
    false,
    ['encrypt', 'decrypt']
  );
}

export async function derivePbkdf2Key(secret, saltBytes, iterations = PBKDF2_ITERATIONS) {
  const enc = new TextEncoder();
  const baseKey = await window.crypto.subtle.importKey(
    'raw',
    enc.encode(secret),
    'PBKDF2',
    false,
    ['deriveKey']
  );
  return window.crypto.subtle.deriveKey(
    {
      name: 'PBKDF2',
      salt: saltBytes,
      iterations,
      hash: 'SHA-256',
    },
    baseKey,
    { name: 'AES-GCM', length: 256 },
    false,
    ['encrypt', 'decrypt']
  );
}

export async function deriveKey(secret, saltBytes = null) {
  if (saltBytes instanceof Uint8Array && saltBytes.byteLength === 16) {
    return derivePbkdf2Key(secret, saltBytes);
  }
  return deriveLegacyV1Key(secret);
}

export async function encryptBytes(dataBytes, key, saltBytes = null) {
  const iv = window.crypto.getRandomValues(new Uint8Array(12));
  const ciphertext = await window.crypto.subtle.encrypt(
    { name: 'AES-GCM', iv },
    key,
    dataBytes
  );
  const cipherArr = new Uint8Array(ciphertext);
  if (saltBytes instanceof Uint8Array && saltBytes.byteLength === 16) {
    const result = new Uint8Array(4 + 16 + iv.length + cipherArr.byteLength);
    result.set(AIM2_MAGIC, 0);
    result.set(saltBytes, 4);
    result.set(iv, 20);
    result.set(cipherArr, 32);
    return result.buffer;
  }
  const result = new Uint8Array(iv.length + cipherArr.byteLength);
  result.set(iv, 0);
  result.set(cipherArr, iv.length);
  return result.buffer;
}

export async function decryptBytes(buffer, keyOrResolver) {
  const data = new Uint8Array(buffer);
  if (typeof keyOrResolver === 'function' && hasAim2Prefix(data)) {
    const salt = data.slice(4, 20);
    const iv = data.slice(20, 32);
    const ciphertext = data.slice(32);
    try {
      const v2Key = await keyOrResolver(salt, 'v2');
      return await window.crypto.subtle.decrypt({ name: 'AES-GCM', iv }, v2Key, ciphertext);
    } catch {
      // Fallback to v1 if random v1 IV started with "AIM2"
    }
  }
  const v1Key = typeof keyOrResolver === 'function' ? await keyOrResolver(null, 'v1') : keyOrResolver;
  const iv = data.slice(0, 12);
  const ciphertext = data.slice(12);
  return window.crypto.subtle.decrypt({ name: 'AES-GCM', iv }, v1Key, ciphertext);
}

export async function encryptMessage(messageStr, key, saltBytes = null) {
  const enc = new TextEncoder();
  const encryptedBuf = await encryptBytes(enc.encode(messageStr), key, saltBytes);
  const bytes = new Uint8Array(encryptedBuf);
  let binary = '';
  for (let i = 0; i < bytes.byteLength; i++) {
    binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary);
}

export async function decryptMessage(b64Message, keyOrResolver) {
  const binary = atob(b64Message);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i);
  }
  const decryptedBuf = await decryptBytes(bytes.buffer, keyOrResolver);
  const dec = new TextDecoder();
  return dec.decode(decryptedBuf);
}

export function concatArrayBuffers(buffers) {
  if (!buffers || buffers.length === 0) return new ArrayBuffer(0);
  if (buffers.length === 1) return buffers[0];
  let totalLength = 0;
  for (let i = 0; i < buffers.length; i++) {
    totalLength += buffers[i].byteLength;
  }
  const merged = new Uint8Array(totalLength);
  let offset = 0;
  for (let i = 0; i < buffers.length; i++) {
    merged.set(new Uint8Array(buffers[i]), offset);
    offset += buffers[i].byteLength;
  }
  return merged.buffer;
}

function parseExactControlFrame(raw) {
  if (typeof raw !== 'string') return null;
  const trimmed = raw.trim();
  if (!trimmed.startsWith('{') || !trimmed.endsWith('}')) return null;
  try {
    const parsed = JSON.parse(trimmed);
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : null;
  } catch {
    return null;
  }
}

export class E2EESocketWrapper {
  constructor(socket, secretStr) {
    this.socket = socket;
    this.secretStr = secretStr;
    this.txSalt = null;
    this.txKey = null;
    this.v1Key = null;
    this.rxPbkdf2Keys = new Map();
    this.handshakeComplete = false;
    this.authSent = false;
    this.inQueue = [];
    this.outQueue = [];
    this.isProcessingIn = false;
    this.isProcessingOut = false;
    this.onmessage = null;

    this.readyState = socket.readyState;
    this.socket.addEventListener('open', () => { this.readyState = this.socket.readyState; });
    this.socket.addEventListener('close', () => { this.readyState = this.socket.readyState; });
    this.socket.addEventListener('error', () => { this.readyState = this.socket.readyState; });

    this.socket.onmessage = (event) => {
      this.inQueue.push(event);
      this.processInQueue();
    };
  }

  get readyState() {
    return this.socket.readyState;
  }

  set readyState(_val) {}

  set onopen(fn) { this.socket.onopen = fn; }
  set onclose(fn) { this.socket.onclose = fn; }
  set onerror(fn) { this.socket.onerror = fn; }

  async init() {
    if (!this.secretStr) return;
    if (!this.txKey) {
      this.txSalt = window.crypto.getRandomValues(new Uint8Array(16));
      this.txKey = await derivePbkdf2Key(this.secretStr, this.txSalt);
    }
    if (!this.v1Key) {
      this.v1Key = await deriveLegacyV1Key(this.secretStr);
    }
  }

  async resolveRxKey(saltBytes, version) {
    await this.init();
    if (version === 'v2' && saltBytes instanceof Uint8Array && saltBytes.byteLength === 16) {
      const hex = bytesToHex(saltBytes);
      if (this.rxPbkdf2Keys.has(hex)) {
        return this.rxPbkdf2Keys.get(hex);
      }
      const derived = await derivePbkdf2Key(this.secretStr, saltBytes);
      if (this.rxPbkdf2Keys.size >= RX_SALT_CACHE_LIMIT) {
        const oldest = this.rxPbkdf2Keys.keys().next().value;
        this.rxPbkdf2Keys.delete(oldest);
      }
      this.rxPbkdf2Keys.set(hex, derived);
      return derived;
    }
    return this.v1Key;
  }

  async processInQueue() {
    if (this.isProcessingIn || this.inQueue.length === 0) return;
    this.isProcessingIn = true;

    const keyResolver = (salt, ver) => this.resolveRxKey(salt, ver);

    while (this.inQueue.length > 0) {
      const event = this.inQueue.shift();
      if (!this.onmessage) continue;

      try {
        if (!this.secretStr) {
          this.onmessage(event);
          continue;
        }
        await this.init();

        if (typeof event.data === 'string') {
          if (!this.handshakeComplete) {
            const ctrl = parseExactControlFrame(event.data);
            if (ctrl && (ctrl.type === 'auth_success' || ctrl.type === 'harness_ready')) {
              if (ctrl.type === 'auth_success') {
                this.handshakeComplete = true;
              }
              this.onmessage({ data: event.data });
              continue;
            }
          }
          const decryptedStr = await decryptMessage(event.data, keyResolver);
          this.onmessage({ data: decryptedStr });
        } else if (event.data instanceof ArrayBuffer || event.data instanceof Blob) {
          let buffer = event.data;
          if (event.data instanceof Blob) {
            buffer = await event.data.arrayBuffer();
          }
          const decryptedChunks = [await decryptBytes(buffer, keyResolver)];
          let batchBytes = decryptedChunks[0].byteLength;

          // Coalesce contiguous binary PTY frames queued behind this one before xterm.write (#245)
          while (
            this.inQueue.length > 0 &&
            batchBytes < 65536 &&
            (this.inQueue[0].data instanceof ArrayBuffer || this.inQueue[0].data instanceof Blob)
          ) {
            const nextEv = this.inQueue.shift();
            let nextBuf = nextEv.data;
            if (nextBuf instanceof Blob) {
              nextBuf = await nextBuf.arrayBuffer();
            }
            const nextDec = await decryptBytes(nextBuf, keyResolver);
            decryptedChunks.push(nextDec);
            batchBytes += nextDec.byteLength;
          }
          this.onmessage({ data: concatArrayBuffers(decryptedChunks) });
        }
      } catch (err) {
        console.error('E2EE Decrypt error', err);
        this.onmessage({ data: JSON.stringify({ type: 'error', message: 'E2EE Decryption Failed on Frontend. Check your E2EE Secret.' }) });
      }
    }

    this.isProcessingIn = false;
  }

  async processOutQueue() {
    if (this.isProcessingOut || this.outQueue.length === 0) return;
    this.isProcessingOut = true;

    while (this.outQueue.length > 0) {
      const data = this.outQueue.shift();

      try {
        if (!this.secretStr) {
          this.socket.send(data);
          continue;
        }

        await this.init();

        if (typeof data === 'string') {
          if (!this.authSent && !this.handshakeComplete) {
            const ctrl = parseExactControlFrame(data);
            if (ctrl && ctrl.type === 'auth' && typeof ctrl.token === 'string' && !('payload' in ctrl) && !('data' in ctrl)) {
              this.authSent = true;
              this.socket.send(data);
              continue;
            }
          }
          const encryptedStr = await encryptMessage(data, this.txKey, this.txSalt);
          this.socket.send(encryptedStr);
        } else {
          console.warn('E2EESocketWrapper: send raw bytes not implemented');
        }
      } catch (err) {
        console.error('E2EE Encrypt error', err);
      }
    }

    this.isProcessingOut = false;
  }

  send(data) {
    this.outQueue.push(data);
    this.processOutQueue();
  }

  close() {
    this.socket.close();
  }
}
