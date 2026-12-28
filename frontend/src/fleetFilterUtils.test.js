import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  filterFleetItems,
  formatUnreadDocumentTitle,
} from './fleetFilterUtils.js';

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

test('formatUnreadDocumentTitle prefixes unread count and strips stale count (#411)', () => {
  assert.equal(formatUnreadDocumentTitle('AIM-CONNECT', 0), 'AIM-CONNECT');
  assert.equal(formatUnreadDocumentTitle('(2) AIM-CONNECT', 0), 'AIM-CONNECT');
  assert.equal(formatUnreadDocumentTitle('AIM-CONNECT', 3), '(3) AIM-CONNECT');
  assert.equal(formatUnreadDocumentTitle('(1) AIM-CONNECT · Home', 4), '(4) AIM-CONNECT · Home');
});

test('FleetSidebar, App, and App.css implement high-contrast NEW unread styling (#411)', () => {
  const sidebarJsx = fs.readFileSync(path.join(__dirname, 'components', 'FleetSidebar.jsx'), 'utf8');
  const appJsx = fs.readFileSync(path.join(__dirname, 'App.jsx'), 'utf8');
  const appCss = fs.readFileSync(path.join(__dirname, 'App.css'), 'utf8');

  assert.match(sidebarJsx, /isUnread \? 'is-unread' : ''/);
  assert.match(sidebarJsx, /dotStatusClass\s*=\s*isUnread[\s\S]*'unread'/);
  assert.match(sidebarJsx, /fleet-status-dot \$\{dotStatusClass\}/);
  // Right-hand cluster puts NEW pill alongside vessel badge (outside truncating name span)
  const rightClusterIdx = sidebarJsx.indexOf("gap: '4px', flexShrink: 0");
  const unreadBadgeIdx = sidebarJsx.indexOf('className="fleet-unread-badge"');
  assert.ok(rightClusterIdx !== -1 && unreadBadgeIdx > rightClusterIdx);

  assert.match(appJsx, /formatUnreadDocumentTitle/);
  const nodeDeclIdx = appJsx.indexOf('const [nodeInfo');
  const titleEffectIdx = appJsx.indexOf('[unreadSessions.length, nodeInfo]');
  assert.ok(nodeDeclIdx !== -1 && titleEffectIdx > nodeDeclIdx, 'nodeInfo must be declared before title useEffect');
  assert.match(appCss, /\.fleet-session-card\.is-unread\s*\{/);
  assert.match(appCss, /\.fleet-status-dot\.unread\s*\{/);
  assert.match(appCss, /\.fleet-unread-badge\s*\{[^}]*flex-shrink:\s*0/);
});

test('WebSocket CONNECTED status indicator stays semantic green across all themes (#415)', () => {
  const appCss = fs.readFileSync(path.join(__dirname, 'App.css'), 'utf8');
  const m = appCss.match(/\.status-indicator\.connected\s*\{([^}]+)\}/);
  assert.ok(m, 'Missing .status-indicator.connected rule');
  assert.doesNotMatch(m[1], /var\(--accent\)/, 'CONNECTED LED must not bind to --accent (orange-red on Navy theme)');
  assert.match(m[1], /#00ffa3|#10b981/i);
});
