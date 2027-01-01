export function isTabDirty(tab) {
  return Boolean(tab && tab.type === 'file' && tab.content !== tab.savedContent);
}

export function shouldShowFileSaveButton(tab, isMarkdown = false, mdViewMode = 'preview') {
  if (!tab || tab.type !== 'file') return false;
  if (!isMarkdown) return true;
  return mdViewMode === 'code' || isTabDirty(tab);
}

export function isFileSaveShortcut(event) {
  if (!event) return false;
  const key = String(event.key || '').toLowerCase();
  return Boolean((event.ctrlKey || event.metaKey) && !event.altKey && key === 's');
}

export function formatSaveButtonLabel(saveBadge, dirty, compact = false) {
  if (saveBadge) return saveBadge;
  if (dirty) return compact ? '● SAVE' : '● SAVE (Ctrl+S)';
  return compact ? 'SAVE' : 'SAVE (Ctrl+S)';
}
