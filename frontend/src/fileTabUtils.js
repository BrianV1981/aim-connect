// Browser-style FileExplorer Tab Pinning — Lock Left, Protect From Close, & Unpin (#419)

import { DOCS_READER_TAB_ID } from './docsReaderHistory.js';

export function orderFileTabs(tabs = []) {
  const list = Array.isArray(tabs) ? tabs : [];
  const pinned = [];
  const regular = [];
  for (const tab of list) {
    if (!tab) continue;
    if (tab.pinned) pinned.push(tab);
    else regular.push(tab);
  }
  return [...pinned, ...regular];
}

export function canCloseFileTab(tab) {
  return Boolean(tab && !tab.pinned);
}

export function togglePinFileTab(tabs = [], tabId, currentActiveTabId = '') {
  const list = Array.isArray(tabs) ? tabs : [];
  const target = list.find((t) => t?.id === tabId);
  if (!target) {
    return { tabs: list, activeTabId: currentActiveTabId, pinned: false };
  }

  const nextPinned = !Boolean(target.pinned);

  // Pinning the shared Docs Reader tab detaches it into a dedicated pinned file tab
  if (nextPinned && target.id === DOCS_READER_TAB_ID && target.path) {
    const dedicatedId = `file:${target.path}`;
    const withoutDup = list.filter((t) => t.id !== dedicatedId && t.id !== DOCS_READER_TAB_ID);
    const promoted = {
      ...target,
      id: dedicatedId,
      isDocsReader: false,
      pinned: true,
    };
    const pinnedGroup = withoutDup.filter((t) => t.pinned);
    const regularGroup = withoutDup.filter((t) => !t.pinned);
    return {
      tabs: [...pinnedGroup, promoted, ...regularGroup],
      activeTabId: currentActiveTabId === DOCS_READER_TAB_ID ? dedicatedId : currentActiveTabId,
      pinned: true,
    };
  }

  const others = list.filter((t) => t.id !== tabId);
  const pinnedGroup = others.filter((t) => t.pinned);
  const regularGroup = others.filter((t) => !t.pinned);
  const updated = { ...target, pinned: nextPinned };

  const ordered = nextPinned
    ? [...pinnedGroup, updated, ...regularGroup]
    : [...pinnedGroup, updated, ...regularGroup];

  return {
    tabs: ordered,
    activeTabId: currentActiveTabId,
    pinned: nextPinned,
  };
}

export function closeFileTab(tabs = [], tabId, currentActiveTabId = '') {
  const list = Array.isArray(tabs) ? tabs : [];
  const target = list.find((t) => t?.id === tabId);
  if (!target || target.pinned) {
    return { tabs: list, activeTabId: currentActiveTabId, closedTab: null };
  }
  const idx = list.findIndex((t) => t?.id === tabId);
  const next = list.filter((t) => t.id !== tabId);
  let nextActive = currentActiveTabId;
  if (currentActiveTabId === tabId) {
    if (next.length === 0) {
      nextActive = '';
    } else {
      const fallbackIdx = Math.min(idx, next.length - 1);
      nextActive = next[fallbackIdx].id;
    }
  }
  return { tabs: next, activeTabId: nextActive, closedTab: target };
}
