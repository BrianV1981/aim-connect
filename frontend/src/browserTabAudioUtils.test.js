import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  resolveTabSpeakerUi,
  toggleTabMutedInList,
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
