import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  classifyComposerKeyAction,
  isSessionInterruptible,
  resolveSessionInterruptSequence,
  shouldHandleChatViewEscape,
} from './composerUtils.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

test('resolveSessionInterruptSequence maps every CLI harness to Esc or Ctrl+C (#400)', () => {
  assert.equal(resolveSessionInterruptSequence({ vessel: 'AGY', status: 'THINKING' }), '\x1b');
  assert.equal(resolveSessionInterruptSequence({ vessel: 'OC', status: 'THINKING' }), '\x1b');
  assert.equal(resolveSessionInterruptSequence({ vessel: 'OPENCODE', status: 'THINKING' }), '\x1b');
  assert.equal(resolveSessionInterruptSequence({ vessel: 'CLAUDE', status: 'THINKING' }), '\x1b');
  assert.equal(resolveSessionInterruptSequence({ vessel: 'CDX', status: 'THINKING' }), '\x1b');
  assert.equal(resolveSessionInterruptSequence({ vessel: 'GEMINI', status: 'THINKING' }), '\x1b');
  assert.equal(resolveSessionInterruptSequence({ vessel: 'GROK', status: 'THINKING' }), '\x03');
  assert.equal(resolveSessionInterruptSequence({ vessel: 'GROK', status: 'WAITING' }), '\x1b');
  assert.equal(resolveSessionInterruptSequence({ vessel: 'AIDER', status: 'THINKING' }), '\x03');
  assert.equal(resolveSessionInterruptSequence({ vessel: 'shell', status: 'THINKING' }), '\x03');
});

test('isSessionInterruptible detects THINKING, WAITING, or pending optimistic turn (#400)', () => {
  assert.equal(isSessionInterruptible({ status: 'THINKING', pendingOptimisticCount: 0 }), true);
  assert.equal(isSessionInterruptible({ status: 'WAITING', pendingOptimisticCount: 0 }), true);
  assert.equal(isSessionInterruptible({ status: 'IDLE', pendingOptimisticCount: 1 }), true);
  assert.equal(isSessionInterruptible({ status: 'IDLE', pendingOptimisticCount: 0 }), false);
});

test('classifyComposerKeyAction emits interrupt on Escape only when canInterrupt && !slashMenuOpen (#400)', () => {
  assert.equal(classifyComposerKeyAction({ key: 'Escape' }, { slashMenuOpen: true, canInterrupt: true }), 'slash_dismiss');
  assert.equal(classifyComposerKeyAction({ key: 'Escape' }, { slashMenuOpen: false, canInterrupt: true }), 'interrupt');
  assert.equal(classifyComposerKeyAction({ key: 'Escape' }, { slashMenuOpen: false, canInterrupt: false }), 'none');
  assert.equal(classifyComposerKeyAction({ key: 'Escape' }, { slashMenuOpen: false }), 'none');
});

test('shouldHandleChatViewEscape guards against modals, other panes, and non-chat modes (#400)', () => {
  const base = {
    isAuthenticated: true,
    showLiveChat: true,
    hasOpenModal: false,
    slashMenuOpen: false,
    canInterrupt: true,
    targetInOtherPane: false,
    targetIsOtherTextInput: false,
  };
  assert.equal(shouldHandleChatViewEscape(base), true);
  assert.equal(shouldHandleChatViewEscape({ ...base, showLiveChat: false }), false);
  assert.equal(shouldHandleChatViewEscape({ ...base, hasOpenModal: true }), false);
  assert.equal(shouldHandleChatViewEscape({ ...base, slashMenuOpen: true }), false);
  assert.equal(shouldHandleChatViewEscape({ ...base, canInterrupt: false }), false);
  assert.equal(shouldHandleChatViewEscape({ ...base, targetInOtherPane: true }), false);
  assert.equal(shouldHandleChatViewEscape({ ...base, targetIsOtherTextInput: true }), false);
});

test('App.jsx and LiveTranscriptStage.jsx wire Chat View Escape & red Stop-sign button (#400, #406)', () => {
  const appJsx = fs.readFileSync(path.join(__dirname, 'App.jsx'), 'utf8');
  const stageJsx = fs.readFileSync(path.join(__dirname, 'components', 'LiveTranscriptStage.jsx'), 'utf8');
  assert.match(appJsx, /interruptActiveSession/);
  assert.match(appJsx, /shouldHandleChatViewEscape/);
  assert.match(appJsx, /ld-send-btn is-stop/);
  assert.match(appJsx, /stopSign/);
  assert.doesNotMatch(appJsx, /STOP \(ESC\)/);
  assert.match(appJsx, /onInterruptSession/);
  assert.match(stageJsx, /onInterruptSession/);
  assert.match(stageJsx, /CANCEL \(ESC\)|STOP \(ESC\)/);
});
