import assert from 'node:assert/strict';
import test from 'node:test';

import {
  appendTabWithLimitAndRevoke,
  computeBrowserWsReconnectDelay,
  createAsyncRequestGate,
} from './asyncSessionGuards.js';

test('createAsyncRequestGate aborts superseded in-flight requests and rejects stale session completions', () => {
  const gate = createAsyncRequestGate();

  const req1 = gate.begin('openFile', 'session-alpha');
  assert.equal(req1.signal.aborted, false);
  assert.equal(gate.isCurrent('openFile', req1.seq, 'session-alpha'), true);

  // Starting a second openFile aborts req1 immediately
  const req2 = gate.begin('openFile', 'session-alpha');
  assert.equal(req1.signal.aborted, true);
  assert.equal(gate.isCurrent('openFile', req1.seq, 'session-alpha'), false);
  assert.equal(gate.isCurrent('openFile', req2.seq, 'session-alpha'), true);

  // Switching active session invalidates req2 even before abortAll is called
  assert.equal(gate.isCurrent('openFile', req2.seq, 'session-beta'), false);

  gate.abortAll();
  assert.equal(req2.signal.aborted, true);
});

test('appendTabWithLimitAndRevoke revokes Blob URLs on both tab overwrite and MAX_TABS eviction', () => {
  const revoked = [];
  const tracked = new Set(['blob:old-1', 'blob:old-2', 'blob:keep-3']);
  const revokeFn = (u) => revoked.push(u);

  const initial = [
    { id: 'file:/1.png', blobUrl: 'blob:old-1' },
    { id: 'file:/2.png', blobUrl: 'blob:old-2' },
    { id: 'file:/3.png', blobUrl: 'blob:keep-3' },
  ];

  // Appending a 4th tab with maxTabs=3 evicts /1.png and revokes blob:old-1
  const afterEvict = appendTabWithLimitAndRevoke(
    initial,
    { id: 'file:/4.png', blobUrl: 'blob:new-4' },
    3,
    revokeFn,
    tracked
  );
  assert.equal(afterEvict.length, 3);
  assert.deepEqual(revoked, ['blob:old-1']);
  assert.equal(tracked.has('blob:old-1'), false);

  // Replacing /2.png with a new blobUrl revokes blob:old-2
  const afterReplace = appendTabWithLimitAndRevoke(
    afterEvict,
    { id: 'file:/2.png', blobUrl: 'blob:replaced-2' },
    3,
    revokeFn,
    tracked
  );
  assert.equal(afterReplace.length, 3);
  assert.deepEqual(revoked, ['blob:old-1', 'blob:old-2']);
  assert.equal(tracked.has('blob:old-2'), false);
});

test('computeBrowserWsReconnectDelay applies bounded exponential backoff and stops after maxAttempts', () => {
  assert.equal(computeBrowserWsReconnectDelay(1), 1000);
  assert.equal(computeBrowserWsReconnectDelay(2), 2000);
  assert.equal(computeBrowserWsReconnectDelay(5), 16000);
  assert.equal(computeBrowserWsReconnectDelay(7), 16000);
  assert.equal(computeBrowserWsReconnectDelay(9, { maxAttempts: 8 }), null);
});
