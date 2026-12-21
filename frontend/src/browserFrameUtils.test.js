import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  clampContextMenuPosition,
  describeBlankBrowserTabState,
  isBlankBrowserTabUrl,
  resolveScreencastFrameSrc,
  shouldAutoEnableOperatorControl,
  shouldHandleDocumentPaste,
  shouldReadClipboardFallback,
} from './browserFrameUtils.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

test('resolveScreencastFrameSrc wraps /9j/ base64 JPEG screencast payloads as data URLs (#382)', () => {
  const realCdpJpegB64 = '/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAoHBwgHBgoICAgLCgoLDhgQDg0NDh0VFhEYIx8lJCIfIiEmKzcvJik0KSEiMEExNDk7Pj4+JS5ESUM8SDc9Pjv/wAALCA==';
  assert.equal(
    resolveScreencastFrameSrc(realCdpJpegB64),
    `data:image/jpeg;base64,${realCdpJpegB64}`
  );
});

test('resolveScreencastFrameSrc wraps arbitrary leading-slash base64 payloads and detects PNG/WebP headers', () => {
  const leadingSlashB64 = '/+9A0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz+/==';
  assert.equal(
    resolveScreencastFrameSrc(leadingSlashB64),
    `data:image/jpeg;base64,${leadingSlashB64}`
  );

  const pngB64 = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=';
  assert.equal(
    resolveScreencastFrameSrc(pngB64),
    `data:image/png;base64,${pngB64}`
  );

  const webpB64 = 'UklGRh4AAABXRUJQVlA4TBEAAAAvAAAAAAfQ//73v/+BiOh/AAA=';
  assert.equal(
    resolveScreencastFrameSrc(webpB64),
    `data:image/webp;base64,${webpB64}`
  );
});

test('resolveScreencastFrameSrc preserves demo asset paths, data URLs, blob URLs, and HTTP(S) URLs', () => {
  assert.equal(
    resolveScreencastFrameSrc('./screens/github-connect.webp'),
    './screens/github-connect.webp'
  );
  assert.equal(
    resolveScreencastFrameSrc('/screens/github-connect.webp?v=382'),
    '/screens/github-connect.webp?v=382'
  );
  assert.equal(
    resolveScreencastFrameSrc('https://example.com/preview.png'),
    'https://example.com/preview.png'
  );
  assert.equal(
    resolveScreencastFrameSrc('data:image/jpeg;base64,/9j/4AAQ'),
    'data:image/jpeg;base64,/9j/4AAQ'
  );
  assert.equal(
    resolveScreencastFrameSrc('blob:https://example.com/550e8400-e29b-41d4-a716-446655440000'),
    'blob:https://example.com/550e8400-e29b-41d4-a716-446655440000'
  );
  assert.equal(resolveScreencastFrameSrc(''), '');
});

test('shouldAutoEnableOperatorControl enables interactive control for unleased Operator tabs only', () => {
  assert.equal(shouldAutoEnableOperatorControl(null), true);
  assert.equal(shouldAutoEnableOperatorControl({ id: 'TAB1', lease: '' }), true);
  assert.equal(shouldAutoEnableOperatorControl({ id: 'TAB2', lease: 'phase0-poc' }), false);
});

test('isBlankBrowserTabUrl & describeBlankBrowserTabState distinguish parked about:blank tabs from live pages (#384)', () => {
  assert.equal(isBlankBrowserTabUrl(''), true);
  assert.equal(isBlankBrowserTabUrl('about:blank'), true);
  assert.equal(isBlankBrowserTabUrl('ABOUT:BLANK'), true);
  assert.equal(isBlankBrowserTabUrl('chrome://newtab/'), true);
  assert.equal(isBlankBrowserTabUrl('http://127.0.0.1:5173/'), false);
  assert.equal(isBlankBrowserTabUrl('https://example.com'), false);

  assert.equal(
    describeBlankBrowserTabState({ id: 'T0', url: 'https://example.com', lease: 'agent' }, { agentKey: 'aim-connect' }),
    null
  );

  const leasedBlank = describeBlankBrowserTabState(
    { id: 'T1', url: 'about:blank', lease: 'phase0-poc' },
    { agentKey: 'baseball-mmo' }
  );
  assert.equal(leasedBlank?.isBlank, true);
  assert.equal(leasedBlank?.isLeased, true);
  assert.equal(leasedBlank?.title, 'PARKED ON about:blank');
  assert.match(leasedBlank?.detail || '', /baseball-mmo/i);
  assert.match(leasedBlank?.detail || '', /phase0-poc/i);

  const operatorBlank = describeBlankBrowserTabState({ id: 'T2', url: 'about:blank', lease: '' }, null);
  assert.equal(operatorBlank?.isBlank, true);
  assert.equal(operatorBlank?.isLeased, false);
  assert.equal(operatorBlank?.title, 'NEW BLANK TAB // about:blank');
});


test('clampContextMenuPosition, document paste guard, and clipboard fallback prevent clipping and dropped Ctrl+V (#395)', () => {
  assert.deepEqual(clampContextMenuPosition(100, 120, 800, 600, 220, 250), { left: 100, top: 120 });
  assert.deepEqual(clampContextMenuPosition(760, 560, 800, 600, 220, 250), { left: 572, top: 342 });
  assert.deepEqual(clampContextMenuPosition(-10, 2, 300, 200, 220, 250), { left: 8, top: 8 });

  assert.equal(
    shouldHandleDocumentPaste({
      isOpen: true,
      controlMode: true,
      daemonRunning: true,
      activeTagName: 'CANVAS',
      activeContentEditable: false,
      isInsideBrowserStage: true,
    }),
    true
  );
  // Never hijack paste while typing in URL input, Quick Text, or other editable controls
  assert.equal(
    shouldHandleDocumentPaste({
      isOpen: true,
      controlMode: true,
      daemonRunning: true,
      activeTagName: 'INPUT',
      activeContentEditable: false,
      isInsideBrowserStage: true,
    }),
    false
  );
  assert.equal(
    shouldHandleDocumentPaste({
      isOpen: true,
      controlMode: true,
      daemonRunning: true,
      activeTagName: 'DIV',
      activeContentEditable: true,
      isInsideBrowserStage: true,
    }),
    false
  );
  assert.equal(
    shouldHandleDocumentPaste({
      isOpen: true,
      controlMode: false,
      daemonRunning: true,
      activeTagName: 'CANVAS',
      activeContentEditable: false,
      isInsideBrowserStage: true,
    }),
    false
  );

  assert.equal(shouldReadClipboardFallback(1000, 1030, 120), false);
  assert.equal(shouldReadClipboardFallback(1000, 1200, 120), true);

  const paneSource = fs.readFileSync(path.join(__dirname, 'components', 'BrowserPane.jsx'), 'utf8');
  assert.match(paneSource, /context_probe/);
  assert.match(paneSource, /navigator\.clipboard\?\.readText/);
  assert.match(paneSource, /Pass Right-Click to Page/);
});
