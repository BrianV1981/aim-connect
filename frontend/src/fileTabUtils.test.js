import test from 'node:test';
import assert from 'node:assert/strict';

import { DOCS_READER_TAB_ID } from './docsReaderHistory.js';
import {
  canCloseFileTab,
  closeFileTab,
  orderFileTabs,
  togglePinFileTab,
} from './fileTabUtils.js';
import { appendTabWithLimitAndRevoke } from './asyncSessionGuards.js';
import { sanitizeFilesSnapshot } from './sessionLayoutUtils.js';

test('pinning locks tab to the left, blocks close, and unpin restores closeability (#419)', () => {
  const initial = [
    { id: 'file:/a.md', path: '/a.md', label: 'a.md', pinned: false },
    { id: 'file:/b.md', path: '/b.md', label: 'b.md', pinned: false },
    { id: 'file:/c.md', path: '/c.md', label: 'c.md', pinned: false },
  ];

  // Pin c.md -> moves to left of tab strip
  const r1 = togglePinFileTab(initial, 'file:/c.md', 'file:/c.md');
  assert.equal(r1.pinned, true);
  assert.deepEqual(
    r1.tabs.map((t) => t.id),
    ['file:/c.md', 'file:/a.md', 'file:/b.md']
  );
  assert.equal(canCloseFileTab(r1.tabs[0]), false);

  // Attempting to close a pinned tab is a strict no-op
  const closeBlocked = closeFileTab(r1.tabs, 'file:/c.md', 'file:/c.md');
  assert.equal(closeBlocked.closedTab, null);
  assert.equal(closeBlocked.tabs.length, 3);

  // Pinning a second tab (b.md) places it right after existing pinned tabs
  const r2 = togglePinFileTab(r1.tabs, 'file:/b.md', 'file:/b.md');
  assert.deepEqual(
    r2.tabs.map((t) => [t.id, Boolean(t.pinned)]),
    [
      ['file:/c.md', true],
      ['file:/b.md', true],
      ['file:/a.md', false],
    ]
  );

  // Unpinning c.md moves it out of the pinned group and allows closing it
  const r3 = togglePinFileTab(r2.tabs, 'file:/c.md', 'file:/c.md');
  assert.equal(r3.pinned, false);
  assert.deepEqual(
    r3.tabs.map((t) => [t.id, Boolean(t.pinned)]),
    [
      ['file:/b.md', true],
      ['file:/c.md', false],
      ['file:/a.md', false],
    ]
  );

  const closed = closeFileTab(r3.tabs, 'file:/c.md', 'file:/c.md');
  assert.equal(closed.closedTab?.id, 'file:/c.md');
  assert.deepEqual(
    closed.tabs.map((t) => t.id),
    ['file:/b.md', 'file:/a.md']
  );
  assert.equal(closed.activeTabId, 'file:/a.md');
});

test('pinning Docs Reader tab promotes it to a dedicated pinned file tab (#419)', () => {
  const initial = [
    { id: 'file:/app.js', path: '/app.js', label: 'app.js', pinned: false },
    { id: DOCS_READER_TAB_ID, path: '/HANDOFF.md', label: 'HANDOFF', isDocsReader: true, pinned: false },
  ];

  const res = togglePinFileTab(initial, DOCS_READER_TAB_ID, DOCS_READER_TAB_ID);
  assert.equal(res.pinned, true);
  assert.equal(res.activeTabId, 'file:/HANDOFF.md');
  assert.deepEqual(
    res.tabs.map((t) => ({ id: t.id, pinned: Boolean(t.pinned), isDocsReader: Boolean(t.isDocsReader) })),
    [
      { id: 'file:/HANDOFF.md', pinned: true, isDocsReader: false },
      { id: 'file:/app.js', pinned: false, isDocsReader: false },
    ]
  );
});

test('MAX_TABS eviction protects pinned tabs and session snapshot preserves pinned flag (#419)', () => {
  const revoked = [];
  let tabs = [
    { id: 'file:/pinned.png', path: '/pinned.png', pinned: true, blobUrl: 'blob:keep' },
    { id: 'file:/old.png', path: '/old.png', pinned: false, blobUrl: 'blob:evict' },
    { id: 'file:/mid.png', path: '/mid.png', pinned: false, blobUrl: 'blob:mid' },
  ];
  tabs = appendTabWithLimitAndRevoke(
    tabs,
    { id: 'file:/new.png', path: '/new.png', pinned: false, blobUrl: 'blob:new' },
    3,
    (u) => revoked.push(u)
  );
  assert.deepEqual(revoked, ['blob:evict']);
  assert.deepEqual(
    orderFileTabs(tabs).map((t) => t.id),
    ['file:/pinned.png', 'file:/mid.png', 'file:/new.png']
  );

  const snap = sanitizeFilesSnapshot({
    openFiles: [
      { path: '/regular.md', label: 'regular.md', pinned: false },
      { path: '/pinned.md', label: 'pinned.md', pinned: true },
    ],
    activePath: '/pinned.md',
  });
  assert.deepEqual(
    snap.openFiles.map((f) => [f.path, f.pinned]),
    [
      ['/pinned.md', true],
      ['/regular.md', false],
    ]
  );
});
