export function buildFileUri(linuxPath) {
  const clean = String(linuxPath || '').trim();
  if (!clean) return '';
  return `file://${encodeURI(clean)}`;
}

export function extractLocalPathFromBrowserUrl(rawUrl) {
  const trimmed = String(rawUrl || '').trim();
  if (!trimmed) return '';
  if (trimmed.toLowerCase().startsWith('file://')) {
    try {
      const parsed = new URL(trimmed);
      if (parsed.protocol !== 'file:') return '';
      let pathname = decodeURIComponent(parsed.pathname || '');
      if (/^\/[A-Za-z]:\//.test(pathname)) {
        pathname = pathname.slice(1);
      }
      return pathname;
    } catch {
      return '';
    }
  }
  try {
    const parsed = new URL(trimmed, 'http://localhost');
    if (parsed.pathname === '/api/file/view' || parsed.pathname === '/api/file/raw') {
      return parsed.searchParams.get('path') || '';
    }
  } catch {
    return '';
  }
  return '';
}

export function isFilePreviewUrl(rawUrl) {
  return Boolean(extractLocalPathFromBrowserUrl(rawUrl));
}

export function clampFloatingMenuPosition(
  x,
  y,
  containerWidth = 600,
  containerHeight = 420,
  menuWidth = 232,
  menuHeight = 320,
  margin = 8
) {
  const maxLeft = Math.max(margin, containerWidth - menuWidth - margin);
  const maxTop = Math.max(margin, containerHeight - menuHeight - margin);
  return {
    left: Math.max(margin, Math.min(maxLeft, Math.round(x))),
    top: Math.max(margin, Math.min(maxTop, Math.round(y))),
  };
}

export function dedupeStagedAttachment(existingList, nextAttachment) {
  const list = Array.isArray(existingList) ? existingList : [];
  if (!nextAttachment?.path) return list;
  if (list.some((item) => item?.path === nextAttachment.path)) {
    return list;
  }
  return [...list, nextAttachment];
}

export function parseDraggedAimFile(dataTransfer) {
  if (!dataTransfer || typeof dataTransfer.getData !== 'function') return null;
  try {
    const rawJson = dataTransfer.getData('application/x-aim-file');
    if (rawJson) {
      const parsed = JSON.parse(rawJson);
      if (parsed && typeof parsed.path === 'string' && parsed.path.trim()) {
        return {
          path: parsed.path.trim(),
          name: String(parsed.name || parsed.path.split('/').pop() || 'file'),
          isDir: Boolean(parsed.isDir),
        };
      }
    }
  } catch {
    // Fallback to text/plain below
  }
  try {
    const plain = String(dataTransfer.getData('text/plain') || '').trim();
    if (plain.startsWith('/')) {
      return {
        path: plain,
        name: plain.split('/').filter(Boolean).pop() || '/',
        isDir: false,
      };
    }
  } catch {
    return null;
  }
  return null;
}

export async function mintFileViewUrl(targetPath) {
  const res = await fetch('/api/file/view-ticket', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ path: targetPath }),
  });
  const data = await res.json();
  if (!res.ok || !data?.view_url) {
    throw new Error(data?.error || data?.detail || 'Failed to mint file view link');
  }
  return data;
}

export async function mintAndOpenInLocalBrowser(targetPath) {
  const data = await mintFileViewUrl(targetPath);
  if (typeof window !== 'undefined') {
    window.open(data.view_url, '_blank', 'noopener,noreferrer');
  }
  return data;
}

export async function revealFileOnHostPc(targetPath) {
  const res = await fetch('/api/file/reveal', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ path: targetPath }),
  });
  const data = await res.json();
  if (!res.ok) {
    throw new Error(data?.error || data?.detail || 'Reveal failed');
  }
  return data;
}

export async function downloadWorkspacePath(targetPath, filenameHint = '') {
  const res = await fetch(`/api/file/download?path=${encodeURIComponent(targetPath)}`);
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err?.error || `HTTP ${res.status}`);
  }
  const blob = await res.blob();
  const objUrl = URL.createObjectURL(blob);
  try {
    const a = document.createElement('a');
    a.href = objUrl;
    a.download = filenameHint || targetPath.split('/').pop() || 'download';
    document.body.appendChild(a);
    a.click();
    a.remove();
  } finally {
    setTimeout(() => URL.revokeObjectURL(objUrl), 1000);
  }
}

export function preventMiddleClickAutoscroll(event) {
  if (event?.button === 1) {
    event.preventDefault?.();
    return true;
  }
  return false;
}

export function handleTabAuxClose(event, onClose) {
  if (!event || event.button !== 1) return false;
  event.preventDefault?.();
  event.stopPropagation?.();
  onClose?.(event);
  return true;
}
