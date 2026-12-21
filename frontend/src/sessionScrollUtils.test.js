import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import {
  buildLiveStreamSignature,
  resolveAgentStageToggleMeta,
  resolveTurnAssistantSegments,
} from './sessionScrollUtils.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

test('resolveAgentStageToggleMeta shows RAW TERM destination while on chat view and CHAT VIEW while on raw terminal (#383)', () => {
  const fromChat = resolveAgentStageToggleMeta('chat');
  assert.equal(fromChat.label, 'RAW TERM');
  assert.equal(fromChat.icon, 'terminal');
  assert.equal(fromChat.nextMode, 'pty');

  const fromRaw = resolveAgentStageToggleMeta('pty');
  assert.equal(fromRaw.label, 'CHAT VIEW');
  assert.equal(fromRaw.icon, 'message');
  assert.equal(fromRaw.nextMode, 'chat');
});

test('resolveTurnAssistantSegments preserves ordered multi-reply segments and falls back cleanly (#394)', () => {
  const segmentedTurn = {
    idx: 1,
    stamp: '09:38:52',
    user: 'proceed',
    tools: ['read_file(log.md)', 'run_command(npm test)'],
    body: 'Mid reply\n\n---\n\nFinal reply',
    spoken: 'Mid spoken\n\nFinal spoken',
    segments: [
      { stamp: '09:35:21', tools: ['read_file(log.md)'], body: 'Mid reply', spoken: 'Mid spoken' },
      { stamp: '09:38:52', tools: ['run_command(npm test)'], body: 'Final reply', spoken: 'Final spoken' },
    ],
  };

  assert.deepEqual(resolveTurnAssistantSegments(segmentedTurn), segmentedTurn.segments);

  const legacyTurn = {
    idx: 2,
    stamp: '09:40:00',
    user: 'hello',
    tools: ['read_file(a.js)'],
    body: 'Single reply',
    spoken: 'Done.',
  };
  assert.deepEqual(resolveTurnAssistantSegments(legacyTurn), [
    { stamp: '09:40:00', tools: ['read_file(a.js)'], body: 'Single reply', spoken: 'Done.' },
  ]);

  assert.deepEqual(resolveTurnAssistantSegments({ idx: 3, user: 'wait', tools: [], body: '', spoken: '' }), []);

  const sigBefore = buildLiveStreamSignature({
    activeSession: 'baseball-mmo',
    turns: [{ ...segmentedTurn, segments: [segmentedTurn.segments[0]] }],
  });
  const sigAfter = buildLiveStreamSignature({
    activeSession: 'baseball-mmo',
    turns: [segmentedTurn],
  });
  assert.notEqual(sigBefore, sigAfter);

  const stageJsx = fs.readFileSync(path.join(__dirname, 'components', 'LiveTranscriptStage.jsx'), 'utf8');
  assert.match(stageJsx, /resolveTurnAssistantSegments/);
});

