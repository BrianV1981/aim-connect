import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  loadSessionLayoutMap,
  normalizeStageMode,
  renameSessionLayout,
  resolveSessionLayoutOnSwitch,
  saveSessionLayoutMap,
  upsertSessionLayout,
} from './sessionLayoutUtils.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

test('sessionLayoutUtils remembers CHAT VIEW vs RAW TERM stageMode per session (#416)', () => {
  assert.equal(normalizeStageMode('chat'), 'chat');
  assert.equal(normalizeStageMode('pty'), 'pty');
  assert.equal(normalizeStageMode('invalid'), '');

  const backing = new Map();
  const storage = {
    getItem: (k) => (backing.has(k) ? backing.get(k) : null),
    setItem: (k, v) => backing.set(k, String(v)),
  };

  let map = {};
  map = upsertSessionLayout(map, 'aim-connect', { pane: 'terminal', stageMode: 'chat', updatedAt: 100 });
  map = upsertSessionLayout(map, 'baseball-mmo', { pane: 'terminal', stageMode: 'pty', updatedAt: 200 });
  saveSessionLayoutMap(map, storage);

  const reloaded = loadSessionLayoutMap(storage);
  assert.equal(reloaded['aim-connect'].stageMode, 'chat');
  assert.equal(reloaded['baseball-mmo'].stageMode, 'pty');

  // Per-session mode restores each session's own remembered stageMode
  const toMmo = resolveSessionLayoutOnSwitch({
    layoutMode: 'per-session',
    layoutMap: reloaded,
    targetSession: 'baseball-mmo',
    currentStageMode: 'chat',
    defaultStageMode: 'chat',
  });
  assert.equal(toMmo.stageMode, 'pty');

  const backToConnect = resolveSessionLayoutOnSwitch({
    layoutMode: 'per-session',
    layoutMap: reloaded,
    targetSession: 'aim-connect',
    currentStageMode: 'pty',
    defaultStageMode: 'chat',
  });
  assert.equal(backToConnect.stageMode, 'chat');

  // Unvisited session falls back to defaultStageMode rather than leaking previous session's RAW TERM
  const toUnvisited = resolveSessionLayoutOnSwitch({
    layoutMode: 'per-session',
    layoutMap: reloaded,
    targetSession: 'aim-calendar',
    currentStageMode: 'pty',
    defaultStageMode: 'chat',
  });
  assert.equal(toUnvisited.stageMode, 'chat');

  // Global mode carries currentStageMode across sessions
  const globalSwitch = resolveSessionLayoutOnSwitch({
    layoutMode: 'global',
    layoutMap: reloaded,
    targetSession: 'aim-connect',
    currentStageMode: 'pty',
    defaultStageMode: 'chat',
  });
  assert.equal(globalSwitch.stageMode, 'pty');

  // Session rename preserves remembered stageMode
  const renamed = renameSessionLayout(reloaded, 'baseball-mmo', 'baseball-mmo-v2');
  assert.equal(renamed['baseball-mmo-v2'].stageMode, 'pty');
});

test('App.jsx persists and restores per-session stageMode across switches (#416)', () => {
  const appJsx = fs.readFileSync(path.join(__dirname, 'App.jsx'), 'utf8');
  assert.match(appJsx, /stageMode:\s*next/);
  assert.match(appJsx, /currentStageMode:\s*agentStageModeRef\.current/);
  assert.match(appJsx, /setAgentStageModeState\(resolved\.stageMode\)/);
});
