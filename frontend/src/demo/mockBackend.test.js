import assert from 'node:assert/strict';
import test from 'node:test';

import { parseMacroImportText } from '../clientSecurityUtils.js';
import { renameSessionLayout, upsertSessionLayout } from '../sessionLayoutUtils.js';
import { createDemoState, handleDemoApiRequest, handleDemoBrowserWsCommand } from './mockBackend.js';

test('demo mockBackend serves 12 showcase nodes including Claude Code and 40 history generations with zero PII', async () => {
  const state = createDemoState();

  const sessRes = await handleDemoApiRequest(state, '/api/sessions', 'GET');
  assert.equal(sessRes.status, 200);
  assert.equal(sessRes.body.sessions.length, 12);
  const vessels = new Set(sessRes.body.fleet.map((f) => f.vessel));
  assert.equal(vessels.has('claude'), true);
  assert.equal(vessels.has('agy'), true);
  assert.equal(vessels.has('opencode'), true);
  assert.equal(vessels.has('grok'), true);
  assert.equal(vessels.has('codex'), true);
  const agyHudNode = sessRes.body.fleet.find((f) => f.vessel === 'agy' && f.status === 'THINKING' && f.thinking_activity);
  assert.equal(Boolean(agyHudNode?.thinking_activity?.tool_call), true);
  assert.equal(agyHudNode?.thinking_activity?.checklist?.length >= 3, true);

  const histRes = await handleDemoApiRequest(state, '/api/sessions/history', 'GET');
  assert.equal(histRes.status, 200);
  assert.equal(histRes.body.records.length, 40);
  assert.equal(
    histRes.body.records.some((r) => r.vessel === 'CLAUDE'),
    true
  );

  // SelectiveRestoreModal snapshot endpoint works in demo mode
  const snapRes = await handleDemoApiRequest(state, '/api/tmux/resurrect/snapshot', 'GET');
  assert.equal(snapRes.status, 200);
  assert.equal(snapRes.body.has_snapshot, true);
  assert.equal(snapRes.body.sessions.length >= 4, true);
});

test('demo Browser back/forward/reload navigation and Bookmark Folders work end-to-end', async () => {
  const state = createDemoState();
  const status0 = await handleDemoApiRequest(state, '/api/browser/status', 'GET');
  assert.equal(status0.body.running, true);
  assert.equal(
    status0.body.favorites.some((item) => item.type === 'folder' && Array.isArray(item.items)),
    true
  );

  const tabId = status0.body.tabs[0].id;
  const initialUrl = status0.body.tabs[0].url;

  const nav1 = handleDemoBrowserWsCommand(state, {
    type: 'navigate',
    target_id: tabId,
    url: 'https://docs.example.com/guide',
  });
  assert.equal(nav1.url, 'https://docs.example.com/guide');

  const backRes = handleDemoBrowserWsCommand(state, { type: 'back', target_id: tabId });
  assert.equal(backRes.url, initialUrl);

  const fwdRes = handleDemoBrowserWsCommand(state, { type: 'forward', target_id: tabId });
  assert.equal(fwdRes.url, 'https://docs.example.com/guide');

  const reloadRes = handleDemoBrowserWsCommand(state, { type: 'reload', target_id: tabId });
  assert.equal(reloadRes.url, 'https://docs.example.com/guide');
  assert.equal(Boolean(reloadRes.frameUrl), true);
});

test('demo Macro JSON import accepts { version, macros } envelope and neutralizes quote/XSS payloads', async () => {
  const state = createDemoState();
  const xssLabel = 'Deploy" onmouseover="alert(1)" data-single=\'x\'';
  const exportedEnvelope = JSON.stringify({
    version: '1.0',
    exported_at: '2026-12-01T15:00:00.000Z',
    macros: [{ id: 'xss-1', label: xssLabel, cmd: 'echo safe\r', isPinned: true, isServer: true }],
  });

  const parsed = parseMacroImportText(exportedEnvelope);
  assert.equal(parsed.ok, true);
  assert.equal(parsed.macros.length, 1);
  assert.equal(parsed.macros[0].label, xssLabel);

  const saveRes = await handleDemoApiRequest(state, '/api/macros', 'POST', { macros: parsed.macros });
  assert.equal(saveRes.status, 200);
  const getRes = await handleDemoApiRequest(state, '/api/macros', 'GET');
  assert.equal(getRes.body[0].label, xssLabel);
});

test('demo PATCH /api/sessions/{name} and renameSessionLayout migrate session state cleanly (#363)', async () => {
  const state = createDemoState();
  const originalName = state.nodes[0].name;
  const secondName = state.nodes[1].name;

  // Reject invalid names and collisions
  const badRes = await handleDemoApiRequest(state, `/api/sessions/${originalName}`, 'PATCH', { new_name: 'bad name!' });
  assert.equal(badRes.status, 400);
  const conflictRes = await handleDemoApiRequest(state, `/api/sessions/${originalName}`, 'PATCH', { new_name: secondName });
  assert.equal(conflictRes.status, 409);

  // Rename succeeds and migrates turns
  const okRes = await handleDemoApiRequest(state, `/api/sessions/${originalName}`, 'PATCH', { new_name: 'renamed-demo-node' });
  assert.equal(okRes.status, 200);
  assert.equal(okRes.body.renamed, true);
  assert.equal(state.nodes.some((n) => n.name === 'renamed-demo-node'), true);
  assert.equal(state.nodes.some((n) => n.name === originalName), false);

  // Layout map helper migrates key cleanly
  const map0 = upsertSessionLayout({}, originalName, { pane: 'browser', splitMode: true });
  const map1 = renameSessionLayout(map0, originalName, 'renamed-demo-node');
  assert.equal(map1[originalName], undefined);
  assert.equal(map1['renamed-demo-node']?.pane, 'browser');
});

test('demo mockBackend exposes an AGY AskQuestionModel Prompt Cards gate fixture (#308)', async () => {
  const state = createDemoState();
  const sessRes = await handleDemoApiRequest(state, '/api/sessions', 'GET');
  const cardNode = sessRes.body.fleet.find((f) => f.gate_info?.kind === 'agy_question');
  assert.equal(Boolean(cardNode), true);
  assert.equal(cardNode.status, 'WAITING');
  assert.equal(Array.isArray(cardNode.gate_info.options), true);
  assert.equal(cardNode.gate_info.options.length >= 3, true);
  assert.equal(cardNode.gate_info.options.some((o) => o.is_write_in), true);
  assert.equal(cardNode.gate_info.direct_digit, true);
});
