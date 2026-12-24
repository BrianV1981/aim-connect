import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  buildFileUri,
  clampFloatingMenuPosition,
  dedupeStagedAttachment,
  extractLocalPathFromBrowserUrl,
  isFilePreviewUrl,
  parseDraggedAimFile,
} from './fileContextUtils.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

test('extractLocalPathFromBrowserUrl parses file:// and /api/file/view URLs cleanly (#405)', () => {
  assert.equal(
    extractLocalPathFromBrowserUrl('file:///workspace/demo/index.html'),
    '/workspace/demo/index.html'
  );
  assert.equal(
    extractLocalPathFromBrowserUrl('file:///workspace/demo/my%20file.md#section'),
    '/workspace/demo/my file.md'
  );
  assert.equal(
    extractLocalPathFromBrowserUrl('https://aim.example.com/api/file/view?path=%2Fworkspace%2Fdemo%2FREADME.md&vt=abc'),
    '/workspace/demo/README.md'
  );
  assert.equal(
    extractLocalPathFromBrowserUrl('/api/file/view?path=%2Fworkspace%2Fdemo&vt=abc'),
    '/workspace/demo'
  );
  assert.equal(extractLocalPathFromBrowserUrl('https://example.com/docs'), '');
  assert.equal(isFilePreviewUrl('file:///workspace/demo/app.py'), true);
  assert.equal(isFilePreviewUrl('https://example.com'), false);
  assert.equal(buildFileUri('/workspace/demo/my file.md'), 'file:///workspace/demo/my%20file.md');
});

test('clampFloatingMenuPosition keeps FileExplorer context menu inside viewport (#405)', () => {
  const pos = clampFloatingMenuPosition(580, 400, 600, 420, 220, 260);
  assert.ok(pos.left <= 600 - 220 - 8);
  assert.ok(pos.top <= 420 - 260 - 8);
  assert.ok(pos.left >= 8 && pos.top >= 8);
});

test('dedupeStagedAttachment and parseDraggedAimFile support drag-to-chat (#405)', () => {
  const fakeDt = {
    getData: (type) =>
      type === 'application/x-aim-file'
        ? JSON.stringify({ path: '/workspace/demo/app.py', name: 'app.py', isDir: false })
        : '',
  };
  assert.deepEqual(parseDraggedAimFile(fakeDt), {
    path: '/workspace/demo/app.py',
    name: 'app.py',
    isDir: false,
  });

  const existing = [{ id: 'f-1', filename: 'app.py', path: '/workspace/demo/app.py', kind: 'file' }];
  const deduped = dedupeStagedAttachment(existing, {
    id: 'f-2',
    filename: 'app.py',
    path: '/workspace/demo/app.py',
    kind: 'file',
  });
  assert.equal(deduped.length, 1);

  const added = dedupeStagedAttachment(existing, {
    id: 'f-3',
    filename: 'README.md',
    path: '/workspace/demo/README.md',
    kind: 'file',
  });
  assert.equal(added.length, 2);
});

test('FileExplorer, BrowserPane, and App wire context menus, Local Browser, Reveal, & Drag-to-Chat (#405)', () => {
  const utilsJs = fs.readFileSync(path.join(__dirname, 'fileContextUtils.js'), 'utf8');
  const explorerJsx = fs.readFileSync(path.join(__dirname, 'components', 'FileExplorer.jsx'), 'utf8');
  const browserJsx = fs.readFileSync(path.join(__dirname, 'components', 'BrowserPane.jsx'), 'utf8');
  const appJsx = fs.readFileSync(path.join(__dirname, 'App.jsx'), 'utf8');

  assert.match(utilsJs, /\/api\/file\/view-ticket/);
  assert.match(utilsJs, /\/api\/file\/reveal/);
  assert.match(utilsJs, /\/api\/file\/download/);

  assert.match(explorerJsx, /files-context-menu/);
  assert.match(explorerJsx, /mintAndOpenInLocalBrowser/);
  assert.match(explorerJsx, /revealFileOnHostPc/);
  assert.match(explorerJsx, /\/api\/file\/rename/);
  assert.match(explorerJsx, /\/api\/file\/duplicate/);
  assert.match(explorerJsx, /application\/x-aim-file/);
  assert.match(explorerJsx, /onOpenInBrowser/);

  assert.match(browserJsx, /extractLocalPathFromBrowserUrl/);
  assert.match(browserJsx, /Open in Files Editor/);
  assert.match(browserJsx, /Open in Local PC Browser/);
  assert.match(browserJsx, /Reveal on PC/);

  assert.match(appJsx, /parseDraggedAimFile/);
  assert.match(appJsx, /onOpenInBrowser=/);
  assert.match(appJsx, /onOpenFileInExplorer=/);
});
