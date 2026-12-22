import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { describeDownloadEvent, resolveDownloadDirPresets } from './browserFrameUtils.js';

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

test('resolveDownloadDirPresets builds root and default folder presets (#399)', () => {
  const presets = resolveDownloadDirPresets({
    home_downloads_dir: '/home/user/Downloads',
    default_download_dir: '/home/user/Downloads/aim-browser',
  });
  assert.equal(presets.length, 2);
  assert.equal(presets[0].path, '/home/user/Downloads');
  assert.equal(presets[1].path, '/home/user/Downloads/aim-browser');
});

test('BrowserPane wires Download Folder settings modal and chrome://settings shortcut (#399)', () => {
  const paneJsx = fs.readFileSync(path.join(__dirname, 'components', 'BrowserPane.jsx'), 'utf8');
  assert.match(paneJsx, /\/api\/browser\/settings/);
  assert.match(paneJsx, /showDownloadSettingsModal/);
  assert.match(paneJsx, /chrome:\/\/settings/);
});
