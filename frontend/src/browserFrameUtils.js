// Screencast frame URL/base64 resolution and Operator tab control helpers (#382).

const EXPLICIT_FRAME_URL_RE = /^(?:data:|blob:|https?:\/\/|\.\/|\.\.\/)/i;
const ROOT_RELATIVE_IMAGE_URL_RE =
  /^\/(?!9j\/)[^\s]+\.(?:webp|png|jpe?g|gif|svg|avif)(?:[?#][^\s]*)?$/i;

/**
 * Convert a `/ws/browser` frame `data` payload into a valid `Image.src`.
 *
 * Every JPEG header (`0xFF 0xD8 0xFF`) base64-encodes to `/9j/...`. Treating
 * arbitrary leading-slash strings as relative URLs breaks all real CDP JPEG
 * screencast frames; only root-relative paths with an explicit image extension
 * (e.g. `/screens/demo.webp`) are treated as URLs.
 */
export function resolveScreencastFrameSrc(rawData) {
  const trimmed = String(rawData ?? '').trim();
  if (!trimmed) return '';
  if (EXPLICIT_FRAME_URL_RE.test(trimmed) || ROOT_RELATIVE_IMAGE_URL_RE.test(trimmed)) {
    return trimmed;
  }
  if (trimmed.startsWith('iVBORw0KGgo')) {
    return `data:image/png;base64,${trimmed}`;
  }
  if (trimmed.startsWith('UklGR')) {
    return `data:image/webp;base64,${trimmed}`;
  }
  return `data:image/jpeg;base64,${trimmed}`;
}

/**
 * Enable interactive mouse/keyboard/scroll control automatically on unleased
 * Operator tabs while preserving Watch-Only safety on agent-leased tabs (#382).
 */
export function shouldAutoEnableOperatorControl(tab) {
  return !tab?.lease;
}

const BLANK_BROWSER_TAB_URLS = new Set([
  '',
  'about:blank',
  'chrome://newtab',
  'chrome://newtab/',
  'chrome://new-tab-page',
  'chrome://new-tab-page/',
  'edge://newtab',
  'edge://newtab/',
]);

/**
 * Return true when a CDP tab is sitting on an empty placeholder URL (`about:blank`)
 * rather than an actual loaded webpage (#384).
 */
export function isBlankBrowserTabUrl(rawUrl) {
  const norm = String(rawUrl ?? '').trim().toLowerCase();
  return BLANK_BROWSER_TAB_URLS.has(norm);
}

/**
 * Build a plain-English status descriptor for `about:blank` canvases so parked
 * or newly opened blank tabs never masquerade as broken white screencast views (#384).
 */
export function describeBlankBrowserTabState(tab, agentInfo = null) {
  if (!tab || !isBlankBrowserTabUrl(tab.url)) return null;
  const lease = String(tab.lease ?? '').trim();
  if (lease) {
    const owner = String(agentInfo?.agentKey || tab.session || tab.actor || lease).trim();
    return {
      isBlank: true,
      isLeased: true,
      title: 'PARKED ON about:blank',
      detail: `Leased by ${owner} (${lease}) — no page loaded. Release & close this tab to free browser RAM.`,
    };
  }
  return {
    isBlank: true,
    isLeased: false,
    title: 'NEW BLANK TAB // about:blank',
    detail: 'Enter a URL above or pick a ★ Favorite to navigate.',
  };
}


/**
 * Clamp a Co-Pilot Browser floating context menu safely inside the canvas container (#395).
 */
export function clampContextMenuPosition(
  localX,
  localY,
  containerWidth,
  containerHeight,
  menuWidth = 220,
  menuHeight = 250
) {
  const pad = 8;
  const maxLeft = Math.max(pad, (Number(containerWidth) || 0) - menuWidth - pad);
  const maxTop = Math.max(pad, (Number(containerHeight) || 0) - menuHeight - pad);
  const left = Math.round(Math.max(pad, Math.min(maxLeft, Number(localX) || 0)));
  const top = Math.round(Math.max(pad, Math.min(maxTop, Number(localY) || 0)));
  return { left, top };
}

/**
 * Determine whether a document-level `paste` event should forward to the active Co-Pilot Browser
 * canvas without hijacking local <input>, <textarea>, <select>, or [contenteditable] controls (#395).
 */
export function shouldHandleDocumentPaste({
  isOpen = false,
  controlMode = false,
  daemonRunning = false,
  activeTagName = '',
  activeContentEditable = false,
  isInsideBrowserStage = false,
} = {}) {
  if (!isOpen || !controlMode || !daemonRunning) return false;
  if (activeContentEditable) return false;
  const tag = String(activeTagName || '').toUpperCase();
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') {
    return false;
  }
  return Boolean(isInsideBrowserStage || tag === 'CANVAS');
}

/**
 * Prevent double-pasting when Ctrl+V triggers both a native DOM `paste` event and a clipboard fallback (#395).
 */
export function shouldReadClipboardFallback(lastPasteTimestampMs, nowMs, windowMs = 120) {
  const lastTs = Number(lastPasteTimestampMs) || 0;
  const curTs = Number(nowMs) || 0;
  return curTs - lastTs > windowMs;
}

/**
 * Format a CDP download_event payload into a concise UI notification descriptor (#398).
 */
export function describeDownloadEvent(ev) {
  if (!ev || typeof ev !== 'object') return null;
  const state = String(ev.state || 'inProgress');
  const filename = String(ev.filename || 'download').trim() || 'download';
  const received = Number(ev.received_bytes) || 0;
  const total = Number(ev.total_bytes) || 0;
  const interruptReason = String(ev.interrupt_reason || '').trim();

  if (state === 'completed') {
    return {
      kind: 'completed',
      filename,
      interruptReason: '',
      message: `Downloaded ${filename} — saved in Browser Downloads`,
    };
  }
  if (state === 'canceled') {
    const detail = interruptReason ? ` (${interruptReason})` : '';
    return {
      kind: 'error',
      filename,
      interruptReason,
      message: `Download failed${detail}: ${filename}`,
    };
  }
  const pct = total > 0 ? ` (${Math.min(100, Math.round((received / total) * 100))}%)` : '';
  return {
    kind: 'progress',
    filename,
    interruptReason: '',
    message: `Downloading ${filename}${pct}...`,
  };
}

/**
 * Build quick download-folder preset options from `/api/browser/settings` (#399).
 */
export function resolveDownloadDirPresets(settings) {
  if (!settings || typeof settings !== 'object') return [];
  const homeDl = String(settings.home_downloads_dir || '').trim();
  const defDl = String(settings.default_download_dir || '').trim();
  const seen = new Set();
  const presets = [];
  if (homeDl) {
    seen.add(homeDl);
    presets.push({ id: 'root', label: 'Downloads Root', path: homeDl });
  }
  if (defDl && !seen.has(defDl)) {
    seen.add(defDl);
    presets.push({ id: 'default', label: 'Default (aim-browser)', path: defDl });
  }
  return presets;
}
