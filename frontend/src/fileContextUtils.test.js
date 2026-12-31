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
  handleTabAuxClose,
  isFilePreviewUrl,
  parseDraggedAimFile,
  preventMiddleClickAutoscroll,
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
  assert.match(explorerJsx, /Reveal in File Explorer \(Windows \/ Linux\)/);
  assert.ok(
    explorerJsx.indexOf('Reveal in File Explorer (Windows / Linux)') <
      explorerJsx.indexOf('Open in Local PC Browser'),
    'Native File Explorer reveal must appear above the Local PC Browser web viewer action (#433)'
  );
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

test('handleTabAuxClose & preventMiddleClickAutoscroll only intercept middle mouse clicks (#408)', () => {
  let closedCount = 0;
  let prevented = false;
  let stopped = false;

  const leftClick = {
    button: 0,
    preventDefault: () => { prevented = true; },
    stopPropagation: () => { stopped = true; },
  };
  assert.equal(preventMiddleClickAutoscroll(leftClick), false);
  assert.equal(handleTabAuxClose(leftClick, () => { closedCount += 1; }), false);
  assert.equal(closedCount, 0);
  assert.equal(prevented, false);

  const middleClick = {
    button: 1,
    preventDefault: () => { prevented = true; },
    stopPropagation: () => { stopped = true; },
  };
  assert.equal(preventMiddleClickAutoscroll(middleClick), true);
  assert.equal(prevented, true);

  prevented = false;
  assert.equal(handleTabAuxClose(middleClick, () => { closedCount += 1; }), true);
  assert.equal(closedCount, 1);
  assert.equal(prevented, true);
  assert.equal(stopped, true);
});

test('FileExplorer, BrowserPane, and App.css render enlarged .cp-tab-close button and coarse-pointer hit target (#408)', () => {
  const explorerJsx = fs.readFileSync(path.join(__dirname, 'components', 'FileExplorer.jsx'), 'utf8');
  const browserJsx = fs.readFileSync(path.join(__dirname, 'components', 'BrowserPane.jsx'), 'utf8');
  const appCss = fs.readFileSync(path.join(__dirname, 'App.css'), 'utf8');

  assert.match(explorerJsx, /className="cp-tab-close"/);
  assert.match(explorerJsx, /handleTabAuxClose/);
  assert.match(explorerJsx, /preventMiddleClickAutoscroll/);

  assert.match(browserJsx, /className="cp-tab-close"/);
  assert.match(browserJsx, /handleTabAuxClose/);
  assert.match(browserJsx, /preventMiddleClickAutoscroll/);

  assert.match(appCss, /\.cp-tab-close\s*\{[^}]*min-width:\s*22px/);
  assert.match(appCss, /@media\s*\(pointer:\s*coarse\)[\s\S]*\.cp-tab-close\s*\{[^}]*min-width:\s*28px/);
});
