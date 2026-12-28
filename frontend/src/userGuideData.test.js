import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  GUIDE_CATEGORIES,
  USER_GUIDE_SECTIONS,
  USER_GUIDE_SHORTCUTS,
  searchUserGuide,
} from './userGuideData.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

test('user guide covers all major AIM-Connect modules with valid categories & shortcuts (#420)', () => {
  assert.ok(USER_GUIDE_SECTIONS.length >= 10);
  assert.ok(USER_GUIDE_SHORTCUTS.length >= 8);
  const validCats = new Set(GUIDE_CATEGORIES.map((c) => c.id));
  const ids = new Set();
  for (const sec of USER_GUIDE_SECTIONS) {
    assert.ok(sec.id && !ids.has(sec.id), `duplicate or missing id: ${sec.id}`);
    ids.add(sec.id);
    assert.ok(validCats.has(sec.category), `invalid category: ${sec.category}`);
    assert.ok(sec.title && sec.summary);
    assert.ok(Array.isArray(sec.controls) && sec.controls.length > 0);
  }
});

test('searchUserGuide filters by category, ranks title/keyword matches, and highlights controls (#420)', () => {
  // All sections returned on empty query
  const all = searchUserGuide(USER_GUIDE_SECTIONS, '', 'all');
  assert.equal(all.length, USER_GUIDE_SECTIONS.length);

  // Category filter narrows cleanly
  const filesOnly = searchUserGuide(USER_GUIDE_SECTIONS, '', 'files');
  assert.ok(filesOnly.length >= 2);
  assert.ok(filesOnly.every((r) => r.section.category === 'files'));

  // Multi-token search ranks Inline Image Editor first for "save as copy"
  const imgMatches = searchUserGuide(USER_GUIDE_SECTIONS, 'save as copy', 'all');
  assert.ok(imgMatches.length >= 1);
  assert.equal(imgMatches[0].section.id, 'inline-image-editor');
  assert.ok(imgMatches[0].matchedControls.some((c) => c.control.includes('Save')));

  // Searching "unpin" surfaces File Explorer & Troubleshooting
  const pinMatches = searchUserGuide(USER_GUIDE_SECTIONS, 'unpin', 'all');
  assert.ok(pinMatches.some((r) => r.section.id === 'file-explorer-pinned-tabs'));

  // Searching "co-pilot" finds Co-Pilot Browser and File Explorer
  const cpMatches = searchUserGuide(USER_GUIDE_SECTIONS, 'co-pilot', 'all');
  assert.ok(cpMatches.some((r) => r.section.id === 'copilot-browser'));

  // Non-existent query returns empty
  assert.deepEqual(searchUserGuide(USER_GUIDE_SECTIONS, 'zxq-nonexistent-term', 'all'), []);
});

test('SettingsModal locks uniform left-rail frame across all tabs and wires USER GUIDE (#420, #421, #422)', () => {
  const settingsSrc = fs.readFileSync(path.join(__dirname, 'components', 'SettingsModal.jsx'), 'utf8');
  const catalogSrc = fs.readFileSync(path.join(__dirname, 'settingsCatalog.js'), 'utf8');
  const appCss = fs.readFileSync(path.join(__dirname, 'App.css'), 'utf8');
  assert.match(settingsSrc, /UserGuidePanel/);
  assert.match(settingsSrc, /settings-modal-shell/);
  assert.match(settingsSrc, /settings-left-rail/);
  assert.match(catalogSrc, /id:\s*'guide',\s*label:\s*'USER GUIDE'/);
  assert.doesNotMatch(settingsSrc, /guide-wide/);
  assert.match(appCss, /\.ld-modal-card\.settings-modal-shell\s*\{[\s\S]*width:\s*min\(1080px,\s*95vw\)[\s\S]*height:\s*min\(86vh,\s*840px\)/);
  assert.match(appCss, /scrollbar-gutter:\s*stable/);

  const publicDir = path.resolve(__dirname, '../public');
  const screenshots = USER_GUIDE_SECTIONS.map((s) => s.screenshot?.src).filter(Boolean);
  assert.ok(screenshots.length >= 6);
  for (const src of screenshots) {
    const absPath = path.join(publicDir, src.replace(/^\/+/, ''));
    assert.ok(fs.existsSync(absPath), `Missing guide screenshot asset: ${src}`);
    assert.ok(fs.statSync(absPath).size > 5000, `Guide screenshot unexpectedly tiny: ${src}`);
  }
});
