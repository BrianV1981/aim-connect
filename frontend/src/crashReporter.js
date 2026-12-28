// Frontend crash sanitization, deduplication, local ring buffer, and backend reporter (#425).

const LOCAL_RING_KEY = 'aim-connect-crash-ring';
const MAX_LOCAL_RING = 20;
const DEDUPE_WINDOW_MS = 15_000;
const BURST_WINDOW_MS = 60_000;
const MAX_REPORTS_PER_WINDOW = 10;

const SENSITIVE_PATTERNS = [
  [/\b(bearer\s+)[A-Za-z0-9._~+/=-]{8,}/gi, '$1[REDACTED]'],
  [
    /(\b(?:x-api-token|x-aim-loopback-token|authorization|aim-token|api[_-]?key|token|password|passphrase|secret|cookie)\b\s*[:=]\s*['"]?)([^\s'",;&}{]{4,})/gi,
    '$1[REDACTED]',
  ],
];

export function redactSensitiveText(text) {
  if (text == null) return '';
  let out = String(text);
  for (const [pattern, replacement] of SENSITIVE_PATTERNS) {
    out = out.replace(pattern, replacement);
  }
  return out;
}

export function stripUrlQuery(rawUrl) {
  const raw = String(rawUrl || '').trim();
  if (!raw) return '';
  try {
    const parsed = new URL(raw);
    return redactSensitiveText(`${parsed.origin}${parsed.pathname}`).slice(0, 512);
  } catch {
    return redactSensitiveText(raw.split('?')[0].split('#')[0]).slice(0, 512);
  }
}

export function sanitizeCrashPayload(raw = {}) {
  const source = redactSensitiveText(raw.source || 'window.error').slice(0, 64) || 'window.error';
  const message = redactSensitiveText(raw.message || 'Unknown frontend error').slice(0, 2000);
  const stack = redactSensitiveText(raw.stack || '').slice(0, 8000);
  const component_stack = redactSensitiveText(raw.component_stack || raw.componentStack || '').slice(0, 4000);
  const url = stripUrlQuery(
    raw.url || (typeof window !== 'undefined' && window.location ? window.location.href : '')
  );
  const build_id = redactSensitiveText(raw.build_id || raw.buildId || '').slice(0, 128);
  const user_agent = redactSensitiveText(
    raw.user_agent || (typeof navigator !== 'undefined' ? navigator.userAgent : '')
  ).slice(0, 300);
  const session = redactSensitiveText(raw.session || '').slice(0, 128);

  return {
    source,
    message,
    stack,
    component_stack,
    url,
    build_id,
    user_agent,
    session,
  };
}

export function createCrashThrottle({
  dedupeWindowMs = DEDUPE_WINDOW_MS,
  burstWindowMs = BURST_WINDOW_MS,
  maxPerWindow = MAX_REPORTS_PER_WINDOW,
} = {}) {
  const lastByFingerprint = new Map();
  const recentTimestamps = [];

  return function shouldAllow(fingerprint, nowMs = Date.now()) {
    const key = String(fingerprint || '');
    const prev = lastByFingerprint.get(key);
    if (prev != null && nowMs - prev < dedupeWindowMs) {
      return false;
    }
    while (recentTimestamps.length > 0 && nowMs - recentTimestamps[0] >= burstWindowMs) {
      recentTimestamps.shift();
    }
    if (recentTimestamps.length >= maxPerWindow) {
      return false;
    }
    lastByFingerprint.set(key, nowMs);
    if (lastByFingerprint.size > 100) {
      const oldestKey = lastByFingerprint.keys().next().value;
      if (oldestKey !== undefined) lastByFingerprint.delete(oldestKey);
    }
    recentTimestamps.push(nowMs);
    return true;
  };
}

const defaultThrottle = createCrashThrottle();

export function readLocalCrashRing(storage = typeof sessionStorage !== 'undefined' ? sessionStorage : null) {
  if (!storage) return [];
  try {
    const raw = storage.getItem(LOCAL_RING_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function appendLocalCrashRing(entry, storage = typeof sessionStorage !== 'undefined' ? sessionStorage : null) {
  if (!storage) return;
  try {
    const prev = readLocalCrashRing(storage);
    const next = [...prev, entry].slice(-MAX_LOCAL_RING);
    storage.setItem(LOCAL_RING_KEY, JSON.stringify(next));
  } catch {
    // Ignore storage quota or private-mode errors
  }
}

export async function reportClientError(raw, options = {}) {
  const payload = sanitizeCrashPayload(raw);
  const nowMs = typeof options.nowMs === 'number' ? options.nowMs : Date.now();
  const throttle = options.throttle || defaultThrottle;
  const fingerprint = `${payload.source}|${payload.message.slice(0, 200)}|${payload.stack.slice(0, 200)}`;

  if (!throttle(fingerprint, nowMs)) {
    return { sent: false, throttled: true, payload };
  }

  const record = { ...payload, ts: new Date(nowMs).toISOString() };
  appendLocalCrashRing(record, options.storage);

  const token =
    options.token !== undefined
      ? options.token
      : typeof localStorage !== 'undefined'
        ? localStorage.getItem('aim-token') || ''
        : '';

  const fetchImpl = options.fetchImpl || (typeof fetch === 'function' ? fetch : null);
  if (!token || !fetchImpl) {
    return { sent: false, throttled: false, payload: record };
  }

  const apiBase = String(options.apiBase || '').replace(/\/+$/, '');
  try {
    const res = await fetchImpl(`${apiBase}/api/diagnostics/client-error`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'x-api-token': token,
      },
      body: JSON.stringify(payload),
      keepalive: true,
    });
    return { sent: Boolean(res && res.ok), status: res?.status || 0, throttled: false, payload: record };
  } catch {
    return { sent: false, throttled: false, payload: record };
  }
}

let _installedCleanup = null;

export function installGlobalErrorHandlers(options = {}) {
  const target = options.target || (typeof window !== 'undefined' ? window : null);
  if (!target || typeof target.addEventListener !== 'function') {
    return () => {};
  }
  if (!options.target && _installedCleanup) {
    return _installedCleanup;
  }

  const reportFn = options.reportFn || reportClientError;
  const getContext = typeof options.getContext === 'function' ? options.getContext : () => ({});

  const onError = (event) => {
    const err = event?.error;
    const message =
      (err && err.message) ||
      event?.message ||
      'Uncaught window error';
    const stack =
      (err && err.stack) ||
      (event?.filename ? `${event.filename}:${event.lineno || 0}:${event.colno || 0}` : '');
    void reportFn({
      ...getContext(),
      source: 'window.error',
      message,
      stack,
    });
  };

  const onUnhandledRejection = (event) => {
    const reason = event?.reason;
    const message =
      reason instanceof Error
        ? reason.message
        : typeof reason === 'string'
          ? reason
          : (() => {
              try {
                return JSON.stringify(reason);
              } catch {
                return String(reason || 'Unhandled promise rejection');
              }
            })();
    const stack = reason instanceof Error ? reason.stack || '' : '';
    void reportFn({
      ...getContext(),
      source: 'unhandledrejection',
      message: message || 'Unhandled promise rejection',
      stack,
    });
  };

  target.addEventListener('error', onError);
  target.addEventListener('unhandledrejection', onUnhandledRejection);

  const cleanup = () => {
    target.removeEventListener('error', onError);
    target.removeEventListener('unhandledrejection', onUnhandledRejection);
    if (!options.target && _installedCleanup === cleanup) {
      _installedCleanup = null;
    }
  };

  if (!options.target) {
    _installedCleanup = cleanup;
  }
  return cleanup;
}
