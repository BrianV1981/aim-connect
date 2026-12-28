// Per-tab Speaker (Mute / Unmute), Pinning & Tab Context Menu helpers for Co-Pilot Browser (#423, #424)

export function toggleTabMutedInList(tabs = [], targetId, nextMuted) {
  const list = Array.isArray(tabs) ? tabs : [];
  if (!targetId) return list;
  return list.map((t) =>
    t?.id === targetId
      ? {
          ...t,
          muted: nextMuted === undefined ? !Boolean(t.muted) : Boolean(nextMuted),
        }
      : t
  );
}

export function resolveTabSpeakerUi(tab, tabLabel = 'tab') {
  const muted = Boolean(tab?.muted);
  return {
    muted,
    icon: muted ? 'volumeOff' : 'volume',
    ariaLabel: muted ? `Unmute ${tabLabel}` : `Mute ${tabLabel}`,
    title: muted ? 'Tab muted — click to unmute audio' : 'Click to mute tab audio',
  };
}

export function orderBrowserTabs(tabs = []) {
  const list = Array.isArray(tabs) ? tabs : [];
  const pinned = [];
  const normal = [];
  for (const t of list) {
    if (t?.pinned) pinned.push(t);
    else normal.push(t);
  }
  return [...pinned, ...normal];
}

export function toggleTabPinnedInList(tabs = [], targetId, nextPinned) {
  const list = Array.isArray(tabs) ? tabs : [];
  if (!targetId) return orderBrowserTabs(list);
  const updated = list.map((t) =>
    t?.id === targetId
      ? {
          ...t,
          pinned: nextPinned === undefined ? !Boolean(t.pinned) : Boolean(nextPinned),
        }
      : t
  );
  return orderBrowserTabs(updated);
}

export function getOtherClosableTabIds(tabs = [], targetId) {
  const list = Array.isArray(tabs) ? tabs : [];
  return list.filter((t) => t?.id && t.id !== targetId && !t.pinned).map((t) => t.id);
}

export function getRightClosableTabIds(tabs = [], targetId) {
  const list = Array.isArray(tabs) ? tabs : [];
  const idx = list.findIndex((t) => t?.id === targetId);
  if (idx < 0) return [];
  return list
    .slice(idx + 1)
    .filter((t) => t?.id && !t.pinned)
    .map((t) => t.id);
}

export function getOtherMutableTabIds(tabs = [], targetId) {
  const list = Array.isArray(tabs) ? tabs : [];
  return list.filter((t) => t?.id && t.id !== targetId && !t.muted).map((t) => t.id);
}

export function resolveNewTabUrl(browserSettings, overrideUrl = '') {
  const explicit = String(overrideUrl || '').trim();
  if (explicit) return explicit;
  const configured = String(browserSettings?.default_new_tab_url || '').trim();
  return configured || 'about:blank';
}
