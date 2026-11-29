export const MAX_RECENTLY_CLOSED_TABS = 10;

export function pushRecentlyClosedTab(stack = [], closedTab = null) {
  const url = String(closedTab?.url || '').trim();
  if (!url || url === 'about:blank') {
    return Array.isArray(stack) ? stack : [];
  }
  const entry = {
    url,
    title: String(closedTab?.title || url).trim().slice(0, 80),
    closedAt: Date.now(),
  };
  const filtered = (Array.isArray(stack) ? stack : []).filter((item) => item?.url !== url);
  return [entry, ...filtered].slice(0, MAX_RECENTLY_CLOSED_TABS);
}

export function popRecentlyClosedTab(stack = []) {
  const arr = Array.isArray(stack) ? stack : [];
  if (arr.length === 0) {
    return { reopened: null, nextStack: [] };
  }
  return {
    reopened: arr[0],
    nextStack: arr.slice(1),
  };
}

export function isReopenClosedTabShortcut(event = {}) {
  const mod = Boolean(event.ctrlKey || event.metaKey);
  return (
    mod &&
    Boolean(event.shiftKey) &&
    !event.altKey &&
    String(event.key || '').toLowerCase() === 't'
  );
}
