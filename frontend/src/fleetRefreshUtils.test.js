import test from 'node:test';
import assert from 'node:assert/strict';

import { createFleetRefreshController } from './fleetRefreshUtils.js';

test('createFleetRefreshController cancels stacked scheduleFast timers on wheel bursts (#429)', async () => {
  const scheduled = new Map();
  let nextId = 1;
  const calls = [];

  const ctrl = createFleetRefreshController({
    fetchFn: async (fresh) => {
      calls.push(fresh);
    },
    fastDelaysMs: [220, 950],
    scheduleTimer: (fn, ms) => {
      const id = nextId++;
      scheduled.set(id, { fn, ms });
      return id;
    },
    clearTimer: (id) => {
      scheduled.delete(id);
    },
  });

  // Simulate 50 rapid wheel-up scroll events
  for (let i = 0; i < 50; i += 1) {
    ctrl.scheduleFast();
  }

  // Only the latest 2 timers survive instead of 150 stacked ?fresh=1 requests
  assert.equal(ctrl.pendingTimerCount, 2);
  assert.equal(scheduled.size, 2);

  for (const [id, { fn }] of [...scheduled.entries()]) {
    scheduled.delete(id);
    fn();
  }
  await Promise.resolve();
  await Promise.resolve();
  assert.deepEqual(calls, [true, true]);

  ctrl.scheduleFast();
  ctrl.dispose();
  assert.equal(ctrl.pendingTimerCount, 0);
  assert.equal(scheduled.size, 0);
});

test('createFleetRefreshController coalesces concurrent in-flight polls to 1 + at most 1 trailing fresh fetch (#429)', async () => {
  const calls = [];
  let releaseFirst;
  let releaseSecond;

  const ctrl = createFleetRefreshController({
    fetchFn: (fresh) => {
      calls.push(fresh);
      return new Promise((resolve) => {
        if (calls.length === 1) releaseFirst = resolve;
        else if (calls.length === 2) releaseSecond = resolve;
        else resolve();
      });
    },
  });

  const p1 = ctrl.run(false);
  assert.equal(ctrl.isInFlight, true);
  // Burst of 10 overlapping polls (including fresh=true) while first is in flight
  for (let i = 0; i < 5; i += 1) void ctrl.run(false);
  for (let i = 0; i < 5; i += 1) void ctrl.run(true);

  assert.deepEqual(calls, [false]);
  releaseFirst();
  await p1;
  await Promise.resolve();

  // Exactly ONE trailing fresh fetch ran
  assert.deepEqual(calls, [false, true]);
  releaseSecond();
  await Promise.resolve();
  assert.equal(ctrl.isInFlight, false);
});
