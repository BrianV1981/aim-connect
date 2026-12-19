import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

test('Home Quick Launch + NEW SESSION button calls defined openRepoLauncher instead of openSpawnModal (#390)', () => {
  const appSource = fs.readFileSync(path.join(__dirname, 'App.jsx'), 'utf8');
  assert.equal(appSource.includes('openSpawnModal'), false);
  assert.match(appSource, /const openRepoLauncher = \(\) => \{\s*setSpawnModalTab\('repo'\);\s*setIsSpawnModalOpen\(true\);/s);
  assert.match(appSource, /onClick=\{openRepoLauncher\}[\s\S]{0,160}\+ NEW SESSION/);
});
