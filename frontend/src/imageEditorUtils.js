// Inline Image Markup Editor — Pure Palettes, Stroke Geometry, Hit-Testing & History (#417)

export const PEN_COLORS = [
  // Row 1: Neutrals
  { id: 'black', hex: '#000000', label: 'Black' },
  { id: 'white', hex: '#FFFFFF', label: 'White' },
  { id: 'light-gray', hex: '#D4D4D4', label: 'Light Gray' },
  { id: 'silver', hex: '#9E9E9E', label: 'Silver' },
  { id: 'gray', hex: '#737373', label: 'Gray' },
  { id: 'charcoal', hex: '#525252', label: 'Charcoal' },
  // Row 2: Warm vivid
  { id: 'berry', hex: '#A80054', label: 'Berry' },
  { id: 'red', hex: '#E81123', label: 'Red' },
  { id: 'orange', hex: '#FF6A00', label: 'Orange' },
  { id: 'amber', hex: '#FFAA00', label: 'Amber' },
  { id: 'gold', hex: '#FFD000', label: 'Gold' },
  { id: 'yellow', hex: '#FFF100', label: 'Yellow' },
  // Row 3: Cool vivid
  { id: 'lime', hex: '#9BE000', label: 'Lime' },
  { id: 'green', hex: '#16C60C', label: 'Green' },
  { id: 'forest', hex: '#008A3C', label: 'Forest Green' },
  { id: 'teal', hex: '#00A8C6', label: 'Teal' },
  { id: 'blue', hex: '#0066FF', label: 'Blue' },
  { id: 'indigo', hex: '#6B00E8', label: 'Indigo' },
  // Row 4: Deep & Earth
  { id: 'purple', hex: '#7C00CC', label: 'Purple' },
  { id: 'plum', hex: '#660066', label: 'Plum' },
  { id: 'peach', hex: '#FFDCC8', label: 'Peach' },
  { id: 'tan', hex: '#B88C5A', label: 'Tan' },
  { id: 'brown', hex: '#8C5228', label: 'Brown' },
  { id: 'dark-brown', hex: '#5C3317', label: 'Dark Brown' },
  // Row 5: Pastels
  { id: 'pink', hex: '#FF94E8', label: 'Pink' },
  { id: 'apricot', hex: '#FFBE78', label: 'Apricot' },
  { id: 'pale-yellow', hex: '#FFF478', label: 'Pale Yellow' },
  { id: 'mint', hex: '#19CC8C', label: 'Mint' },
  { id: 'sky-blue', hex: '#80D4FF', label: 'Sky Blue' },
  { id: 'lavender', hex: '#B4A7FF', label: 'Lavender' },
];

export const HIGHLIGHTER_COLORS = [
  { id: 'hl-yellow', hex: '#FFF100', label: 'Yellow' },
  { id: 'hl-green', hex: '#2CE600', label: 'Green' },
  { id: 'hl-cyan', hex: '#38D9FF', label: 'Cyan' },
  { id: 'hl-pink', hex: '#FF1493', label: 'Pink' },
  { id: 'hl-orange', hex: '#FF6A00', label: 'Orange' },
  { id: 'hl-purple', hex: '#8A2BE2', label: 'Purple' },
];

export const PEN_DRAW_STYLES = [
  { id: 'freehand', label: 'Freehand' },
  { id: 'freehand-arrow', label: 'Freehand Arrow' },
  { id: 'freehand-double-arrow', label: 'Freehand Double Arrow' },
  { id: 'line', label: 'Straight Line' },
  { id: 'arrow', label: 'Arrow' },
  { id: 'double-arrow', label: 'Double Arrow' },
];

export const HIGHLIGHTER_DRAW_STYLES = [
  { id: 'freehand', label: 'Freehand' },
  { id: 'line', label: 'Straight Line' },
];

export const DEFAULT_PEN_COLOR = '#E81123';
export const DEFAULT_HIGHLIGHTER_COLOR = '#FFF100';
export const DEFAULT_PEN_SIZE = 24;
export const DEFAULT_HIGHLIGHTER_SIZE = 32;
export const HIGHLIGHTER_ALPHA = 0.42;

export function createEditorHistory(initialStrokes = []) {
  return {
    past: [],
    present: Array.isArray(initialStrokes) ? [...initialStrokes] : [],
    future: [],
  };
}

export function pushEditorHistory(history, nextStrokes) {
  const safePast = Array.isArray(history?.past) ? history.past : [];
  const safePresent = Array.isArray(history?.present) ? history.present : [];
  return {
    past: [...safePast.slice(-99), safePresent],
    present: Array.isArray(nextStrokes) ? [...nextStrokes] : [],
    future: [],
  };
}

export function undoEditorHistory(history) {
  if (!history || !Array.isArray(history.past) || history.past.length === 0) {
    return history;
  }
  const previous = history.past[history.past.length - 1];
  return {
    past: history.past.slice(0, -1),
    present: previous,
    future: [history.present, ...(history.future || [])],
  };
}

export function redoEditorHistory(history) {
  if (!history || !Array.isArray(history.future) || history.future.length === 0) {
    return history;
  }
  const [next, ...restFuture] = history.future;
  return {
    past: [...(history.past || []), history.present],
    present: next,
    future: restFuture,
  };
}

export function resolveCanvasExportFormat(filePath) {
  const clean = String(filePath || '').trim().toLowerCase();
  const dotIdx = clean.lastIndexOf('.');
  const ext = dotIdx >= 0 ? clean.slice(dotIdx) : '';
  if (ext === '.jpg' || ext === '.jpeg') {
    return { mimeType: 'image/jpeg', quality: 0.92, ext: ext, canOverwrite: true, formatLabel: 'JPG' };
  }
  if (ext === '.webp') {
    return { mimeType: 'image/webp', quality: 0.92, ext: '.webp', canOverwrite: true, formatLabel: 'WEBP' };
  }
  if (ext === '.png') {
    return { mimeType: 'image/png', quality: undefined, ext: '.png', canOverwrite: true, formatLabel: 'PNG' };
  }
  const label = ext ? ext.slice(1).toUpperCase() : 'IMG';
  return { mimeType: 'image/png', quality: undefined, ext: '.png', canOverwrite: false, formatLabel: label };
}

export function computeStrokeWidth(sizeSlider, tool, imgWidth = 1000, imgHeight = 1000) {
  const clamped = Math.max(1, Math.min(100, Number(sizeSlider) || 24));
  const diag = Math.hypot(Math.max(1, Number(imgWidth) || 1000), Math.max(1, Number(imgHeight) || 1000));
  const scale = Math.max(0.35, Math.min(4.5, diag / 1400));
  if (tool === 'highlighter') {
    const basePx = 8 + (clamped / 100) * 38;
    return Math.max(4, basePx * scale);
  }
  const basePx = 1.5 + (clamped / 100) * 16.5;
  return Math.max(1.2, basePx * scale);
}

export function computePreviewStrokeWidth(sizeSlider, tool) {
  const clamped = Math.max(1, Math.min(100, Number(sizeSlider) || 24));
  if (tool === 'highlighter') {
    return 4 + (clamped / 100) * 18;
  }
  return 1.2 + (clamped / 100) * 8.8;
}

export function isStraightStyle(drawStyle) {
  return drawStyle === 'line' || drawStyle === 'arrow' || drawStyle === 'double-arrow';
}

export function pointToSegmentDistance(px, py, x1, y1, x2, y2) {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const lenSq = dx * dx + dy * dy;
  if (lenSq <= 1e-6) {
    return Math.hypot(px - x1, py - y1);
  }
  const t = Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / lenSq));
  const projX = x1 + t * dx;
  const projY = y1 + t * dy;
  return Math.hypot(px - projX, py - projY);
}

export function findHitStrokeIndex(strokes, pt, imgWidth = 1000, imgHeight = 1000, pointerPaddingPx = 8) {
  if (!Array.isArray(strokes) || strokes.length === 0 || !pt) return -1;
  // Walk top-most stroke first
  for (let i = strokes.length - 1; i >= 0; i -= 1) {
    const stroke = strokes[i];
    const pts = stroke?.points;
    if (!Array.isArray(pts) || pts.length === 0) continue;
    const width = computeStrokeWidth(stroke.size, stroke.tool, imgWidth, imgHeight);
    const threshold = width * 0.6 + Math.max(4, pointerPaddingPx);

    if (pts.length === 1) {
      if (Math.hypot(pt.x - pts[0].x, pt.y - pts[0].y) <= threshold) {
        return i;
      }
      continue;
    }

    if (isStraightStyle(stroke.drawStyle)) {
      const start = pts[0];
      const end = pts[pts.length - 1];
      if (pointToSegmentDistance(pt.x, pt.y, start.x, start.y, end.x, end.y) <= threshold) {
        return i;
      }
      continue;
    }

    for (let j = 1; j < pts.length; j += 1) {
      const a = pts[j - 1];
      const b = pts[j];
      if (pointToSegmentDistance(pt.x, pt.y, a.x, a.y, b.x, b.y) <= threshold) {
        return i;
      }
    }
  }
  return -1;
}

function computeEndpointTangentAngle(points, atStart, minArcLen) {
  if (!Array.isArray(points) || points.length < 2) return null;
  if (atStart) {
    const origin = points[0];
    let acc = 0;
    for (let i = 1; i < points.length; i += 1) {
      acc += Math.hypot(points[i].x - points[i - 1].x, points[i].y - points[i - 1].y);
      if (acc >= minArcLen || i === points.length - 1) {
        const dx = origin.x - points[i].x;
        const dy = origin.y - points[i].y;
        if (Math.hypot(dx, dy) < 1e-3) return null;
        return Math.atan2(dy, dx);
      }
    }
    return null;
  }
  const tip = points[points.length - 1];
  let acc = 0;
  for (let i = points.length - 2; i >= 0; i -= 1) {
    acc += Math.hypot(points[i + 1].x - points[i].x, points[i + 1].y - points[i].y);
    if (acc >= minArcLen || i === 0) {
      const dx = tip.x - points[i].x;
      const dy = tip.y - points[i].y;
      if (Math.hypot(dx, dy) < 1e-3) return null;
      return Math.atan2(dy, dx);
    }
  }
  return null;
}

function drawChevronArrowHead(ctx, tipX, tipY, angle, lineWidth) {
  const headLen = Math.max(lineWidth * 3.1, 10);
  const spread = Math.PI / 6;
  ctx.beginPath();
  ctx.moveTo(
    tipX - headLen * Math.cos(angle - spread),
    tipY - headLen * Math.sin(angle - spread)
  );
  ctx.lineTo(tipX, tipY);
  ctx.lineTo(
    tipX - headLen * Math.cos(angle + spread),
    tipY - headLen * Math.sin(angle + spread)
  );
  ctx.stroke();
}

export function renderImageStroke(ctx, stroke, imgWidth = 1000, imgHeight = 1000) {
  if (!ctx || !stroke || !Array.isArray(stroke.points) || stroke.points.length === 0) return;
  const pts = stroke.points;
  const lineWidth = computeStrokeWidth(stroke.size, stroke.tool, imgWidth, imgHeight);
  const isHighlighter = stroke.tool === 'highlighter';
  const style = stroke.drawStyle || 'freehand';

  ctx.save();
  ctx.strokeStyle = stroke.color || (isHighlighter ? DEFAULT_HIGHLIGHTER_COLOR : DEFAULT_PEN_COLOR);
  ctx.fillStyle = ctx.strokeStyle;
  ctx.lineWidth = lineWidth;
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';
  if (isHighlighter) {
    ctx.globalAlpha = HIGHLIGHTER_ALPHA;
  }

  if (pts.length === 1) {
    ctx.beginPath();
    ctx.arc(pts[0].x, pts[0].y, lineWidth / 2, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
    return;
  }

  if (isStraightStyle(style)) {
    const start = pts[0];
    const end = pts[pts.length - 1];
    ctx.beginPath();
    ctx.moveTo(start.x, start.y);
    ctx.lineTo(end.x, end.y);
    ctx.stroke();

    const dist = Math.hypot(end.x - start.x, end.y - start.y);
    if (dist >= 4) {
      const endAngle = Math.atan2(end.y - start.y, end.x - start.x);
      if (style === 'arrow' || style === 'double-arrow') {
        drawChevronArrowHead(ctx, end.x, end.y, endAngle, lineWidth);
      }
      if (style === 'double-arrow') {
        drawChevronArrowHead(ctx, start.x, start.y, endAngle + Math.PI, lineWidth);
      }
    }
    ctx.restore();
    return;
  }

  // Smooth freehand stroke via quadratic midpoint interpolation
  ctx.beginPath();
  ctx.moveTo(pts[0].x, pts[0].y);
  if (pts.length === 2) {
    ctx.lineTo(pts[1].x, pts[1].y);
  } else {
    for (let i = 1; i < pts.length - 1; i += 1) {
      const midX = (pts[i].x + pts[i + 1].x) / 2;
      const midY = (pts[i].y + pts[i + 1].y) / 2;
      ctx.quadraticCurveTo(pts[i].x, pts[i].y, midX, midY);
    }
    const last = pts[pts.length - 1];
    ctx.lineTo(last.x, last.y);
  }
  ctx.stroke();

  if (!isHighlighter && (style === 'freehand-arrow' || style === 'freehand-double-arrow')) {
    const minArc = Math.max(lineWidth * 2.5, 14);
    const endAngle = computeEndpointTangentAngle(pts, false, minArc);
    if (endAngle !== null) {
      const last = pts[pts.length - 1];
      drawChevronArrowHead(ctx, last.x, last.y, endAngle, lineWidth);
    }
    if (style === 'freehand-double-arrow') {
      const startAngle = computeEndpointTangentAngle(pts, true, minArc);
      if (startAngle !== null) {
        drawChevronArrowHead(ctx, pts[0].x, pts[0].y, startAngle, lineWidth);
      }
    }
  }

  ctx.restore();
}
