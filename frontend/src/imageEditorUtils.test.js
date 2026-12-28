import test from 'node:test';
import assert from 'node:assert/strict';

import {
  DEFAULT_HIGHLIGHTER_COLOR,
  DEFAULT_PEN_COLOR,
  HIGHLIGHTER_ALPHA,
  HIGHLIGHTER_COLORS,
  HIGHLIGHTER_DRAW_STYLES,
  PEN_COLORS,
  PEN_DRAW_STYLES,
  computePreviewStrokeWidth,
  computeStrokeWidth,
  createEditorHistory,
  findHitStrokeIndex,
  pointToSegmentDistance,
  pushEditorHistory,
  redoEditorHistory,
  renderImageStroke,
  resolveCanvasExportFormat,
  undoEditorHistory,
} from './imageEditorUtils.js';

test('palettes and draw styles match Windows Photos basic markup options (#417)', () => {
  assert.equal(PEN_COLORS.length, 30);
  assert.ok(PEN_COLORS.some((c) => c.hex === DEFAULT_PEN_COLOR));
  assert.equal(HIGHLIGHTER_COLORS.length, 6);
  assert.ok(HIGHLIGHTER_COLORS.some((c) => c.hex === DEFAULT_HIGHLIGHTER_COLOR));

  assert.deepEqual(
    PEN_DRAW_STYLES.map((s) => s.id),
    ['freehand', 'freehand-arrow', 'freehand-double-arrow', 'line', 'arrow', 'double-arrow']
  );
  assert.deepEqual(
    HIGHLIGHTER_DRAW_STYLES.map((s) => s.id),
    ['freehand', 'line']
  );
});

test('undo/redo history tracks strokes and erase-all cleanly (#417)', () => {
  let h = createEditorHistory();
  assert.equal(h.present.length, 0);

  const s1 = { id: '1', tool: 'pen', drawStyle: 'freehand', color: '#E81123', size: 24, points: [{ x: 10, y: 10 }, { x: 50, y: 50 }] };
  const s2 = { id: '2', tool: 'highlighter', drawStyle: 'line', color: '#FFF100', size: 32, points: [{ x: 20, y: 20 }, { x: 90, y: 20 }] };

  h = pushEditorHistory(h, [s1]);
  h = pushEditorHistory(h, [s1, s2]);
  assert.equal(h.present.length, 2);
  assert.equal(h.past.length, 2);

  // Erase all annotations is undoable
  h = pushEditorHistory(h, []);
  assert.equal(h.present.length, 0);

  h = undoEditorHistory(h);
  assert.equal(h.present.length, 2);

  h = undoEditorHistory(h);
  assert.equal(h.present.length, 1);
  assert.equal(h.future.length, 2);

  h = redoEditorHistory(h);
  assert.equal(h.present.length, 2);

  // New push clears future
  h = pushEditorHistory(h, [s1]);
  assert.equal(h.future.length, 0);
});

test('resolveCanvasExportFormat maps raster extensions and protects vector overwrite (#417)', () => {
  assert.deepEqual(resolveCanvasExportFormat('/tmp/photo.JPG'), {
    mimeType: 'image/jpeg',
    quality: 0.92,
    ext: '.jpg',
    canOverwrite: true,
    formatLabel: 'JPG',
  });
  assert.deepEqual(resolveCanvasExportFormat('/tmp/shot.png'), {
    mimeType: 'image/png',
    quality: undefined,
    ext: '.png',
    canOverwrite: true,
    formatLabel: 'PNG',
  });
  assert.deepEqual(resolveCanvasExportFormat('/tmp/banner.webp'), {
    mimeType: 'image/webp',
    quality: 0.92,
    ext: '.webp',
    canOverwrite: true,
    formatLabel: 'WEBP',
  });
  assert.equal(resolveCanvasExportFormat('/tmp/logo.svg').canOverwrite, false);
  assert.equal(resolveCanvasExportFormat('/tmp/logo.svg').mimeType, 'image/png');
});

test('stroke hit-testing identifies top-most intersecting stroke for eraser (#417)', () => {
  assert.equal(pointToSegmentDistance(50, 15, 0, 10, 100, 10), 5);
  const strokes = [
    { id: 'bottom', tool: 'pen', drawStyle: 'line', color: '#E81123', size: 20, points: [{ x: 0, y: 100 }, { x: 200, y: 100 }] },
    { id: 'top', tool: 'highlighter', drawStyle: 'freehand', color: '#FFF100', size: 30, points: [{ x: 100, y: 0 }, { x: 100, y: 200 }] },
  ];
  // Intersection favors top-most stroke (index 1)
  assert.equal(findHitStrokeIndex(strokes, { x: 100, y: 100 }, 800, 600), 1);
  // Point along bottom stroke away from top hits index 0
  assert.equal(findHitStrokeIndex(strokes, { x: 25, y: 102 }, 800, 600), 0);
  // Point far away returns -1
  assert.equal(findHitStrokeIndex(strokes, { x: 500, y: 500 }, 800, 600), -1);
});

test('renderImageStroke draws straight, freehand, arrows, and translucent highlighter (#417)', () => {
  const makeMockCtx = () => {
    const ops = [];
    return {
      ops,
      globalAlpha: 1,
      strokeStyle: '',
      fillStyle: '',
      lineWidth: 1,
      lineCap: '',
      lineJoin: '',
      save() { ops.push('save'); },
      restore() { ops.push('restore'); },
      beginPath() { ops.push('beginPath'); },
      moveTo(x, y) { ops.push(['moveTo', Math.round(x), Math.round(y)]); },
      lineTo(x, y) { ops.push(['lineTo', Math.round(x), Math.round(y)]); },
      quadraticCurveTo(cx, cy, x, y) { ops.push(['quad', Math.round(cx), Math.round(cy), Math.round(x), Math.round(y)]); },
      arc(x, y, r) { ops.push(['arc', Math.round(x), Math.round(y), Math.round(r)]); },
      stroke() { ops.push(['stroke', this.globalAlpha]); },
      fill() { ops.push('fill'); },
    };
  };

  // Straight double-arrow emits shaft + 2 arrowheads = 3 strokes
  const ctx1 = makeMockCtx();
  renderImageStroke(
    ctx1,
    { tool: 'pen', drawStyle: 'double-arrow', color: '#E81123', size: 24, points: [{ x: 10, y: 10 }, { x: 200, y: 10 }] },
    1000,
    800
  );
  assert.equal(ctx1.ops.filter((o) => Array.isArray(o) && o[0] === 'stroke').length, 3);

  // Freehand double-arrow emits curve + 2 arrowheads = 3 strokes
  const ctx2 = makeMockCtx();
  renderImageStroke(
    ctx2,
    {
      tool: 'pen',
      drawStyle: 'freehand-double-arrow',
      color: '#0066FF',
      size: 20,
      points: [{ x: 10, y: 10 }, { x: 50, y: 30 }, { x: 100, y: 15 }, { x: 160, y: 40 }],
    },
    1000,
    800
  );
  assert.equal(ctx2.ops.filter((o) => Array.isArray(o) && o[0] === 'stroke').length, 3);

  // Highlighter sets translucent globalAlpha
  const ctx3 = makeMockCtx();
  renderImageStroke(
    ctx3,
    { tool: 'highlighter', drawStyle: 'line', color: '#FFF100', size: 40, points: [{ x: 10, y: 50 }, { x: 300, y: 50 }] },
    1000,
    800
  );
  const hlStroke = ctx3.ops.find((o) => Array.isArray(o) && o[0] === 'stroke');
  assert.equal(hlStroke[1], HIGHLIGHTER_ALPHA);

  // Width helpers scale smoothly
  assert.ok(computeStrokeWidth(50, 'highlighter', 1000, 1000) > computeStrokeWidth(50, 'pen', 1000, 1000));
  assert.ok(computePreviewStrokeWidth(50, 'highlighter') > computePreviewStrokeWidth(50, 'pen'));
});
