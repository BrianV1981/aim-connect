import assert from 'node:assert/strict';
import test from 'node:test';

import { resolveThinkingActivityModel } from './thinkingActivityUtils.js';

test('resolveThinkingActivityModel returns null when session is not THINKING or lacks activity', () => {
  assert.equal(resolveThinkingActivityModel(null), null);
  assert.equal(
    resolveThinkingActivityModel({
      status: 'IDLE',
      thinking_activity: { tool_call: '● Read(file.py)' },
    }),
    null
  );
  assert.equal(
    resolveThinkingActivityModel({
      status: 'THINKING',
      thinking_activity: { tool_call: '', checklist: [] },
    }),
    null
  );
});

test('resolveThinkingActivityModel normalizes tool_call, step_progress, elapsed, and checklist statuses (#377)', () => {
  const model = resolveThinkingActivityModel({
    status: 'THINKING',
    thinking_activity: {
      tool_call: '● Read(~/aim-ld/ops/oci/aim-connect.service)',
      step_progress: '2/5 steps',
      thought_preview: 'Verifying systemd sandbox directives...',
      elapsed: '1m 14s',
      checklist: [
        { status: 'done', title: 'Audit open tickets' },
        { status: 'in_progress', title: 'Ship OCI hardening' },
        { status: 'pending', title: 'Verify live endpoints' },
        { status: 'failed', title: 'Check legacy socket' },
        { status: 'skipped', title: 'Skip migration' },
      ],
    },
  });

  assert.notEqual(model, null);
  assert.equal(model.toolCall, '● Read(~/aim-ld/ops/oci/aim-connect.service)');
  assert.equal(model.stepProgress, '2/5 steps');
  assert.equal(model.thoughtPreview, 'Verifying systemd sandbox directives...');
  assert.equal(model.elapsed, '1m 14s');
  assert.equal(model.checklist.length, 5);
  assert.deepEqual(
    model.checklist.map((c) => c.symbol),
    ['✓', '●', '○', '✗', '⊘']
  );
  assert.equal(model.signature.includes('2/5 steps'), true);
});
