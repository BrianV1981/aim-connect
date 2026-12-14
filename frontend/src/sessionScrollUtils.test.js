import test from 'node:test';
import assert from 'node:assert/strict';
import { resolveAgentStageToggleMeta } from './sessionScrollUtils.js';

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
