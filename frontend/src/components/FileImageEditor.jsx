import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  DEFAULT_HIGHLIGHTER_COLOR,
  DEFAULT_HIGHLIGHTER_SIZE,
  DEFAULT_PEN_COLOR,
  DEFAULT_PEN_SIZE,
  HIGHLIGHTER_COLORS,
  HIGHLIGHTER_DRAW_STYLES,
  PEN_COLORS,
  PEN_DRAW_STYLES,
  computePreviewStrokeWidth,
  createEditorHistory,
  findHitStrokeIndex,
  isStraightStyle,
  pushEditorHistory,
  redoEditorHistory,
  renderImageStroke,
  resolveCanvasExportFormat,
  undoEditorHistory,
} from '../imageEditorUtils';

function DrawStyleGlyph({ styleId }) {
  switch (styleId) {
    case 'freehand':
      return (
        <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
          <path d="M5 7c4 0 14 0 14 3s-14 2-14 5 10 3 14 3" />
        </svg>
      );
    case 'freehand-arrow':
      return (
        <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
          <path d="M5 7c4 0 12 0 12 2.8S5 11.8 5 14.5c0 2 7 2.5 13 2.5" />
          <path d="M15.2 14.2 18.5 17 15.2 19.8" />
        </svg>
      );
    case 'freehand-double-arrow':
      return (
        <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
          <path d="M8.8 4.4 5.5 7 8.8 9.6" />
          <path d="M6 7c4 0 12 0 12 2.6S6 11.6 6 14.4c0 2 6.5 2.6 12 2.6" />
          <path d="M15.2 14.4 18.5 17 15.2 19.6" />
        </svg>
      );
    case 'line':
      return (
        <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">
          <line x1="6" y1="6" x2="18" y2="18" />
        </svg>
      );
    case 'arrow':
      return (
        <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
          <line x1="18" y1="18" x2="6.5" y2="6.5" />
          <polyline points="13 6 6 6 6 13" />
        </svg>
      );
    case 'double-arrow':
      return (
        <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
          <line x1="6.5" y1="6.5" x2="17.5" y2="17.5" />
          <polyline points="12.5 6 6 6 6 12.5" />
          <polyline points="11.5 18 18 18 18 11.5" />
        </svg>
      );
    default:
      return null;
  }
}

function PenToolGlyph({ color }) {
  return (
    <svg viewBox="0 0 24 24" width="19" height="19" fill="none">
      <path d="M6 3h12l-2.3 10.5L12 20l-3.7-6.5L6 3z" stroke={color} strokeWidth="1.8" strokeLinejoin="round" />
      <path d="M9.6 13.5h4.8L12 19l-2.4-5.5z" fill={color} />
    </svg>
  );
}

function HighlighterToolGlyph({ color }) {
  return (
    <svg viewBox="0 0 24 24" width="19" height="19" fill="none">
      <path d="M6 3h12v6.5L15.5 13h-7L6 9.5V3z" fill={color} fillOpacity="0.88" stroke={color} strokeWidth="1.4" strokeLinejoin="round" />
      <path d="M9.5 13h5v4.2l-5 2.3V13z" fill={color} />
    </svg>
  );
}

function EraserToolGlyph() {
  return (
    <svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
      <path d="m7 21-4.3-4.3c-1-1-1-2.5 0-3.4l9.6-9.6c1-1 2.5-1 3.4 0l5.6 5.6c1 1 1 2.5 0 3.4L13 21" />
      <path d="M22 21H7" />
      <path d="m5 11 9 9" />
    </svg>
  );
}

export default function FileImageEditor({
  filePath,
  fileLabel,
  blobUrl,
  onCancel,
  onSavedOverwrite,
  onSavedCopy,
}) {
  const [tool, setTool] = useState('pen'); // pen | highlighter | eraser
  const [openPopover, setOpenPopover] = useState(null); // null | 'pen' | 'highlighter' | 'eraser'
  const [saveMenuOpen, setSaveMenuOpen] = useState(false);

  const [penColor, setPenColor] = useState(DEFAULT_PEN_COLOR);
  const [penSize, setPenSize] = useState(DEFAULT_PEN_SIZE);
  const [penStyle, setPenStyle] = useState('freehand');

  const [highlighterColor, setHighlighterColor] = useState(DEFAULT_HIGHLIGHTER_COLOR);
  const [highlighterSize, setHighlighterSize] = useState(DEFAULT_HIGHLIGHTER_SIZE);
  const [highlighterStyle, setHighlighterStyle] = useState('freehand');

  const [history, setHistory] = useState(() => createEditorHistory());
  const [draftStroke, setDraftStroke] = useState(null);
  const [erasePreviewStrokes, setErasePreviewStrokes] = useState(null);

  const [imgReady, setImgReady] = useState(false);
  const [imgDims, setImgDims] = useState({ width: 0, height: 0 });
  const [stageDims, setStageDims] = useState({ width: 0, height: 0 });
  const [zoomMode, setZoomMode] = useState('fit'); // fit | custom
  const [customZoomPct, setCustomZoomPct] = useState(100);

  const [busyAction, setBusyAction] = useState(''); // '' | 'overwrite' | 'copy' | 'clipboard'
  const [statusMsg, setStatusMsg] = useState('');
  const [errorMsg, setErrorMsg] = useState('');

  const canvasRef = useRef(null);
  const stageRef = useRef(null);
  const toolbarRef = useRef(null);
  const imgObjRef = useRef(null);
  const pointerDownRef = useRef(false);
  const eraseWorkingRef = useRef(null);
  const eraseDidMutateRef = useRef(false);
  const statusTimerRef = useRef(null);

  const exportFormat = useMemo(() => resolveCanvasExportFormat(filePath), [filePath]);
  const visibleStrokes = erasePreviewStrokes ?? history.present;
  const canUndo = history.past.length > 0;
  const canRedo = history.future.length > 0;

  const flashStatus = useCallback((msg) => {
    setErrorMsg('');
    setStatusMsg(msg);
    if (statusTimerRef.current) clearTimeout(statusTimerRef.current);
    statusTimerRef.current = setTimeout(() => {
      setStatusMsg('');
      statusTimerRef.current = null;
    }, 3200);
  }, []);

  useEffect(() => () => {
    if (statusTimerRef.current) clearTimeout(statusTimerRef.current);
  }, []);

  // Load image into an offscreen HTMLImageElement from blobUrl (or /api/file/raw fallback)
  useEffect(() => {
    let cancelled = false;
    let ownedUrl = '';
    setImgReady(false);
    setErrorMsg('');

    const loadFromUrl = (srcUrl) => {
      const img = new Image();
      img.onload = () => {
        if (cancelled) return;
        imgObjRef.current = img;
        setImgDims({
          width: img.naturalWidth || img.width || 1,
          height: img.naturalHeight || img.height || 1,
        });
        setImgReady(true);
      };
      img.onerror = () => {
        if (!cancelled) setErrorMsg('Failed to decode image for editing.');
      };
      img.src = srcUrl;
    };

    if (blobUrl) {
      loadFromUrl(blobUrl);
    } else if (filePath) {
      (async () => {
        try {
          const res = await fetch(`/api/file/raw?path=${encodeURIComponent(filePath)}`);
          if (!res.ok) {
            if (!cancelled) setErrorMsg(`Failed to load image (HTTP ${res.status}).`);
            return;
          }
          const blob = await res.blob();
          ownedUrl = URL.createObjectURL(blob);
          loadFromUrl(ownedUrl);
        } catch (err) {
          if (!cancelled) setErrorMsg(err?.message || 'Failed to load image.');
        }
      })();
    }

    return () => {
      cancelled = true;
      if (ownedUrl) {
        try {
          URL.revokeObjectURL(ownedUrl);
        } catch {}
      }
    };
  }, [blobUrl, filePath]);

  // Measure canvas stage to compute true fit-to-pane zoom percentage
  useEffect(() => {
    const el = stageRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return undefined;
    const update = () => {
      setStageDims({ width: el.clientWidth, height: el.clientHeight });
    };
    update();
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const fitZoomPct = useMemo(() => {
    if (!imgDims.width || !imgDims.height || !stageDims.width || !stageDims.height) return 100;
    const padW = Math.max(120, stageDims.width - 36);
    const padH = Math.max(120, stageDims.height - 36);
    const ratio = Math.min(1, padW / imgDims.width, padH / imgDims.height);
    return Math.max(5, Math.round(ratio * 100));
  }, [imgDims, stageDims]);

  const effectiveZoomPct = zoomMode === 'fit' ? fitZoomPct : customZoomPct;

  const displayDims = useMemo(() => {
    if (!imgDims.width || !imgDims.height) return { width: 0, height: 0 };
    const factor = effectiveZoomPct / 100;
    return {
      width: Math.max(1, Math.round(imgDims.width * factor)),
      height: Math.max(1, Math.round(imgDims.height * factor)),
    };
  }, [imgDims, effectiveZoomPct]);

  // Repaint full-resolution canvas whenever image or strokes change
  const repaintCanvas = useCallback(() => {
    const canvas = canvasRef.current;
    const img = imgObjRef.current;
    if (!canvas || !img || !imgReady) return;
    const w = imgDims.width || img.naturalWidth || 1;
    const h = imgDims.height || img.naturalHeight || 1;
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.clearRect(0, 0, w, h);
    ctx.drawImage(img, 0, 0, w, h);
    for (const stroke of visibleStrokes) {
      renderImageStroke(ctx, stroke, w, h);
    }
    if (draftStroke) {
      renderImageStroke(ctx, draftStroke, w, h);
    }
  }, [imgReady, imgDims, visibleStrokes, draftStroke]);

  useEffect(() => {
    repaintCanvas();
  }, [repaintCanvas]);

  // Dismiss popovers/menus on outside click
  useEffect(() => {
    if (!openPopover && !saveMenuOpen) return undefined;
    const onDocDown = (ev) => {
      if (toolbarRef.current && toolbarRef.current.contains(ev.target)) return;
      setOpenPopover(null);
      setSaveMenuOpen(false);
    };
    document.addEventListener('pointerdown', onDocDown);
    return () => document.removeEventListener('pointerdown', onDocDown);
  }, [openPopover, saveMenuOpen]);

  const handleUndo = useCallback(() => {
    setHistory((prev) => undoEditorHistory(prev));
  }, []);

  const handleRedo = useCallback(() => {
    setHistory((prev) => redoEditorHistory(prev));
  }, []);

  // Keyboard shortcuts: Ctrl+Z, Ctrl+Y / Ctrl+Shift+Z, Escape
  useEffect(() => {
    const onKeyDown = (ev) => {
      const mod = ev.ctrlKey || ev.metaKey;
      const key = (ev.key || '').toLowerCase();
      if (mod && key === 'z' && !ev.shiftKey) {
        ev.preventDefault();
        handleUndo();
      } else if (mod && (key === 'y' || (key === 'z' && ev.shiftKey))) {
        ev.preventDefault();
        handleRedo();
      } else if (ev.key === 'Escape') {
        if (openPopover || saveMenuOpen) {
          ev.preventDefault();
          setOpenPopover(null);
          setSaveMenuOpen(false);
        } else {
          ev.preventDefault();
          onCancel?.();
        }
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [handleUndo, handleRedo, openPopover, saveMenuOpen, onCancel]);

  const toCanvasCoords = (ev) => {
    const canvas = canvasRef.current;
    if (!canvas) return { x: 0, y: 0, scaleX: 1 };
    const rect = canvas.getBoundingClientRect();
    const scaleX = canvas.width / Math.max(1, rect.width);
    const scaleY = canvas.height / Math.max(1, rect.height);
    return {
      x: Math.max(0, Math.min(canvas.width, (ev.clientX - rect.left) * scaleX)),
      y: Math.max(0, Math.min(canvas.height, (ev.clientY - rect.top) * scaleY)),
      scaleX,
    };
  };

  const eraseAtPoint = (pt, scaleX) => {
    const working = eraseWorkingRef.current;
    if (!working || working.length === 0) return;
    const hitIdx = findHitStrokeIndex(
      working,
      pt,
      imgDims.width,
      imgDims.height,
      Math.max(8, 12 * scaleX)
    );
    if (hitIdx >= 0) {
      const next = [...working.slice(0, hitIdx), ...working.slice(hitIdx + 1)];
      eraseWorkingRef.current = next;
      eraseDidMutateRef.current = true;
      setErasePreviewStrokes(next);
    }
  };

  const handlePointerDown = (ev) => {
    if (!imgReady) return;
    if (ev.button !== undefined && ev.button !== 0) return;
    ev.preventDefault();
    setOpenPopover(null);
    setSaveMenuOpen(false);
    try {
      ev.currentTarget.setPointerCapture?.(ev.pointerId);
    } catch {}
    pointerDownRef.current = true;
    const { x, y, scaleX } = toCanvasCoords(ev);

    if (tool === 'eraser') {
      eraseWorkingRef.current = [...history.present];
      eraseDidMutateRef.current = false;
      eraseAtPoint({ x, y }, scaleX);
      return;
    }

    const activeColor = tool === 'highlighter' ? highlighterColor : penColor;
    const activeSize = tool === 'highlighter' ? highlighterSize : penSize;
    const activeStyle = tool === 'highlighter' ? highlighterStyle : penStyle;

    setDraftStroke({
      id: `stk-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
      tool,
      drawStyle: activeStyle,
      color: activeColor,
      size: activeSize,
      points: [{ x, y }],
    });
  };

  const handlePointerMove = (ev) => {
    if (!pointerDownRef.current) return;
    ev.preventDefault();
    const { x, y, scaleX } = toCanvasCoords(ev);

    if (tool === 'eraser') {
      eraseAtPoint({ x, y }, scaleX);
      return;
    }

    setDraftStroke((prev) => {
      if (!prev) return null;
      if (isStraightStyle(prev.drawStyle)) {
        return { ...prev, points: [prev.points[0], { x, y }] };
      }
      const last = prev.points[prev.points.length - 1];
      if (last && Math.hypot(x - last.x, y - last.y) < 1.5) return prev;
      return { ...prev, points: [...prev.points, { x, y }] };
    });
  };

  const handlePointerUp = (ev) => {
    if (!pointerDownRef.current) return;
    pointerDownRef.current = false;
    try {
      ev.currentTarget.releasePointerCapture?.(ev.pointerId);
    } catch {}

    if (tool === 'eraser') {
      if (eraseDidMutateRef.current && eraseWorkingRef.current) {
        const committed = eraseWorkingRef.current;
        setHistory((prev) => pushEditorHistory(prev, committed));
      }
      eraseWorkingRef.current = null;
      eraseDidMutateRef.current = false;
      setErasePreviewStrokes(null);
      return;
    }

    if (draftStroke) {
      const committed = draftStroke;
      setDraftStroke(null);
      setHistory((prev) => pushEditorHistory(prev, [...prev.present, committed]));
    }
  };

  const handleToolClick = (nextTool) => {
    setSaveMenuOpen(false);
    if (tool === nextTool) {
      setOpenPopover((prev) => (prev === nextTool ? null : nextTool));
    } else {
      setTool(nextTool);
      setOpenPopover(null);
    }
  };

  const handleEraseAll = () => {
    setOpenPopover(null);
    if (history.present.length === 0) return;
    setHistory((prev) => pushEditorHistory(prev, []));
  };

  const saveToServer = async (mode) => {
    const canvas = canvasRef.current;
    if (!canvas || !imgReady || busyAction) return;
    const effectiveMode = mode === 'overwrite' && !exportFormat.canOverwrite ? 'copy' : mode;
    setSaveMenuOpen(false);
    setOpenPopover(null);
    setBusyAction(effectiveMode);
    setErrorMsg('');

    try {
      const dataUrl = exportFormat.quality !== undefined
        ? canvas.toDataURL(exportFormat.mimeType, exportFormat.quality)
        : canvas.toDataURL(exportFormat.mimeType);

      const res = await fetch('/api/file/image/save', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          path: filePath,
          image_base64: dataUrl,
          mode: effectiveMode,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setErrorMsg(data?.error || data?.detail || `Save failed (HTTP ${res.status}).`);
        return;
      }

      if (effectiveMode === 'copy') {
        await onSavedCopy?.(data);
      } else {
        await onSavedOverwrite?.(data);
      }
    } catch (err) {
      setErrorMsg(err?.message || 'Failed to save image.');
    } finally {
      setBusyAction('');
    }
  };

  const handleCopyImageToClipboard = async () => {
    const canvas = canvasRef.current;
    if (!canvas || !imgReady || busyAction) return;
    setSaveMenuOpen(false);
    setOpenPopover(null);
    setBusyAction('clipboard');
    setErrorMsg('');
    try {
      if (typeof navigator === 'undefined' || !navigator.clipboard?.write || typeof ClipboardItem === 'undefined') {
        setErrorMsg('Clipboard image copy requires HTTPS or localhost with browser ClipboardItem support.');
        return;
      }
      const blob = await new Promise((resolve, reject) => {
        canvas.toBlob((b) => (b ? resolve(b) : reject(new Error('Failed to encode PNG blob'))), 'image/png');
      });
      await navigator.clipboard.write([new ClipboardItem({ 'image/png': blob })]);
      flashStatus('Copied image to clipboard');
    } catch (err) {
      setErrorMsg(err?.message || 'Could not copy image to clipboard.');
    } finally {
      setBusyAction('');
    }
  };

  const adjustZoomBy = (delta) => {
    const base = effectiveZoomPct;
    const next = Math.max(10, Math.min(400, base + delta));
    setZoomMode('custom');
    setCustomZoomPct(next);
  };

  const handleStageWheel = (ev) => {
    if (!ev.ctrlKey && !ev.metaKey) return;
    ev.preventDefault();
    adjustZoomBy(ev.deltaY < 0 ? 15 : -15);
  };

  const activePreviewWidth = tool === 'highlighter'
    ? computePreviewStrokeWidth(highlighterSize, 'highlighter')
    : computePreviewStrokeWidth(penSize, 'pen');

  return (
    <div className="img-editor-root">
      <div className="img-editor-topbar" ref={toolbarRef}>
        {/* Left group: Undo, Redo, Cancel, Save split-dropdown */}
        <div className="img-editor-left-actions">
          <button
            type="button"
            className="img-editor-icon-btn"
            disabled={!canUndo || Boolean(busyAction)}
            onClick={handleUndo}
            title="Undo (Ctrl+Z)"
            aria-label="Undo"
          >
            <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M9 14 4 9l5-5" />
              <path d="M4 9h10.5a5.5 5.5 0 0 1 5.5 5.5v0a5.5 5.5 0 0 1-5.5 5.5H11" />
            </svg>
          </button>
          <button
            type="button"
            className="img-editor-icon-btn"
            disabled={!canRedo || Boolean(busyAction)}
            onClick={handleRedo}
            title="Redo (Ctrl+Y)"
            aria-label="Redo"
          >
            <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="m15 14 5-5-5-5" />
              <path d="M20 9H9.5A5.5 5.5 0 0 0 4 14.5v0A5.5 5.5 0 0 0 9.5 20H13" />
            </svg>
          </button>

          <button
            type="button"
            className="img-editor-text-btn"
            disabled={Boolean(busyAction)}
            onClick={onCancel}
            title="Discard annotations and exit edit mode (Esc)"
          >
            Cancel
          </button>

          <div className="img-editor-save-group">
            <button
              type="button"
              className="img-editor-save-primary"
              disabled={!imgReady || Boolean(busyAction)}
              onClick={() => saveToServer('overwrite')}
              title={
                exportFormat.canOverwrite
                  ? `Save changes directly to ${fileLabel || 'this image'}`
                  : 'Saves an annotated PNG copy (direct overwrite unavailable for this format)'
              }
            >
              {busyAction === 'overwrite' || busyAction === 'copy'
                ? 'Saving...'
                : busyAction === 'clipboard'
                  ? 'Copying...'
                  : 'Save'}
            </button>
            <button
              type="button"
              className={`img-editor-save-caret ${saveMenuOpen ? 'open' : ''}`}
              disabled={!imgReady || Boolean(busyAction)}
              onClick={() => {
                setOpenPopover(null);
                setSaveMenuOpen((prev) => !prev);
              }}
              title="More save options"
              aria-label="Save options"
              aria-expanded={saveMenuOpen}
            >
              <svg viewBox="0 0 12 12" width="10" height="10" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                <polyline points="2.5 4.2 6 7.8 9.5 4.2" />
              </svg>
            </button>

            {saveMenuOpen && (
              <div className="img-editor-save-menu" role="menu">
                {exportFormat.canOverwrite && (
                  <button
                    type="button"
                    role="menuitem"
                    className="img-editor-save-menu-item"
                    onClick={() => saveToServer('overwrite')}
                  >
                    <span>Save</span>
                    <span className="img-editor-save-menu-hint">Overwrite</span>
                  </button>
                )}
                <button
                  type="button"
                  role="menuitem"
                  className="img-editor-save-menu-item"
                  onClick={() => saveToServer('copy')}
                >
                  <span>Save as copy</span>
                  <span className="img-editor-save-menu-hint">New file</span>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  className="img-editor-save-menu-item"
                  onClick={handleCopyImageToClipboard}
                >
                  <span>Copy image</span>
                  <span className="img-editor-save-menu-hint">Clipboard</span>
                </button>
              </div>
            )}
          </div>
        </div>

        {/* Center group: Pen, Highlighter, Eraser + Anchored Popovers */}
        <div className="img-editor-tools">
          {/* Pen tool */}
          <div className="img-editor-tool-slot">
            <button
              type="button"
              className={`img-editor-tool-btn ${tool === 'pen' ? 'active' : ''}`}
              onClick={() => handleToolClick('pen')}
              title="Pen (click again for colors, size & draw styles)"
              aria-label="Pen tool"
              aria-pressed={tool === 'pen'}
            >
              <PenToolGlyph color={penColor} />
              {tool === 'pen' && <span className="img-editor-tool-chevron">⌄</span>}
            </button>

            {openPopover === 'pen' && (
              <div className="img-editor-popover" onClick={(e) => e.stopPropagation()}>
                <div className="img-editor-pop-label">Colors</div>
                <div className="img-editor-color-grid">
                  {PEN_COLORS.map((swatch) => {
                    const selected = penColor.toUpperCase() === swatch.hex.toUpperCase();
                    return (
                      <button
                        key={swatch.id}
                        type="button"
                        className={`img-editor-swatch ${selected ? 'selected' : ''}`}
                        style={{ backgroundColor: swatch.hex }}
                        onClick={() => setPenColor(swatch.hex)}
                        title={swatch.label}
                        aria-label={swatch.label}
                      />
                    );
                  })}
                </div>

                <div className="img-editor-pop-label" style={{ marginTop: '12px' }}>Size</div>
                <div className="img-editor-size-preview">
                  <svg viewBox="0 0 224 44" width="100%" height="38">
                    <path
                      d="M 14 26 C 52 6, 86 6, 118 22 C 150 38, 182 38, 210 16"
                      fill="none"
                      stroke={penColor}
                      strokeWidth={activePreviewWidth}
                      strokeLinecap="round"
                    />
                  </svg>
                </div>
                <input
                  type="range"
                  min={1}
                  max={100}
                  value={penSize}
                  onChange={(e) => setPenSize(Number(e.target.value))}
                  className="img-editor-slider"
                  aria-label="Pen size"
                />

                <div className="img-editor-pop-label" style={{ marginTop: '12px' }}>Draw style</div>
                <div className="img-editor-style-row">
                  {PEN_DRAW_STYLES.map((st) => (
                    <button
                      key={st.id}
                      type="button"
                      className={`img-editor-style-btn ${penStyle === st.id ? 'active' : ''}`}
                      onClick={() => setPenStyle(st.id)}
                      title={st.label}
                      aria-label={st.label}
                    >
                      <DrawStyleGlyph styleId={st.id} />
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>

          {/* Highlighter tool */}
          <div className="img-editor-tool-slot">
            <button
              type="button"
              className={`img-editor-tool-btn ${tool === 'highlighter' ? 'active' : ''}`}
              onClick={() => handleToolClick('highlighter')}
              title="Highlighter (click again for colors, size & draw styles)"
              aria-label="Highlighter tool"
              aria-pressed={tool === 'highlighter'}
            >
              <HighlighterToolGlyph color={highlighterColor} />
              {tool === 'highlighter' && <span className="img-editor-tool-chevron">⌄</span>}
            </button>

            {openPopover === 'highlighter' && (
              <div className="img-editor-popover" onClick={(e) => e.stopPropagation()}>
                <div className="img-editor-pop-label">Colors</div>
                <div className="img-editor-color-grid">
                  {HIGHLIGHTER_COLORS.map((swatch) => {
                    const selected = highlighterColor.toUpperCase() === swatch.hex.toUpperCase();
                    return (
                      <button
                        key={swatch.id}
                        type="button"
                        className={`img-editor-swatch ${selected ? 'selected' : ''}`}
                        style={{ backgroundColor: swatch.hex }}
                        onClick={() => setHighlighterColor(swatch.hex)}
                        title={swatch.label}
                        aria-label={swatch.label}
                      />
                    );
                  })}
                </div>

                <div className="img-editor-pop-label" style={{ marginTop: '12px' }}>Size</div>
                <div className="img-editor-size-preview">
                  <svg viewBox="0 0 224 44" width="100%" height="40">
                    <path
                      d="M 16 28 C 52 8, 86 8, 118 22 C 150 36, 182 36, 208 16"
                      fill="none"
                      stroke={highlighterColor}
                      strokeOpacity="0.88"
                      strokeWidth={activePreviewWidth}
                      strokeLinecap="round"
                    />
                  </svg>
                </div>
                <input
                  type="range"
                  min={1}
                  max={100}
                  value={highlighterSize}
                  onChange={(e) => setHighlighterSize(Number(e.target.value))}
                  className="img-editor-slider"
                  aria-label="Highlighter size"
                />

                <div className="img-editor-pop-label" style={{ marginTop: '12px' }}>Draw style</div>
                <div className="img-editor-style-row">
                  {HIGHLIGHTER_DRAW_STYLES.map((st) => (
                    <button
                      key={st.id}
                      type="button"
                      className={`img-editor-style-btn ${highlighterStyle === st.id ? 'active' : ''}`}
                      onClick={() => setHighlighterStyle(st.id)}
                      title={st.label}
                      aria-label={st.label}
                    >
                      <DrawStyleGlyph styleId={st.id} />
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>

          {/* Eraser tool */}
          <div className="img-editor-tool-slot">
            <button
              type="button"
              className={`img-editor-tool-btn ${tool === 'eraser' ? 'active' : ''}`}
              onClick={() => handleToolClick('eraser')}
              title="Stroke eraser (click again to erase all annotations)"
              aria-label="Eraser tool"
              aria-pressed={tool === 'eraser'}
            >
              <EraserToolGlyph />
              {tool === 'eraser' && <span className="img-editor-tool-chevron">⌄</span>}
            </button>

            {openPopover === 'eraser' && (
              <div className="img-editor-popover img-editor-popover-compact" onClick={(e) => e.stopPropagation()}>
                <button
                  type="button"
                  className="img-editor-erase-all-btn"
                  disabled={history.present.length === 0}
                  onClick={handleEraseAll}
                >
                  <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                    <polyline points="3 6 5 6 21 6" />
                    <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
                  </svg>
                  <span>Erase all annotations</span>
                </button>
              </div>
            )}
          </div>
        </div>

        {/* Right spacer to keep tool group visually centered */}
        <div className="img-editor-right-spacer" />
      </div>

      {/* Interactive Canvas Stage */}
      <div
        ref={stageRef}
        className={`img-editor-stage ${zoomMode === 'custom' ? 'is-custom-zoom' : ''}`}
        onWheel={handleStageWheel}
      >
        {!imgReady && !errorMsg && (
          <div className="fleet-empty-state" style={{ margin: 'auto' }}>
            Loading image into editor...
          </div>
        )}
        <canvas
          ref={canvasRef}
          className={`img-editor-canvas ${tool === 'eraser' ? 'cursor-eraser' : 'cursor-draw'}`}
          style={
            imgReady && displayDims.width > 0
              ? {
                  width: `${displayDims.width}px`,
                  height: `${displayDims.height}px`,
                }
              : { display: 'none' }
          }
          onPointerDown={handlePointerDown}
          onPointerMove={handlePointerMove}
          onPointerUp={handlePointerUp}
          onPointerCancel={handlePointerUp}
        />
      </div>

      {/* Bottom Status & Zoom Bar */}
      <div className="img-editor-bottombar">
        <div className="img-editor-bottom-meta">
          <span className="img-editor-meta-badge">{exportFormat.formatLabel}</span>
          {imgDims.width > 0 && (
            <span className="img-editor-meta-dims">
              {imgDims.width} × {imgDims.height}
            </span>
          )}
          {errorMsg && <span className="img-editor-status error">{errorMsg}</span>}
          {!errorMsg && statusMsg && <span className="img-editor-status ok">{statusMsg}</span>}
        </div>

        <div className="img-editor-zoom-controls">
          <button
            type="button"
            className={`img-editor-zoom-btn ${zoomMode === 'fit' ? 'active' : ''}`}
            onClick={() => setZoomMode('fit')}
            title="Fit image to viewer"
          >
            Fit
          </button>
          <button
            type="button"
            className="img-editor-zoom-pct"
            onClick={() => {
              if (zoomMode === 'fit' || effectiveZoomPct !== 100) {
                setZoomMode('custom');
                setCustomZoomPct(100);
              } else {
                setZoomMode('fit');
              }
            }}
            title="Toggle 100% actual size / Fit"
          >
            {effectiveZoomPct}%
          </button>
          <button
            type="button"
            className="img-editor-zoom-btn"
            onClick={() => adjustZoomBy(-15)}
            title="Zoom out"
            aria-label="Zoom out"
          >
            −
          </button>
          <input
            type="range"
            min={10}
            max={400}
            value={Math.max(10, Math.min(400, effectiveZoomPct))}
            onChange={(e) => {
              setZoomMode('custom');
              setCustomZoomPct(Number(e.target.value));
            }}
            className="img-editor-zoom-slider"
            aria-label="Zoom percentage"
          />
          <button
            type="button"
            className="img-editor-zoom-btn"
            onClick={() => adjustZoomBy(15)}
            title="Zoom in"
            aria-label="Zoom in"
          >
            +
          </button>
        </div>
      </div>
    </div>
  );
}
