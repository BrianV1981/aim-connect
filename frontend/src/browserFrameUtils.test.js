import test from 'node:test';
import assert from 'node:assert/strict';
import {
  resolveScreencastFrameSrc,
  shouldAutoEnableOperatorControl,
} from './browserFrameUtils.js';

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
