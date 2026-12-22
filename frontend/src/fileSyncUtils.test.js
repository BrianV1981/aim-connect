import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  FILE_DISK_POLL_MS,
  decideDiskSyncAction,
  hasDiskStatChanged,
  isSyncableFileTab,
  isTabDirty,
} from './fileSyncUtils.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

test('isTabDirty distinguishes clean vs locally edited file tabs (#397)', () => {
  assert.equal(
    isTabDirty({ type: 'file', content: '# Handoff v1', savedContent: '# Handoff v1' }),
    false
  );
  assert.equal(
    isTabDirty({ type: 'file', content: '# Handoff edited', savedContent: '# Handoff v1' }),
    true
  );
  assert.equal(isTabDirty({ type: 'image', path: '/tmp/a.png' }), false);
});

test('hasDiskStatChanged detects mtime or size changes cleanly (#397)', () => {
  const tab = { type: 'file', path: '/tmp/HANDOFF.md', mtime: 1700000100.25, sizeBytes: 120 };
  assert.equal(hasDiskStatChanged(tab, { mtime: 1700000100.25, size_bytes: 120 }), false);
  assert.equal(hasDiskStatChanged(tab, { mtime: 1700000105.0, size_bytes: 120 }), true);
  assert.equal(hasDiskStatChanged(tab, { mtime: 1700000100.25, size_bytes: 140 }), true);
  assert.equal(
    hasDiskStatChanged({ type: 'file', path: '/tmp/HANDOFF.md', mtime: null }, { mtime: 1700000100 }),
    true
  );
  assert.equal(
    hasDiskStatChanged({ type: 'video', path: '/tmp/clip.mp4', sizeBytes: 1024 }, { mtime: 1700000100, size_bytes: 1024 }),
    false
  );
  assert.equal(
    hasDiskStatChanged({ type: 'video', path: '/tmp/clip.mp4', sizeBytes: 1024 }, { mtime: 1700000100, size_bytes: 2048 }),
    true
  );
});

test('decideDiskSyncAction reloads clean changed tabs and marks dirty changed tabs as conflict (#397)', () => {
  const cleanTab = {
    id: 'docs:reader',
    type: 'file',
    path: '/tmp/HANDOFF.md',
    content: '# Old',
    savedContent: '# Old',
    mtime: 100,
  };
  assert.equal(decideDiskSyncAction(cleanTab, { mtime: 100 }), 'noop');
  assert.equal(decideDiskSyncAction(cleanTab, { mtime: 105 }), 'reload');

  const dirtyTab = {
    ...cleanTab,
    content: '# Unsaved Operator Edit',
  };
  assert.equal(decideDiskSyncAction(dirtyTab, { mtime: 105 }), 'conflict');
  assert.equal(
    decideDiskSyncAction({ id: 'diff:a', type: 'diff', path: '/tmp/a' }, { mtime: 105 }),
    'noop'
  );
  assert.equal(isSyncableFileTab({ id: 'file:/tmp/a', type: 'file', path: '/tmp/a', lazyPending: true }), false);
});

test('FileExplorer wires disk sync on tab click, re-open, focus/visibility, refreshTree, and polling (#397)', () => {
  assert.ok(FILE_DISK_POLL_MS >= 1000 && FILE_DISK_POLL_MS <= 10000);
  const explorerJsx = fs.readFileSync(path.join(__dirname, 'components', 'FileExplorer.jsx'), 'utf8');
  assert.match(explorerJsx, /\/api\/file\/stat\?path=/);
  assert.match(explorerJsx, /syncTabFromDisk/);
  assert.match(explorerJsx, /visibilitychange/);
  assert.match(explorerJsx, /decideDiskSyncAction/);
});
