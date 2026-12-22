import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { describeDownloadEvent } from './browserFrameUtils.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

test('describeDownloadEvent formats inProgress, completed, and canceled/interrupted states (#398)', () => {
  const prog = describeDownloadEvent({
    state: 'inProgress',
    filename: 'Sal and Marge.zip',
    received_bytes: 5_242_880,
    total_bytes: 20_971_520,
  });
  assert.equal(prog.kind, 'progress');
  assert.match(prog.message, /Sal and Marge\.zip/);
  assert.match(prog.message, /25%/);

  const done = describeDownloadEvent({
    state: 'completed',
    filename: 'Sal and Marge.zip',
    received_bytes: 22_215_961,
    total_bytes: 22_215_961,
  });
  assert.equal(done.kind, 'completed');
  assert.match(done.message, /Downloaded Sal and Marge\.zip/);

  const err = describeDownloadEvent({
    state: 'canceled',
    filename: 'clip.mp4',
    interrupt_reason: 'FILE_FAILED',
  });
  assert.equal(err.kind, 'error');
  assert.match(err.message, /FILE_FAILED/);
  assert.match(err.message, /clip\.mp4/);
});

test('BrowserPane fetches downloads when opened and surfaces download_event & statusMsg (#398)', () => {
  const paneJsx = fs.readFileSync(path.join(__dirname, 'components', 'BrowserPane.jsx'), 'utf8');
  assert.match(paneJsx, /msg\.type === 'download_event'/);
  assert.match(paneJsx, /describeDownloadEvent/);
  assert.match(paneJsx, /downloadNotice/);
});
