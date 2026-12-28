import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  getOtherClosableTabIds,
  getOtherMutableTabIds,
  getRightClosableTabIds,
  orderBrowserTabs,
  resolveNewTabUrl,
  resolveTabSpeakerUi,
  toggleTabMutedInList,
  toggleTabPinnedInList,
} from './browserTabAudioUtils.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

test('toggleTabMutedInList updates only target tab immutably (#423)', () => {
  const tabs = [
    { id: 't1', title: 'YouTube', muted: false },
    { id: 't2', title: 'Docs', muted: false },
  ];

  const muted1 = toggleTabMutedInList(tabs, 't1', true);
  assert.equal(muted1[0].muted, true);
  assert.equal(muted1[1].muted, false);
  assert.equal(tabs[0].muted, false);

  const toggled = toggleTabMutedInList(muted1, 't1');
  assert.equal(toggled[0].muted, false);
});

test('resolveTabSpeakerUi switches volume vs volumeOff icon and labels cleanly (#423)', () => {
  const unmuted = resolveTabSpeakerUi({ id: 't1', muted: false }, 'YouTube');
  assert.equal(unmuted.muted, false);
  assert.equal(unmuted.icon, 'volume');
  assert.match(unmuted.ariaLabel, /Mute YouTube/);

  const muted = resolveTabSpeakerUi({ id: 't1', muted: true }, 'YouTube');
  assert.equal(muted.muted, true);
  assert.equal(muted.icon, 'volumeOff');
  assert.match(muted.ariaLabel, /Unmute YouTube/);
});

test('BrowserPane and App.css wire per-tab speaker mute button (#423)', () => {
  const paneSrc = fs.readFileSync(path.join(__dirname, 'components', 'BrowserPane.jsx'), 'utf8');
  const cssSrc = fs.readFileSync(path.join(__dirname, 'App.css'), 'utf8');
  assert.match(paneSrc, /\/api\/browser\/tabs\/\$\{encodeURIComponent\(tab\.id\)\}\/mute/);
  assert.match(paneSrc, /cp-tab-audio/);
  assert.match(paneSrc, /resolveTabSpeakerUi/);
  assert.match(cssSrc, /\.cp-tab-audio\.is-muted/);
});

test('orderBrowserTabs and toggleTabPinnedInList lock pinned tabs to the left (#424)', () => {
  const tabs = [
    { id: 't1', title: 'A', pinned: false },
    { id: 't2', title: 'B', pinned: false },
    { id: 't3', title: 'C', pinned: false },
  ];
  const pinnedC = toggleTabPinnedInList(tabs, 't3', true);
  assert.deepEqual(pinnedC.map((t) => t.id), ['t3', 't1', 't2']);
  assert.equal(pinnedC[0].pinned, true);

  const pinnedB = toggleTabPinnedInList(pinnedC, 't2', true);
  assert.deepEqual(pinnedB.map((t) => t.id), ['t3', 't2', 't1']);

  const unpinnedC = toggleTabPinnedInList(pinnedB, 't3', false);
  assert.deepEqual(unpinnedC.map((t) => t.id), ['t2', 't3', 't1']);
  assert.deepEqual(orderBrowserTabs(unpinnedC).map((t) => t.id), ['t2', 't3', 't1']);
});

test('closable and mutable tab filters respect pinned tabs and target index (#424)', () => {
  const tabs = [
    { id: 'p1', pinned: true, muted: false },
    { id: 't2', pinned: false, muted: true },
    { id: 't3', pinned: false, muted: false },
    { id: 't4', pinned: false, muted: false },
  ];
  assert.deepEqual(getOtherClosableTabIds(tabs, 't3'), ['t2', 't4']);
  assert.deepEqual(getRightClosableTabIds(tabs, 't2'), ['t3', 't4']);
  assert.deepEqual(getRightClosableTabIds(tabs, 'p1'), ['t2', 't3', 't4']);
  assert.deepEqual(getOtherMutableTabIds(tabs, 't3'), ['p1', 't4']);
});

test('resolveNewTabUrl honors explicit URL override then saved default_new_tab_url (#424)', () => {
  assert.equal(resolveNewTabUrl({ default_new_tab_url: 'https://google.com' }, ''), 'https://google.com');
  assert.equal(resolveNewTabUrl({ default_new_tab_url: 'https://google.com' }, 'https://github.com'), 'https://github.com');
  assert.equal(resolveNewTabUrl(null, ''), 'about:blank');
});

test('BrowserPane wires tab right-click context menu, pin protection, and reload/duplicate endpoints (#424)', () => {
  const paneSrc = fs.readFileSync(path.join(__dirname, 'components', 'BrowserPane.jsx'), 'utf8');
  assert.match(paneSrc, /tabContextMenu/);
  assert.match(paneSrc, /\/api\/browser\/tabs\/\$\{encodeURIComponent\([^)]+\)\}\/pin/);
  assert.match(paneSrc, /\/api\/browser\/tabs\/\$\{encodeURIComponent\([^)]+\)\}\/reload/);
  assert.match(paneSrc, /Mute All Other Tabs/);
  assert.match(paneSrc, /Close Tabs to the Right/);
  assert.match(paneSrc, /cp-tab-pin-mark/);
});
