// Async session-switch request gates, Blob URL eviction cleanup, and /ws/browser backoff (#357 / CONN-EGM-013).

export function createAsyncRequestGate() {
  const slots = new Map();

  return {
    begin(slot, sessionName = '') {
      const prev = slots.get(slot);
      if (prev?.controller) {
        try {
          prev.controller.abort();
        } catch {}
      }
      const nextSeq = (prev?.seq || 0) + 1;
      const controller = new AbortController();
      slots.set(slot, {
        seq: nextSeq,
        session: String(sessionName || ''),
        controller,
      });
      return {
        seq: nextSeq,
        session: String(sessionName || ''),
        signal: controller.signal,
      };
    },

    isCurrent(slot, seq, currentSession = '') {
      const active = slots.get(slot);
      if (!active) return false;
      if (active.seq !== seq) return false;
      if (active.controller.signal.aborted) return false;
      if (active.session !== String(currentSession || '')) return false;
      return true;
    },

    abortAll() {
      slots.forEach((entry) => {
        if (entry?.controller) {
          try {
            entry.controller.abort();
          } catch {}
        }
      });
      slots.clear();
    },
  };
}

function revokeUrlSafe(url, revokeFn, trackedSet) {
  if (!url) return;
  try {
    revokeFn(url);
  } catch {}
  if (trackedSet && typeof trackedSet.delete === 'function') {
    trackedSet.delete(url);
  }
}

export function appendTabWithLimitAndRevoke(
  prevTabs = [],
  newTab,
  maxTabs = 20,
  revokeFn = (u) => {
    if (typeof URL !== 'undefined' && typeof URL.revokeObjectURL === 'function') {
      URL.revokeObjectURL(u);
    }
  },
  trackedBlobUrls = null
) {
  const list = Array.isArray(prevTabs) ? prevTabs : [];
  if (!newTab || !newTab.id) return list;

  const existingIdx = list.findIndex((t) => t.id === newTab.id);
  if (existingIdx >= 0) {
    const prevMatch = list[existingIdx];
    if (prevMatch?.blobUrl && prevMatch.blobUrl !== newTab.blobUrl) {
      revokeUrlSafe(prevMatch.blobUrl, revokeFn, trackedBlobUrls);
    }
    const copy = [...list];
    const mergedTab =
      newTab.pinned === undefined && prevMatch?.pinned
        ? { ...newTab, pinned: true }
        : newTab;
    copy[existingIdx] = mergedTab;
    return copy;
  }

  const next = [...list, newTab];
  if (next.length <= maxTabs) {
    return next;
  }
  // Never evict pinned tabs when enforcing MAX_TABS; evict oldest unpinned tabs first (#419)
  let evictRemaining = next.length - maxTabs;
  const kept = [];
  for (const item of next) {
    if (evictRemaining > 0 && !item?.pinned) {
      if (item?.blobUrl) {
        revokeUrlSafe(item.blobUrl, revokeFn, trackedBlobUrls);
      }
      evictRemaining -= 1;
      continue;
    }
    kept.push(item);
  }
  if (evictRemaining > 0) {
    for (let i = 0; i < evictRemaining; i += 1) {
      if (kept[i]?.blobUrl) {
        revokeUrlSafe(kept[i].blobUrl, revokeFn, trackedBlobUrls);
      }
    }
    return kept.slice(evictRemaining);
  }
  return kept;
}

export function computeBrowserWsReconnectDelay(
  attempt,
  { baseMs = 1000, maxMs = 16000, maxAttempts = 8 } = {}
) {
  const n = Number(attempt) || 0;
  if (n <= 0 || n > maxAttempts) return null;
  const raw = baseMs * Math.pow(2, n - 1);
  return Math.min(maxMs, raw);
}
