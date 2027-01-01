import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  formatSaveButtonLabel,
  isFileSaveShortcut,
  isTabDirty,
  shouldShowFileSaveButton,
} from './fileSaveUtils.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

test('isTabDirty and shouldShowFileSaveButton expose Save for editable and dirty Markdown tabs (#434)', () => {
  const cleanPy = { type: 'file', path: '/repo/app.py', content: 'x = 1', savedContent: 'x = 1' };
  const dirtyPy = { type: 'file', path: '/repo/app.py', content: 'x = 2', savedContent: 'x = 1' };
  const cleanMd = { type: 'file', path: '/repo/README.md', content: '# Hi', savedContent: '# Hi' };
  const dirtyMd = { type: 'file', path: '/repo/README.md', content: '# Edited', savedContent: '# Hi' };
  const imgTab = { type: 'image', path: '/repo/logo.png' };

  assert.equal(isTabDirty(cleanPy), false);
  assert.equal(isTabDirty(dirtyPy), true);
  assert.equal(isTabDirty(imgTab), false);

  assert.equal(shouldShowFileSaveButton(cleanPy, false, 'preview'), true);
  assert.equal(shouldShowFileSaveButton(cleanMd, true, 'preview'), false);
  assert.equal(shouldShowFileSaveButton(cleanMd, true, 'code'), true);
  assert.equal(shouldShowFileSaveButton(dirtyMd, true, 'preview'), true);
  assert.equal(shouldShowFileSaveButton(imgTab, false, 'code'), false);
  assert.equal(shouldShowFileSaveButton(null, false, 'code'), false);
});

test('isFileSaveShortcut matches Ctrl+S / Cmd+S and rejects Alt+Ctrl+S or plain S (#434)', () => {
  assert.equal(isFileSaveShortcut({ ctrlKey: true, metaKey: false, altKey: false, key: 's' }), true);
  assert.equal(isFileSaveShortcut({ ctrlKey: false, metaKey: true, altKey: false, key: 'S' }), true);
  assert.equal(isFileSaveShortcut({ ctrlKey: true, metaKey: false, altKey: true, key: 's' }), false);
  assert.equal(isFileSaveShortcut({ ctrlKey: false, metaKey: false, altKey: false, key: 's' }), false);
  assert.equal(isFileSaveShortcut({ ctrlKey: true, metaKey: false, altKey: false, key: 'c' }), false);
});

test('formatSaveButtonLabel highlights dirty state and preserves SAVED badge (#434)', () => {
  assert.equal(formatSaveButtonLabel('', false, false), 'SAVE (Ctrl+S)');
  assert.equal(formatSaveButtonLabel('', true, false), '● SAVE (Ctrl+S)');
  assert.equal(formatSaveButtonLabel('', true, true), '● SAVE');
  assert.equal(formatSaveButtonLabel('SAVED ✓', true, false), 'SAVED ✓');
});

test('FileExplorer and App.css wire in-editor Save button, Ctrl+S shortcut, and New File auto-open (#434)', () => {
  const explorerJsx = fs.readFileSync(path.join(__dirname, 'components', 'FileExplorer.jsx'), 'utf8');
  const appCss = fs.readFileSync(path.join(__dirname, 'App.css'), 'utf8');

  assert.match(explorerJsx, /from '\.\.\/fileSaveUtils'/);
  assert.match(explorerJsx, /files-save-btn/);
  assert.match(explorerJsx, /KeyCode\.KeyS/);
  assert.match(explorerJsx, /isFileSaveShortcut/);
  assert.match(explorerJsx, /openFileTab\(createdPath,\s*cleanName,\s*\{\s*forceCode:\s*true\s*\}\)/);
  assert.match(appCss, /\.files-save-btn\.is-dirty/);
});
