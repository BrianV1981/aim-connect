import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { filterProjectRepos, resolveRepoLaunchAction } from './tmuxWorkspaceUtils.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

test('Home Quick Launch + NEW SESSION button calls defined openRepoLauncher instead of openSpawnModal (#390)', () => {
  const appSource = fs.readFileSync(path.join(__dirname, 'App.jsx'), 'utf8');
  assert.equal(appSource.includes('openSpawnModal'), false);
  assert.match(appSource, /const openRepoLauncher = \(\) => \{\s*setSpawnModalTab\('repo'\);\s*setIsSpawnModalOpen\(true\);/s);
  assert.match(appSource, /onClick=\{openRepoLauncher\}[\s\S]{0,160}\+ NEW SESSION/);
});

test('resolveRepoLaunchAction spawns canonical session when only utility aliases share cwd (#388)', () => {
  const offlineWithAlias = {
    name: 'baseball-mmo',
    session_name: 'baseball-mmo',
    path: '/tmp/baseball-mmo',
    active: false,
    aliases: ['baseball-phase0-dev'],
  };
  assert.deepEqual(resolveRepoLaunchAction(offlineWithAlias), {
    action: 'spawn',
    sessionName: 'baseball-mmo',
    cwd: '/tmp/baseball-mmo',
  });

  const activeCanonical = {
    name: 'baseball-mmo',
    session_name: 'baseball-mmo',
    path: '/tmp/baseball-mmo',
    active: true,
    aliases: ['baseball-phase0-dev'],
  };
  assert.deepEqual(resolveRepoLaunchAction(activeCanonical), {
    action: 'attach',
    sessionName: 'baseball-mmo',
  });

  const fallbackSanitize = {
    name: 'my.repo:v2',
    path: '/tmp/my.repo',
    active: false,
  };
  assert.deepEqual(resolveRepoLaunchAction(fallbackSanitize), {
    action: 'spawn',
    sessionName: 'my-repo-v2',
    cwd: '/tmp/my.repo',
  });

  assert.deepEqual(
    filterProjectRepos([offlineWithAlias], 'baseball-phase0-dev').map((r) => r.name),
    ['baseball-mmo']
  );

  const modalSource = fs.readFileSync(path.join(__dirname, 'components', 'SpawnSessionModal.jsx'), 'utf8');
  assert.match(modalSource, /resolveRepoLaunchAction/);
  assert.match(modalSource, /repo\.aliases/);
});

