import assert from 'node:assert/strict';
import test from 'node:test';

import { sanitizeScrollbackHtml } from './scrollbackSelection.js';

test('sanitizeScrollbackHtml externalizes safe http/https/mailto OSC-8 links and strips unsafe protocols', () => {
  const rawHtml = [
    'Build log: <a href="https://github.com/BrianV1981/aim-connect/pull/358">PR #358</a>',
    'Local dev: <a href="http://localhost:8000/api/health">health</a>',
    'Contact: <a href="mailto:ops@example.com">ops@example.com</a>',
    'XSS attempt: <a href="javascript:alert(1)">click-me</a>',
    'Data URI: <a href="data:text/html,<script>alert(1)</script>">payload</a>',
    'File URI: <a href="file:///etc/passwd">passwd</a>',
  ].join('\n');

  const safe = sanitizeScrollbackHtml(rawHtml);

  assert.match(
    safe,
    /<a href="https:\/\/github\.com\/BrianV1981\/aim-connect\/pull\/358" target="_blank" rel="noopener noreferrer">PR #358<\/a>/
  );
  assert.match(
    safe,
    /<a href="http:\/\/localhost:8000\/api\/health" target="_blank" rel="noopener noreferrer">health<\/a>/
  );
  assert.match(
    safe,
    /<a href="mailto:ops@example\.com" target="_blank" rel="noopener noreferrer">ops@example\.com<\/a>/
  );

  assert.equal(safe.includes('javascript:'), false);
  assert.equal(safe.includes('data:text/html'), false);
  assert.equal(safe.includes('file:///etc/passwd'), false);
  assert.equal(safe.includes('click-me'), true);
});
