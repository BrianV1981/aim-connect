export const FILE_DISK_POLL_MS = 2500;

export function isTabDirty(tab) {
  return Boolean(
    tab &&
      tab.type === 'file' &&
      tab.content !== undefined &&
      tab.savedContent !== undefined &&
      tab.content !== tab.savedContent
  );
}

export function isSyncableFileTab(tab) {
  if (!tab || !tab.path || tab.lazyPending) return false;
  return (
    tab.type === 'file' ||
    tab.type === 'image' ||
    tab.type === 'audio' ||
    tab.type === 'video' ||
    tab.type === 'binary'
  );
}

export function hasDiskStatChanged(tab, stat) {
  if (!tab || !stat || typeof stat.mtime !== 'number' || !Number.isFinite(stat.mtime)) {
    return false;
  }
  const hasMtime = typeof tab.mtime === 'number' && Number.isFinite(tab.mtime);
  const hasSize =
    typeof stat.size_bytes === 'number' &&
    Number.isFinite(stat.size_bytes) &&
    typeof tab.sizeBytes === 'number' &&
    Number.isFinite(tab.sizeBytes);

  if (hasMtime && Math.abs(stat.mtime - tab.mtime) > 1e-6) {
    return true;
  }
  if (hasSize && stat.size_bytes !== tab.sizeBytes) {
    return true;
  }
  if (!hasMtime && tab.type === 'file') {
    return true;
  }
  return false;
}

export function decideDiskSyncAction(tab, stat) {
  if (!isSyncableFileTab(tab) || !hasDiskStatChanged(tab, stat)) {
    return 'noop';
  }
  return isTabDirty(tab) ? 'conflict' : 'reload';
}
