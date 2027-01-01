import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  buildEditorContextMenuSections,
  formatCursorStatus,
  getEditorSelectionSnapshot,
  resolveModeSwitchPlan,
  shouldConfirmCloseDirtyTab,
} from './fileEditorMenuUtils.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

test('buildEditorContextMenuSections builds VS Code-style grouped actions for Monaco, Preview, and Select modes (#435)', () => {
  const monacoSections = buildEditorContextMenuSections({
    surface: 'monaco',
    hasSelection: true,
    canEdit: true,
    canSave: true,
    canAttachToChat: true,
    isDirty: true,
  });
  const ids = monacoSections.flat().map((i) => i.id);
  for (const expected of [
    'cut',
    'copy',
    'paste',
    'selectAll',
    'attachFile',
    'copyWithPath',
    'find',
    'replace',
    'changeAll',
    'gotoLine',
    'format',
    'undo',
    'redo',
    'save',
    'revealExplorer',
    'copyPath',
    'commandPalette',
  ]) {
    assert.ok(ids.includes(expected), `Missing Monaco context menu action: ${expected}`);
  }
  const saveItem = monacoSections.flat().find((i) => i.id === 'save');
  assert.equal(saveItem.label, 'Save ●');
  assert.equal(saveItem.shortcut, 'Ctrl+S');

  const selectSections = buildEditorContextMenuSections({
    surface: 'select',
    hasSelection: true,
    canEdit: false,
    canSave: false,
    canAttachToChat: true,
  });
  const selectIds = selectSections.flat().map((i) => i.id);
  assert.ok(selectIds.includes('exitSelectMode'));
  assert.ok(selectIds.includes('copy'));
  assert.ok(!selectIds.includes('cut'));
});

test('getEditorSelectionSnapshot and formatCursorStatus track live Monaco selection (#435)', () => {
  const fakeEditor = {
    getPosition: () => ({ lineNumber: 12, column: 7 }),
    getSelection: () => ({ isEmpty: () => false }),
    getModel: () => ({ getValueInRange: () => 'line one\nline two' }),
  };
  const snap = getEditorSelectionSnapshot(fakeEditor);
  assert.equal(snap.hasSelection, true);
  assert.equal(snap.charCount, 17);
  assert.equal(snap.lineCount, 2);
  assert.equal(formatCursorStatus(snap), 'Ln 12, Col 7 (2 lines, 17 selected)');

  assert.equal(formatCursorStatus({ line: 3, col: 1, charCount: 0, lineCount: 0 }), 'Ln 3, Col 1');
});

test('resolveModeSwitchPlan always exits Select Text mode when switching to Preview/Code/Diff (#435)', () => {
  assert.deepEqual(resolveModeSwitchPlan({ targetMode: 'preview', isSelectMode: true }), {
    exitSelectMode: true,
    nextMdViewMode: 'preview',
    openDiff: false,
  });
  assert.deepEqual(resolveModeSwitchPlan({ targetMode: 'code', isSelectMode: true }), {
    exitSelectMode: true,
    nextMdViewMode: 'code',
    openDiff: false,
  });
  assert.deepEqual(resolveModeSwitchPlan({ targetMode: 'diff', isSelectMode: true }), {
    exitSelectMode: true,
    nextMdViewMode: 'code',
    openDiff: true,
  });
});

test('shouldConfirmCloseDirtyTab only guards dirty file tabs (#435)', () => {
  assert.equal(shouldConfirmCloseDirtyTab({ type: 'file', content: 'a', savedContent: 'b' }), true);
  assert.equal(shouldConfirmCloseDirtyTab({ type: 'file', content: 'a', savedContent: 'a' }), false);
  assert.equal(shouldConfirmCloseDirtyTab({ type: 'image' }), false);
});

test('FileExplorer and App.css wire VS Code editor context menu, Select Mode exit banner, More popover, and status bar (#435)', () => {
  const explorerJsx = fs.readFileSync(path.join(__dirname, 'components', 'FileExplorer.jsx'), 'utf8');
  const appCss = fs.readFileSync(path.join(__dirname, 'App.css'), 'utf8');

  assert.match(explorerJsx, /files-editor-context-menu/);
  assert.match(explorerJsx, /files-select-mode-banner/);
  assert.match(explorerJsx, /Return to Editor/);
  assert.match(explorerJsx, /files-mode-segment/);
  assert.match(explorerJsx, /files-more-menu/);
  assert.match(explorerJsx, /files-status-bar/);
  assert.match(explorerJsx, /shouldConfirmCloseDirtyTab/);
  assert.match(appCss, /\.files-status-bar/);
  assert.match(appCss, /\.files-select-mode-banner/);
  assert.match(appCss, /\.editor-ctx-menu/);

  const actionRowIdx = explorerJsx.indexOf('files-top-action-row');
  const actionLeftIdx = explorerJsx.indexOf('files-top-action-left');
  const actionRightIdx = explorerJsx.indexOf('files-top-action-right');
  const copyAllIdx = explorerJsx.indexOf('onClick={copyActiveTabContent}');
  assert.ok(
    actionRowIdx !== -1 &&
      actionLeftIdx > actionRowIdx &&
      copyAllIdx > actionLeftIdx &&
      copyAllIdx < actionRightIdx,
    'COPY ALL button must sit on the left side of .files-top-action-row (same row as FULL VIEW / menu / close) (#437)'
  );
  assert.match(appCss, /\.files-top-action-row\s*\{[^}]*justify-content:\s*space-between/);
});
