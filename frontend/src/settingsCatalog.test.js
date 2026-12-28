import test from 'node:test';
import assert from 'node:assert/strict';

import {
  SETTINGS_NAV_SECTIONS,
  SETTINGS_SEARCH_INDEX,
  getVisibleSettingsSections,
  isWslHostEnvironment,
  searchSettingsCatalog,
} from './settingsCatalog.js';

test('settings catalog organizes sections cleanly and gates Mode B vault (#422)', () => {
  const modeA = getVisibleSettingsSections(false);
  const modeB = getVisibleSettingsSections(true);
  assert.equal(modeA.some((s) => s.id === 'integrations'), false);
  assert.equal(modeB.some((s) => s.id === 'integrations'), true);
  assert.ok(modeA.some((s) => s.id === 'general'));
  assert.ok(modeA.some((s) => s.id === 'workspace'));
  assert.ok(modeA.some((s) => s.id === 'guide'));

  const validIds = new Set(SETTINGS_NAV_SECTIONS.map((s) => s.id));
  for (const item of SETTINGS_SEARCH_INDEX) {
    assert.ok(validIds.has(item.section), `unknown section ${item.section}`);
  }
});

test('searchSettingsCatalog finds controls across categories and respects Mode B gating (#422)', () => {
  assert.deepEqual(searchSettingsCatalog(''), []);

  const dl = searchSettingsCatalog('download folder');
  assert.equal(dl[0]?.id, 'downloadFolder');
  assert.equal(dl[0]?.section, 'workspace');

  const gem = searchSettingsCatalog('gemini');
  assert.equal(gem[0]?.id, 'agentDefaults');
  assert.equal(gem[0]?.section, 'tmux');

  assert.equal(searchSettingsCatalog('cyber amethyst')[0]?.id, 'colorScheme');
  assert.equal(searchSettingsCatalog('amber')[0]?.id, 'colorScheme');

  // Integrations Vault hidden when showIntegrationsVault=false
  assert.equal(searchSettingsCatalog('gmail', { showIntegrationsVault: false }).length, 0);
  assert.equal(searchSettingsCatalog('gmail', { showIntegrationsVault: true })[0]?.section, 'integrations');
});

test('isWslHostEnvironment hides WSL cards on pure Linux hosts (#422)', () => {
  assert.equal(isWslHostEnvironment({ is_wsl: false }), false);
  assert.equal(isWslHostEnvironment({ is_wsl: true }), true);
  assert.equal(isWslHostEnvironment({ platform: 'linux' }), false);
  assert.equal(isWslHostEnvironment(null), true);
});
