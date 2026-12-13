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
