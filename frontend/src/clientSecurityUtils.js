// Client security, focus-routing, storage resilience, and WebSocket handshake guards (#351 / CONN-EGM-006).

export function safeJsonParse(raw, fallback) {
  if (raw === null || raw === undefined || raw === '') return fallback;
  try {
    const parsed = JSON.parse(raw);
    return parsed === null || parsed === undefined ? fallback : parsed;
  } catch {
    return fallback;
  }
}

export function loadMacroLibraryFromStorage(storage, defaultLibrary = []) {
  if (!storage || typeof storage.getItem !== 'function') {
    return [...defaultLibrary];
  }
  const saved = storage.getItem('aim-macro-library');
  if (saved) {
    const parsed = safeJsonParse(saved, null);
    if (Array.isArray(parsed)) {
      let next = parsed.filter((item) => item && typeof item === 'object');
      const missingDefaults = defaultLibrary.filter(
        (def) => def.id.startsWith('pre-') && !next.some((m) => m.id === def.id)
      );
      if (missingDefaults.length > 0) {
        next = [...missingDefaults, ...next];
        try {
          storage.setItem?.('aim-macro-library', JSON.stringify(next));
        } catch {}
      }
      return next;
    }
  }

  const oldSaved = storage.getItem('aim-macros');
  if (oldSaved) {
    const oldParsed = safeJsonParse(oldSaved, null);
    if (Array.isArray(oldParsed)) {
      const migrated = oldParsed
        .filter((m) => m && typeof m === 'object' && m.label && m.cmd)
        .map((m, i) => ({
          id: `old-${i}`,
          label: m.label,
          cmd: m.cmd,
          isPinned: true,
        }));
      return [...defaultLibrary, ...migrated];
    }
  }
  return [...defaultLibrary];
}

export function parseMacroImportText(rawText) {
  try {
    const data = JSON.parse(String(rawText ?? ''));
    const macros = Array.isArray(data) ? data : data?.macros;
    if (!Array.isArray(macros)) {
      return { ok: false, error: 'Invalid macro file: expected an array of macros.', macros: [] };
    }
    const validMacros = macros.filter((m) => m && typeof m === 'object' && m.label && m.cmd);
    return { ok: true, error: '', macros: validMacros };
  } catch (err) {
    return { ok: false, error: `Failed to parse macro file: ${err?.message || 'Invalid JSON'}`, macros: [] };
  }
}

export function applyMacroImport(existingLibrary = [], importedMacros = [], mode = 'cancel') {
  if ((mode !== 'merge' && mode !== 'replace') || !Array.isArray(importedMacros)) {
    return { mutated: false, macros: existingLibrary };
  }
  if (mode === 'replace') {
    const replaced = importedMacros.map((m) => ({
      ...m,
      id: m.id || `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    }));
    return { mutated: true, macros: replaced };
  }
  const merged = [...existingLibrary];
  importedMacros.forEach((m) => {
    if (!merged.some((e) => e.label === m.label)) {
      merged.push({
        ...m,
        id: m.id || `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
      });
    }
  });
  return { mutated: true, macros: merged };
}

export function shouldRouteVirtualKeyToEditor(showFiles, editorInstance) {
  if (!showFiles || !editorInstance) return false;
  if (typeof editorInstance.hasTextFocus === 'function') {
    return Boolean(editorInstance.hasTextFocus());
  }
  return false;
}

const AUTH_BOOTSTRAP_PATHS = new Set(['/api/auth', '/api/logout']);

export function isSameOriginApiUrl(rawUrl, originStr) {
  if (!rawUrl || !originStr) return { isSameOriginApi: false, isAuthBootstrap: false };
  try {
    const parsed = new URL(String(rawUrl), originStr);
    const sameOrigin = parsed.origin === originStr;
    const isApi = parsed.pathname === '/api' || parsed.pathname.startsWith('/api/');
    if (!sameOrigin || !isApi) {
      return { isSameOriginApi: false, isAuthBootstrap: false };
    }
    const isAuthBootstrap =
      AUTH_BOOTSTRAP_PATHS.has(parsed.pathname) ||
      parsed.pathname.startsWith('/api/webauthn/authenticate');
    return { isSameOriginApi: true, isAuthBootstrap };
  } catch {
    return { isSameOriginApi: false, isAuthBootstrap: false };
  }
}

export function createApiFetchInterceptor({
  originalFetch,
  getOrigin,
  getToken,
  onSessionExpired,
}) {
  return async (resource, config = {}) => {
    const originStr = typeof getOrigin === 'function' ? getOrigin() : '';
    const rawUrl =
      typeof resource === 'string' || resource instanceof URL
        ? String(resource)
        : resource?.url || '';
    const { isSameOriginApi, isAuthBootstrap } = isSameOriginApiUrl(rawUrl, originStr);
    const currentToken = typeof getToken === 'function' ? getToken() : null;
    const sentToken = isSameOriginApi && !isAuthBootstrap && currentToken ? currentToken : null;

    let nextConfig = config;
    if (sentToken) {
      const mergedHeaders =
        typeof Request !== 'undefined' && resource instanceof Request
          ? new Headers(resource.headers)
          : new Headers();
      if (config && config.headers) {
        const extra = new Headers(config.headers);
        extra.forEach((value, key) => {
          mergedHeaders.set(key, value);
        });
      }
      mergedHeaders.set('x-api-token', sentToken);
      nextConfig = {
        ...config,
        headers: mergedHeaders,
      };
    }

    const res = await originalFetch(resource, nextConfig);
    if (
      isSameOriginApi &&
      res &&
      res.status === 401 &&
      sentToken &&
      typeof getToken === 'function' &&
      getToken() === sentToken
    ) {
      onSessionExpired?.('Session expired — please sign in again');
    }
    return res;
  };
}

function disposeSocketSafe(sock) {
  if (!sock) return;
  try {
    if (typeof sock._dispose === 'function') {
      sock._dispose();
    } else if (typeof sock.close === 'function') {
      sock.close();
    }
  } catch {}
}

export function createWsConnectionCoordinator({
  setTimer = (fn, ms) => setTimeout(fn, ms),
  clearTimer = (id) => clearTimeout(id),
} = {}) {
  let pendingSocket = null;
  let activeSocket = null;
  let reconnectTimerId = null;

  const clearScheduledReconnect = () => {
    if (reconnectTimerId !== null) {
      clearTimer(reconnectTimerId);
      reconnectTimerId = null;
    }
  };

  return {
    beginHandshake(socket) {
      clearScheduledReconnect();
      if (pendingSocket && pendingSocket !== socket) {
        disposeSocketSafe(pendingSocket);
        pendingSocket = null;
      }
      if (activeSocket && activeSocket !== socket) {
        disposeSocketSafe(activeSocket);
        activeSocket = null;
      }
      pendingSocket = socket;
    },
    promoteActive(socket) {
      if (pendingSocket === socket) {
        pendingSocket = null;
      }
      if (activeSocket && activeSocket !== socket) {
        disposeSocketSafe(activeSocket);
      }
      activeSocket = socket;
    },
    releaseSocket(socket) {
      if (pendingSocket === socket) pendingSocket = null;
      if (activeSocket === socket) activeSocket = null;
    },
    scheduleReconnect(callback, delayMs) {
      clearScheduledReconnect();
      reconnectTimerId = setTimer(() => {
        reconnectTimerId = null;
        callback();
      }, delayMs);
      return reconnectTimerId;
    },
    clearScheduledReconnect,
    disposeAll() {
      clearScheduledReconnect();
      const p = pendingSocket;
      const a = activeSocket;
      pendingSocket = null;
      activeSocket = null;
      if (p) disposeSocketSafe(p);
      if (a && a !== p) disposeSocketSafe(a);
    },
  };
}
