import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import { deriveFleetTaskChip } from './fleetFilterUtils.js';
import { resolveBackgroundTasksModel, resolveThinkingActivityModel } from './thinkingActivityUtils.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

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


test('resolveBackgroundTasksModel and deriveFleetTaskChip separate background tasks from THINKING (#393)', () => {
  assert.equal(resolveBackgroundTasksModel(null), null);
  assert.equal(
    resolveBackgroundTasksModel({
      status: 'THINKING',
      background_tasks: [{ started_at: '21:50:06', label: 'Batch-generate 14 scenes' }],
    }),
    null
  );

  const bgModel = resolveBackgroundTasksModel({
    status: 'IDLE',
    background_tasks: [{ started_at: '21:50:06', label: 'Batch-generate 14 scenes' }],
  });
  assert.deepEqual(bgModel, {
    count: 1,
    tasks: [{ startedAt: '21:50:06', label: 'Batch-generate 14 scenes' }],
    signature: '21:50:06:Batch-generate 14 scenes',
  });

  const idleBgChip = deriveFleetTaskChip(
    {
      status: 'IDLE',
      background_task_count: 1,
      background_tasks: [{ started_at: '21:50:06', label: 'Batch-generate 14 scenes' }],
    },
    false,
    'normal',
    false,
    4
  );
  assert.equal(idleBgChip.kind, 'cli');
  assert.equal(idleBgChip.label, '1 BG TASK');
  assert.match(idleBgChip.title, /Batch-generate 14 scenes/);

  const thinkingChip = deriveFleetTaskChip(
    {
      status: 'THINKING',
      background_task_count: 1,
      background_tasks: [{ started_at: '21:50:06', label: 'Batch-generate 14 scenes' }],
    },
    false,
    'normal',
    false,
    4
  );
  assert.equal(thinkingChip.kind, 'typing');
  assert.equal(thinkingChip.label, 'THINKING');

  const stageJsx = fs.readFileSync(path.join(__dirname, 'components', 'LiveTranscriptStage.jsx'), 'utf8');
  assert.match(stageJsx, /resolveBackgroundTasksModel/);
});
