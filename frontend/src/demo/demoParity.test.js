// Automated Interactive Demo Parity & Audit Gate (#427)
// Runs on every `npm test` and CI push/PR so new frontend endpoints, assets,
// WebSocket contracts, or showcase surfaces can never silently drift from `mockBackend.js`.

import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  createDemoState,
  createDemoWebSocketClass,
  handleDemoApiRequest,
} from './mockBackend.js';
import { USER_GUIDE_SECTIONS, resolveGuideAssetUrl } from '../userGuideData.js';
import { VALID_UI_THEMES } from '../themeCatalog.js';

const DEMO_DIR = path.dirname(fileURLToPath(import.meta.url));
const SRC_DIR = path.resolve(DEMO_DIR, '..');
const PUBLIC_DIR = path.resolve(SRC_DIR, '..', 'public');
const MOCK_SRC = fs.readFileSync(path.join(DEMO_DIR, 'mockBackend.js'), 'utf8');

// Explicitly documented endpoints that cannot run in a zero-backend static browser preview.
// Any new UI `/api/...` route MUST either be implemented in `mockBackend.js` or justified here.
const DEMO_EXEMPT_ENDPOINTS = new Map([
  ['/api/integrations/{param}', 'Mode B hosted outbound email vault (hidden in Mode A showcase)'],
  ['/api/webauthn/authenticate', 'Hardware passkey assertion ceremony requires server challenge'],
  ['/api/webauthn/authenticate/options', 'Hardware passkey assertion options require server challenge'],
  ['/api/webauthn/authenticate/verify', 'Hardware passkey assertion verification requires server RP'],
  ['/api/webauthn/register/options', 'Hardware passkey registration requires server challenge'],
  ['/api/webauthn/register/verify', 'Hardware passkey registration requires server RP'],
]);

function walkSourceFiles(dir, out = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (entry.name === 'demo' || entry.name === 'node_modules') continue;
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      walkSourceFiles(full, out);
    } else if (/\.(js|jsx)$/.test(entry.name) && !entry.name.endsWith('.test.js')) {
      out.push(full);
    }
  }
  return out;
}

function extractFrontendApiRoutes() {
  const routes = new Map();
  for (const fpath of walkSourceFiles(SRC_DIR)) {
    const txt = fs.readFileSync(fpath, 'utf8');
    const rel = path.relative(SRC_DIR, fpath);
    const re = /['"`](\/api\/[a-zA-Z0-9_/${}.()-]+)/g;
    let m;
    while ((m = re.exec(txt)) !== null) {
      let ep = m[1].split('?')[0];
      ep = ep.replace(/\$\{[^}]+\}/g, '{param}');
      // Normalize trailing unclosed template fragments like `${encodeURIComponent`
      ep = ep.replace(/\$\{.*$/, '{param}');
      if (ep === '/api/' || ep === '/api') continue;
      if (!routes.has(ep)) routes.set(ep, new Set());
      routes.get(ep).add(rel);
    }
  }
  return routes;
}

function isRouteHandledInMock(ep) {
  if (MOCK_SRC.includes(`'${ep}'`) || MOCK_SRC.includes(`"${ep}"`)) {
    return true;
  }
  // Parameterized routes: check prefix + optional suffix (e.g., `/api/sessions/{param}/interrupt`)
  const parts = ep.split('{param}');
  const prefix = parts[0];
  const suffix = parts[1] || '';
  if (prefix && MOCK_SRC.includes(prefix)) {
    if (!suffix) return true;
    if (MOCK_SRC.includes(suffix)) return true;
  }
  return false;
}

test('DEMO PARITY GATE: every frontend /api/* call is handled in mockBackend.js or explicitly exempted (#427)', () => {
  const routes = extractFrontendApiRoutes();
  assert.ok(routes.size >= 40, `Expected >=40 frontend API routes, found ${routes.size}`);

  const unmocked = [];
  for (const [ep, files] of routes.entries()) {
    if (DEMO_EXEMPT_ENDPOINTS.has(ep)) continue;
    if (!isRouteHandledInMock(ep)) {
      unmocked.push(`${ep} (${[...files].sort().join(', ')})`);
    }
  }

  assert.deepEqual(
    unmocked,
    [],
    `Unmocked frontend API routes missing from mockBackend.js (implement handler or justify in DEMO_EXEMPT_ENDPOINTS):\n  - ${unmocked.join('\n  - ')}`
  );
});

test('DEMO PARITY GATE: DemoWebSocket implements EventTarget addEventListener/removeEventListener for E2EESocketWrapper (#427)', async () => {
  const state = createDemoState();
  const DemoWS = createDemoWebSocketClass(state);
  const ws = new DemoWS('wss://demo.example.com/ws');

  assert.equal(typeof ws.addEventListener, 'function');
  assert.equal(typeof ws.removeEventListener, 'function');

  const events = [];
  const onMsg = (ev) => events.push(ev.data);
  ws.addEventListener('message', onMsg);

  await new Promise((resolve) => {
    ws.addEventListener('open', () => resolve());
  });
  assert.equal(ws.readyState, DemoWS.OPEN);

  ws.send(JSON.stringify({ type: 'ping', ts: 12345 }));
  assert.ok(events.some((raw) => typeof raw === 'string' && raw.includes('"pong"')));

  ws.removeEventListener('message', onMsg);
  const countBefore = events.length;
  ws.send(JSON.stringify({ type: 'ping', ts: 67890 }));
  assert.equal(events.length, countBefore, 'removeEventListener must unsubscribe listener');

  let closedCode = null;
  ws.addEventListener('close', (ev) => {
    closedCode = ev.code;
  });
  ws.close();
  assert.equal(closedCode, 1000);
});

test('DEMO PARITY GATE: User Guide screenshots use BASE_URL-safe relative paths and exist in frontend/public/guide (#427)', () => {
  const shots = USER_GUIDE_SECTIONS.map((s) => s.screenshot?.src).filter(Boolean);
  assert.ok(shots.length >= 8, `Expected >=8 User Guide screenshots, found ${shots.length}`);

  for (const src of shots) {
    assert.ok(!src.startsWith('/'), `Guide screenshot must not be root-absolute (breaks GitHub Pages subpath): ${src}`);
    const absPath = path.join(PUBLIC_DIR, src);
    assert.ok(fs.existsSync(absPath), `Missing public guide asset: ${absPath}`);
    assert.equal(resolveGuideAssetUrl(src, '/'), `/${src}`);
    assert.equal(resolveGuideAssetUrl(src, './'), `./${src}`);
    assert.equal(resolveGuideAssetUrl(src, '/aim-connect/'), `/aim-connect/${src}`);
  }
});

test('DEMO PARITY GATE: showcase fixtures & interactive endpoints stay current through #426 (#427)', async () => {
  const state = createDemoState();

  // #426: all 6 color themes present
  assert.equal(VALID_UI_THEMES.length, 6);

  // #410 model/effort badge, #393 background_tasks, #308 gate_info
  const sessionsRes = await handleDemoApiRequest(state, '/api/sessions', 'GET');
  assert.equal(sessionsRes.status, 200);
  const fleet = sessionsRes.body.fleet || [];
  assert.ok(fleet.some((n) => n.model_label && n.effort_label), 'Demo fleet must include #410 model/effort badge fixture');
  assert.ok(fleet.some((n) => Array.isArray(n.background_tasks) && n.background_tasks.length > 0), 'Demo fleet must include #393 background_tasks fixture');
  assert.ok(fleet.some((n) => n.gate_info), 'Demo fleet must include Prompt Cards gate fixture');

  // #394 chronological multi-reply segments
  const turnsRes = await handleDemoApiRequest(state, '/api/sessions/aim-connect/live-turns', 'GET');
  assert.ok(
    (turnsRes.body.turns || []).some((t) => Array.isArray(t.segments) && t.segments.length >= 2),
    'Demo live-turns must include #394 multi-reply segments fixture'
  );

  // #400 interrupt endpoint
  const intRes = await handleDemoApiRequest(state, '/api/sessions/aim-auditor/interrupt', 'POST');
  assert.equal(intRes.status, 200);
  assert.equal(intRes.body.interrupted, true);

  // #405 & #417 FileExplorer path field, raw PNG fixture, image markup save, rename & duplicate
  const filesRes = await handleDemoApiRequest(state, '/api/files?path=%2Fworkspace%2Faim-connect', 'GET');
  assert.equal(filesRes.body.path, '/workspace/aim-connect');
  assert.ok(filesRes.body.items.some((i) => i.name === 'preview-card.png'));

  const rawImg = await handleDemoApiRequest(state, '/api/file/raw?path=%2Fworkspace%2Faim-connect%2Fpreview-card.png', 'GET');
  assert.equal(rawImg.status, 200);
  assert.ok(rawImg.rawDataUrl?.startsWith('data:image/png;base64,'));

  const saveImg = await handleDemoApiRequest(state, '/api/file/image/save', 'POST', {
    path: '/workspace/aim-connect/preview-card.png',
    save_as_copy: true,
    data_url: rawImg.rawDataUrl,
  });
  assert.equal(saveImg.status, 200);
  assert.equal(saveImg.body.path, '/workspace/aim-connect/preview-card-markup.png');

  // #423-#424 Co-Pilot pre-pinned/muted tabs & duplicate tab endpoint
  assert.ok(state.browser.tabs.some((t) => t.pinned), 'Demo Co-Pilot must showcase a pinned tab');
  assert.ok(state.browser.tabs.some((t) => t.muted), 'Demo Co-Pilot must showcase a muted tab');
  const dupRes = await handleDemoApiRequest(state, '/api/browser/tabs/tab-connect/duplicate', 'POST');
  assert.equal(dupRes.status, 200);
  assert.ok(dupRes.body.tab?.id);
});
