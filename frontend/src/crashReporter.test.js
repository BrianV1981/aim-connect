import test from 'node:test';
import assert from 'node:assert/strict';

import {
  createCrashThrottle,
  installGlobalErrorHandlers,
  readLocalCrashRing,
  redactSensitiveText,
  reportClientError,
  sanitizeCrashPayload,
  stripUrlQuery,
} from './crashReporter.js';

function createMemoryStorage() {
  const map = new Map();
  return {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: (k) => map.delete(k),
  };
}

test('redactSensitiveText and stripUrlQuery scrub bearer tokens, API keys, and query secrets', () => {
  const scrubbed = redactSensitiveText(
    'Failed Bearer eyJhbGciOiJIUzI1NiJ9.payload x-api-token: secret987654 password=supersecret'
  );
  assert.doesNotMatch(scrubbed, /eyJhbGciOiJIUzI1NiJ9/);
  assert.doesNotMatch(scrubbed, /secret987654/);
  assert.doesNotMatch(scrubbed, /supersecret/);
  assert.match(scrubbed, /\[REDACTED\]/);

  const cleanUrl = stripUrlQuery('https://aim.example.com/cockpit?token=leak123#hash_secret');
  assert.equal(cleanUrl, 'https://aim.example.com/cockpit');
});

test('sanitizeCrashPayload bounds field sizes and normalizes componentStack', () => {
  const payload = sanitizeCrashPayload({
    source: 'ErrorBoundary',
    message: 'x'.repeat(3000),
    stack: 's'.repeat(9000),
    componentStack: 'c'.repeat(5000),
    url: 'https://aim.example.com/app?secret=123',
    session: 'aim-connect',
  });
  assert.equal(payload.source, 'ErrorBoundary');
  assert.equal(payload.message.length, 2000);
  assert.equal(payload.stack.length, 8000);
  assert.equal(payload.component_stack.length, 4000);
  assert.equal(payload.url, 'https://aim.example.com/app');
  assert.equal(payload.session, 'aim-connect');
});

test('createCrashThrottle deduplicates repeated fingerprints and enforces per-window cap', () => {
  const allow = createCrashThrottle({ dedupeWindowMs: 1000, burstWindowMs: 5000, maxPerWindow: 3 });
  assert.equal(allow('fp-1', 100), true);
  assert.equal(allow('fp-1', 500), false);
  assert.equal(allow('fp-1', 1200), true);
  assert.equal(allow('fp-2', 1300), true);
  assert.equal(allow('fp-3', 1400), false); // maxPerWindow=3 reached inside 5000ms
  assert.equal(allow('fp-3', 6200), true);  // window slid past
});

test('reportClientError posts sanitized report with x-api-token and records local ring', async () => {
  const storage = createMemoryStorage();
  const throttle = createCrashThrottle();
  const calls = [];
  const fakeFetch = async (url, init) => {
    calls.push({ url, init });
    return { ok: true, status: 200 };
  };

  const res = await reportClientError(
    {
      source: 'ErrorBoundary',
      message: 'Boom token=tok_secret_1234',
      stack: 'Error: Boom\n at App.jsx:1',
      url: 'https://aim.example.com/?api_key=leak',
    },
    {
      token: 'valid-session-token',
      apiBase: 'https://aim.example.com',
      fetchImpl: fakeFetch,
      storage,
      throttle,
      nowMs: 1_700_000_000_000,
    }
  );

  assert.equal(res.sent, true);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, 'https://aim.example.com/api/diagnostics/client-error');
  assert.equal(calls[0].init.headers['x-api-token'], 'valid-session-token');
  const sentBody = JSON.parse(calls[0].init.body);
  assert.doesNotMatch(sentBody.message, /tok_secret_1234/);
  assert.equal(sentBody.url, 'https://aim.example.com/');

  const ring = readLocalCrashRing(storage);
  assert.equal(ring.length, 1);
  assert.equal(ring[0].source, 'ErrorBoundary');

  // Without token, still records locally without calling fetch
  const resNoAuth = await reportClientError(
    { source: 'window.error', message: 'offline error' },
    { token: '', fetchImpl: fakeFetch, storage, throttle, nowMs: 1_700_000_001_000 }
  );
  assert.equal(resNoAuth.sent, false);
  assert.equal(calls.length, 1);
  assert.equal(readLocalCrashRing(storage).length, 2);
});

test('installGlobalErrorHandlers forwards error and unhandledrejection events and cleans up', () => {
  const listeners = new Map();
  const target = {
    addEventListener: (type, fn) => listeners.set(type, fn),
    removeEventListener: (type, fn) => {
      if (listeners.get(type) === fn) listeners.delete(type);
    },
  };
  const reported = [];
  const cleanup = installGlobalErrorHandlers({
    target,
    reportFn: (payload) => reported.push(payload),
    getContext: () => ({ build_id: 'index-test.js' }),
  });

  listeners.get('error')({
    error: Object.assign(new Error('Uncaught click error'), { stack: 'Error: Uncaught click error\n at btn' }),
  });
  listeners.get('unhandledrejection')({
    reason: new Error('Promise rejected cleanly'),
  });

  assert.equal(reported.length, 2);
  assert.equal(reported[0].source, 'window.error');
  assert.equal(reported[0].message, 'Uncaught click error');
  assert.equal(reported[0].build_id, 'index-test.js');
  assert.equal(reported[1].source, 'unhandledrejection');
  assert.equal(reported[1].message, 'Promise rejected cleanly');

  cleanup();
  assert.equal(listeners.size, 0);
});
