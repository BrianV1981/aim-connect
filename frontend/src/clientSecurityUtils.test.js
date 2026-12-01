import assert from 'node:assert/strict';
import test from 'node:test';

import {
  applyMacroImport,
  createApiFetchInterceptor,
  createWsConnectionCoordinator,
  loadMacroLibraryFromStorage,
  parseMacroImportText,
  safeJsonParse,
  shouldRouteVirtualKeyToEditor,
} from './clientSecurityUtils.js';

test('createApiFetchInterceptor attaches x-api-token only to same-origin /api/ requests and preserves Headers instances', async () => {
  const calls = [];
  let expiredReason = null;
  let currentToken = 'tok-same-origin-123';

  const fakeFetch = async (resource, init = {}) => {
    calls.push({ resource, init });
    const rawUrl = typeof resource === 'string' ? resource : resource.url;
    if (rawUrl.includes('unauthorized')) {
      return new Response('{}', { status: 401 });
    }
    return new Response('{}', { status: 200 });
  };

  const intercepted = createApiFetchInterceptor({
    originalFetch: fakeFetch,
    getOrigin: () => 'https://aim.leaddeeds.com',
    getToken: () => currentToken,
    onSessionExpired: (reason) => {
      expiredReason = reason;
    },
  });

  // 1. Same-origin /api/sessions with `new Headers(...)` preserves custom headers AND adds x-api-token
  const customHeaders = new Headers({ 'X-Custom-Header': 'keep-me', 'Content-Type': 'application/json' });
  await intercepted('/api/sessions', { method: 'GET', headers: customHeaders });
  assert.equal(calls.length, 1);
  const firstHeaders = new Headers(calls[0].init.headers);
  assert.equal(firstHeaders.get('x-custom-header'), 'keep-me');
  assert.equal(firstHeaders.get('content-type'), 'application/json');
  assert.equal(firstHeaders.get('x-api-token'), 'tok-same-origin-123');

  // 2. Cross-origin URL containing `/api/` MUST NOT receive x-api-token and MUST NOT expire session on 401
  await intercepted('https://thirdparty.example.com/api/unauthorized', {
    headers: new Headers({ Accept: 'application/json' }),
  });
  assert.equal(calls.length, 2);
  const crossHeaders = new Headers(calls[1].init?.headers);
  assert.equal(crossHeaders.get('x-api-token'), null);
  assert.equal(crossHeaders.get('accept'), 'application/json');
  assert.equal(expiredReason, null);

  // 3. Auth bootstrap routes (/api/auth, /api/logout, /api/webauthn/authenticate/*) are not overwritten
  await intercepted('/api/auth', { method: 'POST' });
  const authHeaders = new Headers(calls[2].init?.headers);
  assert.equal(authHeaders.get('x-api-token'), null);

  // 4. Same-origin /api/ 401 with active token triggers session expiry
  await intercepted('https://aim.leaddeeds.com/api/unauthorized');
  assert.equal(expiredReason, 'Session expired — please sign in again');
});

test('shouldRouteVirtualKeyToEditor only routes when showFiles is true AND Monaco has text focus', () => {
  assert.equal(shouldRouteVirtualKeyToEditor(false, { hasTextFocus: () => true }), false);
  assert.equal(shouldRouteVirtualKeyToEditor(true, null), false);
  assert.equal(shouldRouteVirtualKeyToEditor(true, { hasTextFocus: () => false }), false);
  assert.equal(shouldRouteVirtualKeyToEditor(true, {}), false);
  assert.equal(shouldRouteVirtualKeyToEditor(true, { hasTextFocus: () => true }), true);
});

test('safeJsonParse and loadMacroLibraryFromStorage survive corrupt localStorage and cancel is a strict no-op', () => {
  assert.equal(safeJsonParse('{malformed-json', true), true);
  assert.equal(safeJsonParse('false', true), false);
  assert.equal(safeJsonParse(null, 'fallback'), 'fallback');

  const defaults = [
    { id: 'pre-ctrlc', label: 'Ctrl+C', cmd: '\x03', isPinned: true },
    { id: '1', label: 'Clear', cmd: '\x0c', isPinned: true },
  ];
  const corruptStorage = {
    getItem(k) {
      if (k === 'aim-macro-library') return '{corrupt!!!';
      if (k === 'aim-macros') return '[bad';
      return null;
    },
    setItem() {},
  };
  const loaded = loadMacroLibraryFromStorage(corruptStorage, defaults);
  assert.deepEqual(loaded, defaults);

  // Macro import parsing + 3-choice decision
  const parsedImport = parseMacroImportText(JSON.stringify({ macros: [{ id: 'm1', label: 'Deploy', cmd: 'deploy\r' }] }));
  assert.equal(parsedImport.ok, true);
  assert.equal(parsedImport.macros.length, 1);

  const cancelResult = applyMacroImport(defaults, parsedImport.macros, 'cancel');
  assert.equal(cancelResult.mutated, false);
  assert.equal(cancelResult.macros, defaults);

  const mergeResult = applyMacroImport(defaults, parsedImport.macros, 'merge');
  assert.equal(mergeResult.mutated, true);
  assert.equal(mergeResult.macros.length, 3);

  const replaceResult = applyMacroImport(defaults, parsedImport.macros, 'replace');
  assert.equal(replaceResult.mutated, true);
  assert.equal(replaceResult.macros.length, 1);
  assert.equal(replaceResult.macros[0].label, 'Deploy');
});

test('createWsConnectionCoordinator cancels in-flight pending sockets and scheduled reconnect timers', () => {
  let scheduled = [];
  let cleared = [];
  const coordinator = createWsConnectionCoordinator({
    setTimer: (fn, ms) => {
      const id = scheduled.length + 1;
      scheduled.push({ id, fn, ms });
      return id;
    },
    clearTimer: (id) => {
      cleared.push(id);
    },
  });

  let closed1 = 0;
  let closed2 = 0;
  const sock1 = { _dispose: () => { closed1 += 1; } };
  const sock2 = { _dispose: () => { closed2 += 1; } };

  coordinator.beginHandshake(sock1);
  // Opening a second handshake while sock1 is still pending MUST dispose sock1 immediately
  coordinator.beginHandshake(sock2);
  assert.equal(closed1, 1);
  assert.equal(closed2, 0);

  coordinator.promoteActive(sock2);
  coordinator.scheduleReconnect(() => {}, 2000);
  assert.equal(scheduled.length, 1);

  // Logout / expireSession disposes active socket AND cancels reconnect timer
  coordinator.disposeAll();
  assert.equal(closed2, 1);
  assert.deepEqual(cleared, [1]);
});
