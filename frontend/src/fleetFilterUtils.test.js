import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { filterFleetItems } from './fleetFilterUtils.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

test('filterFleetItems matches active model and model_short (#410)', () => {
  const items = [
    { session_name: 'aim-connect', vessel: 'agy', branch: 'master', model: 'Gemini Hydrogen · high', model_short: 'hydrogen-high' },
    { session_name: 'aim-auditor', vessel: 'agy', branch: 'master', model: 'Gemini Neon · xhigh', model_short: 'neon-xhigh' },
    { session_name: 'aim-ld', vessel: 'agy', branch: 'main', model: 'Claude Opus 5.5 · high', model_short: 'opus-5.5-high' },
  ];

  assert.deepEqual(
    filterFleetItems(items, { filterText: 'neon' }).map((i) => i.session_name),
    ['aim-auditor']
  );
  assert.deepEqual(
    filterFleetItems(items, { filterText: 'opus-5.5' }).map((i) => i.session_name),
    ['aim-ld']
  );
});

test('FleetSidebar, LiveTranscriptStage, and App.css render compact model badge (#410)', () => {
  const sidebarJsx = fs.readFileSync(path.join(__dirname, 'components', 'FleetSidebar.jsx'), 'utf8');
  const stageJsx = fs.readFileSync(path.join(__dirname, 'components', 'LiveTranscriptStage.jsx'), 'utf8');
  const appCss = fs.readFileSync(path.join(__dirname, 'App.css'), 'utf8');

  assert.match(sidebarJsx, /className="fleet-model-badge"/);
  assert.match(sidebarJsx, /model_short/);
  assert.match(stageJsx, /model_short/);
  assert.match(appCss, /\.fleet-model-badge\s*\{/);
});
