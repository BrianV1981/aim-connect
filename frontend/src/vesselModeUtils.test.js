import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import { formatBrainChipLabel } from './docsReaderHistory.js';
import { deriveFleetTaskChip } from './fleetFilterUtils.js';
import { createDemoState, handleDemoApiRequest } from './demo/mockBackend.js';
import {
  canManageAutoMemoryMode,
  describeAutoMemoryMenuAction,
  formatVesselMeterHeader,
  isJoshuaVesselItem,
  resolveRepoLaunchAgent,
  resolveVesselTelemetry,
} from './vesselModeUtils.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

test('isJoshuaVesselItem & resolveVesselTelemetry extract GEN #N and 300k/500k thresholds (#440)', () => {
  const joshuaItem = { session_name: 'aim-connect', os_mode: 'joshua', vessel: 'agy' };
  assert.equal(isJoshuaVesselItem(joshuaItem), false);

  const vesselItem = {
    session_name: 'concierge-seat',
    vessel: 'opencode',
    os_mode: 'joshua-vessel',
    controlled_memory: true,
    vessel_meta: {
      vessel_name: 'Concierge Seat',
      template: 'concierge',
      context_window: 1_000_000,
      warn_tokens: 300_000,
      cliff_tokens: 500_000,
      gen_number: 4,
      handoff_armed: false,
      wiki_page_count: 11,
      two_tier_autonomy: true,
    },
  };
  assert.equal(isJoshuaVesselItem(vesselItem), true);

  const info = resolveVesselTelemetry(vesselItem);
  assert.equal(info.template, 'concierge');
  assert.equal(info.templateLabel, 'CONCIERGE');
  assert.equal(info.genNumber, 4);
  assert.equal(info.warnPct, 30);
  assert.equal(info.cliffPct, 50);
  assert.equal(info.wikiPageCount, 11);
  assert.equal(info.defaultHarness, 'opencode');
  assert.equal(info.defaultProvider, 'deepseek');

  assert.equal(formatVesselMeterHeader(vesselItem, 'normal'), 'GEN #4 · AUTO-MEM');
  assert.equal(formatVesselMeterHeader(vesselItem, 'warning'), 'GEN #4 · RELAY ARMED');
  assert.equal(formatVesselMeterHeader(vesselItem, 'critical'), 'GEN #4 · 500K ROLLOVER');
});

test('deriveFleetTaskChip replaces manual 30% LIMIT / HANDOFF NOW nags with GEN #N auto-relay chips on Vessel seats (#440)', () => {
  const vesselItem = {
    session_name: 'concierge-seat',
    vessel: 'opencode',
    status: 'IDLE',
    os_mode: 'joshua-vessel',
    vessel_meta: { gen_number: 3, warn_tokens: 300_000, cliff_tokens: 500_000 },
  };
  assert.deepEqual(
    deriveFleetTaskChip(vesselItem, false, 'normal', false, 0).label,
    'GEN #3 · AUTO-MEM'
  );
  assert.deepEqual(
    deriveFleetTaskChip(vesselItem, false, 'warning', false, 0).label,
    'GEN #3 · ARMED'
  );
  assert.deepEqual(
    deriveFleetTaskChip(vesselItem, false, 'critical', true, 0).label,
    'AUTO-ROLLOVER'
  );

  // Full developer aim-joshua session still gets 30% LIMIT / HANDOFF NOW unchanged
  const devItem = { session_name: 'aim-connect', vessel: 'opencode', status: 'IDLE', os_mode: 'joshua' };
  assert.equal(deriveFleetTaskChip(devItem, false, 'critical', false, 0).label, '30% LIMIT');
  assert.equal(deriveFleetTaskChip(devItem, false, 'critical', true, 0).label, 'HANDOFF NOW');
});

test('resolveRepoLaunchAgent defaults aim-joshua-vessel launches to opencode instead of OAuth agy (#440)', () => {
  const vesselRepo = { name: 'concierge-seat', os_mode: 'joshua-vessel', default_harness: 'opencode' };
  const devRepo = { name: 'aim-connect', os_mode: 'joshua', default_harness: '' };

  assert.equal(resolveRepoLaunchAgent(vesselRepo, 'agy'), 'opencode');
  assert.equal(resolveRepoLaunchAgent(vesselRepo, 'claude'), 'claude');
  assert.equal(resolveRepoLaunchAgent(vesselRepo, 'opencode'), 'opencode');
  assert.equal(resolveRepoLaunchAgent(devRepo, 'agy'), 'agy');
});

test('formatBrainChipLabel formats VESSEL.md and profile.md chips cleanly (#440)', () => {
  assert.equal(formatBrainChipLabel('VESSEL.md'), 'VESSEL');
  assert.equal(formatBrainChipLabel('profile.md'), 'PROFILE');
  assert.equal(formatBrainChipLabel('HANDOFF.md'), 'HANDOFF');
});

test('UI components & mockBackend wire joshua-vessel GEN #N footer and suppress manual /wiki & /handoff (#440)', async () => {
  const sidebarSrc = fs.readFileSync(path.join(__dirname, 'components', 'FleetSidebar.jsx'), 'utf8');
  assert.match(sidebarSrc, /vessel-telemetry-footer/);
  assert.match(sidebarSrc, /GEN #\{vesselInfo\.genNumber\}/);
  assert.match(sidebarSrc, /!isRawTmux && !isVesselSeat/);

  const paletteSrc = fs.readFileSync(path.join(__dirname, 'components', 'CommandPalette.jsx'), 'utf8');
  assert.match(paletteSrc, /vessel:card/);
  assert.match(paletteSrc, /vessel:profile/);

  const kbSrc = fs.readFileSync(path.join(__dirname, 'Keyboard.jsx'), 'utf8');
  assert.match(kbSrc, /hideHandoffKey/);

  const state = createDemoState();
  const sessRes = await handleDemoApiRequest(state, '/api/sessions', 'GET');
  const vesselNode = sessRes.body.fleet.find((f) => f.os_mode === 'joshua-vessel');
  assert.ok(vesselNode, 'mockBackend should expose an os_mode=joshua-vessel showcase session');
  assert.equal(vesselNode.vessel, 'opencode');
  assert.equal(vesselNode.vessel_meta.gen_number, 3);

  const ctxRes = await handleDemoApiRequest(
    state,
    `/api/workspace/context?session=${encodeURIComponent(vesselNode.session_name)}`,
    'GET'
  );
  assert.equal(ctxRes.body.os_mode, 'joshua-vessel');
  assert.deepEqual(
    ctxRes.body.brain_files.map((b) => b.label),
    ['VESSEL.md', 'profile.md', 'README.md']
  );
});

test('describeAutoMemoryMenuAction & mockBackend /api/sessions/{name}/mode wire 3-dot Auto Memory Mode toggle (#441)', async () => {
  const plainShell = { session_name: 'scratch', vessel: 'shell', os_mode: 'standard', is_joshua_enabled: false };
  assert.equal(canManageAutoMemoryMode(plainShell), false);
  assert.equal(describeAutoMemoryMenuAction(plainShell).visible, false);

  const sysWorkspace = { session_name: 'aim-connect-workspace', vessel: 'service', is_joshua_enabled: true };
  assert.equal(canManageAutoMemoryMode(sysWorkspace), false);

  const kernelRepo = {
    session_name: 'aim-joshua',
    vessel: 'grok',
    os_mode: 'joshua',
    is_joshua_enabled: true,
    is_upstream_kernel: true,
  };
  const kernelMenu = describeAutoMemoryMenuAction(kernelRepo);
  assert.equal(kernelMenu.visible, true);
  assert.equal(kernelMenu.disabled, true);
  assert.equal(kernelMenu.badge, 'KERNEL');

  const devRepo = { session_name: 'aim-connect', vessel: 'agy', os_mode: 'joshua', is_joshua_enabled: true };
  const devMenu = describeAutoMemoryMenuAction(devRepo);
  assert.equal(devMenu.visible, true);
  assert.equal(devMenu.disabled, false);
  assert.equal(devMenu.isOn, false);
  assert.equal(devMenu.badge, 'OFF');
  assert.equal(devMenu.nextTarget, 'auto');

  const vesselRepo = {
    session_name: 'concierge-seat',
    vessel: 'opencode',
    os_mode: 'joshua-vessel',
    controlled_memory: true,
    is_joshua_enabled: true,
  };
  const vesselMenu = describeAutoMemoryMenuAction(vesselRepo);
  assert.equal(vesselMenu.visible, true);
  assert.equal(vesselMenu.isOn, true);
  assert.equal(vesselMenu.badge, 'ON');
  assert.equal(vesselMenu.nextTarget, 'developer');

  const state = createDemoState();
  // Upstream kernel refused with 409
  const kernelToggle = await handleDemoApiRequest(state, '/api/sessions/aim-joshua/mode', 'POST', {
    target: 'toggle',
  });
  assert.equal(kernelToggle.status, 409);

  // Regular JOSHUA repo toggles developer -> vessel -> developer cleanly
  const onRes = await handleDemoApiRequest(state, '/api/sessions/aim-connect/mode', 'POST', {
    target: 'auto',
    template: 'personal',
  });
  assert.equal(onRes.status, 200);
  assert.equal(onRes.body.auto_memory, true);
  assert.equal(onRes.body.os_mode, 'joshua-vessel');

  const offRes = await handleDemoApiRequest(state, '/api/sessions/aim-connect/mode', 'POST', {
    target: 'developer',
  });
  assert.equal(offRes.status, 200);
  assert.equal(offRes.body.auto_memory, false);
  assert.equal(offRes.body.os_mode, 'joshua');
});
