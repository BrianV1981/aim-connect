import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  COLOR_THEMES,
  THEME_META_COLORS,
  VALID_UI_THEMES,
  normalizeUiTheme,
  resolveXtermPalette,
} from './themeCatalog.js';

const SRC_DIR = path.dirname(fileURLToPath(import.meta.url));

test('themeCatalog exposes all 6 Emerald Matrix themes including cyber and amber (#426)', () => {
  assert.deepEqual(VALID_UI_THEMES, ['emerald', 'oled', 'light', 'navy', 'cyber', 'amber']);
  assert.equal(COLOR_THEMES.length, 6);
  for (const theme of COLOR_THEMES) {
    assert.ok(theme.name && theme.tagline && theme.bg && theme.accent && theme.secondary);
    assert.equal(THEME_META_COLORS[theme.id], theme.metaColor);
  }
});

test('normalizeUiTheme accepts cyber and amber and falls back cleanly to emerald (#426)', () => {
  assert.equal(normalizeUiTheme('cyber'), 'cyber');
  assert.equal(normalizeUiTheme('AMBER'), 'amber');
  assert.equal(normalizeUiTheme('navy'), 'navy');
  assert.equal(normalizeUiTheme('unknown-theme'), 'emerald');
  assert.equal(normalizeUiTheme(null), 'emerald');
});

test('resolveXtermPalette maps cyber and amber UI themes while preserving explicit terminal overrides (#426)', () => {
  assert.deepEqual(resolveXtermPalette('cyber', 'auto'), {
    background: '#07050f',
    foreground: '#f5f3ff',
    cursor: '#a855f7',
  });
  assert.deepEqual(resolveXtermPalette('amber', 'auto'), {
    background: '#090704',
    foreground: '#fef3c7',
    cursor: '#f59e0b',
  });
  assert.deepEqual(resolveXtermPalette('cyber', 'hacker'), {
    background: '#000000',
    foreground: '#22c55e',
    cursor: '#00ffa3',
  });
});

test('App.css defines CSS variable blocks for every theme and upgraded swatch chip styles (#426)', () => {
  const css = fs.readFileSync(path.join(SRC_DIR, 'App.css'), 'utf-8');
  for (const id of VALID_UI_THEMES) {
    assert.ok(css.includes(`[data-theme="${id}"]`), `App.css missing [data-theme="${id}"]`);
  }
  assert.ok(css.includes('.theme-swatch-chip'));
  assert.ok(css.includes('.theme-swatch-dot'));
  assert.ok(css.includes('.theme-card-active-tag'));
});

test('SettingsModal, CommandPalette, and App wire COLOR_THEMES cleanly (#426)', () => {
  const settingsSrc = fs.readFileSync(path.join(SRC_DIR, 'components', 'SettingsModal.jsx'), 'utf-8');
  const paletteSrc = fs.readFileSync(path.join(SRC_DIR, 'components', 'CommandPalette.jsx'), 'utf-8');
  const appSrc = fs.readFileSync(path.join(SRC_DIR, 'App.jsx'), 'utf-8');

  assert.ok(settingsSrc.includes('COLOR_THEMES'));
  assert.ok(settingsSrc.includes('theme-swatch-chip'));
  assert.ok(settingsSrc.includes('theme-card-active-tag'));
  assert.ok(paletteSrc.includes('COLOR_THEMES'));
  assert.ok(appSrc.includes('normalizeUiTheme'));
  assert.ok(appSrc.includes('THEME_META_COLORS'));
});
