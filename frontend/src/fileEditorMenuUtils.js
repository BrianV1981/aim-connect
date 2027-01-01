export function getEditorSelectionSnapshot(editor) {
  if (!editor) {
    return { text: '', charCount: 0, lineCount: 0, hasSelection: false, line: 1, col: 1 };
  }
  const pos = typeof editor.getPosition === 'function' ? editor.getPosition() : null;
  const line = pos?.lineNumber || 1;
  const col = pos?.column || 1;
  const model = typeof editor.getModel === 'function' ? editor.getModel() : null;
  const sel = typeof editor.getSelection === 'function' ? editor.getSelection() : null;
  if (!model || !sel || (typeof sel.isEmpty === 'function' && sel.isEmpty())) {
    return { text: '', charCount: 0, lineCount: 0, hasSelection: false, line, col };
  }
  const text = typeof model.getValueInRange === 'function' ? String(model.getValueInRange(sel) || '') : '';
  const lineCount = text ? text.split('\n').length : 0;
  return {
    text,
    charCount: text.length,
    lineCount,
    hasSelection: text.length > 0,
    line,
    col,
  };
}

export function formatCursorStatus(cursor = {}) {
  const line = cursor.line || 1;
  const col = cursor.col || 1;
  const base = `Ln ${line}, Col ${col}`;
  const chars = cursor.charCount || 0;
  const lines = cursor.lineCount || 0;
  if (chars <= 0) return base;
  if (lines > 1) return `${base} (${lines} lines, ${chars} selected)`;
  return `${base} (${chars} selected)`;
}

export function resolveModeSwitchPlan({ targetMode, isSelectMode }) {
  const nextMdViewMode = targetMode === 'preview' ? 'preview' : 'code';
  return {
    exitSelectMode: Boolean(isSelectMode),
    nextMdViewMode,
    openDiff: targetMode === 'diff',
  };
}

export function shouldConfirmCloseDirtyTab(tab) {
  return Boolean(tab && tab.type === 'file' && tab.content !== tab.savedContent);
}

export function buildEditorContextMenuSections({
  surface = 'monaco',
  hasSelection = false,
  canEdit = true,
  canSave = false,
  canAttachToChat = false,
  isDirty = false,
} = {}) {
  const sections = [];

  if (surface === 'monaco' && canEdit) {
    sections.push([
      { id: 'cut', label: 'Cut', shortcut: 'Ctrl+X', disabled: !hasSelection },
      { id: 'copy', label: hasSelection ? 'Copy' : 'Copy Line', shortcut: 'Ctrl+C', disabled: false },
      { id: 'paste', label: 'Paste', shortcut: 'Ctrl+V', disabled: false },
      { id: 'selectAll', label: 'Select All', shortcut: 'Ctrl+A', disabled: false },
    ]);
  } else {
    sections.push([
      { id: 'copy', label: hasSelection ? 'Copy Selection' : 'Copy All', shortcut: 'Ctrl+C', disabled: false },
      { id: 'selectAll', label: 'Select All', shortcut: 'Ctrl+A', disabled: false },
    ]);
  }

  if (canAttachToChat) {
    const chatItems = [{ id: 'attachFile', label: 'Add File to Chat', shortcut: '@file', disabled: false }];
    if (hasSelection) {
      chatItems.push({ id: 'copyWithPath', label: 'Copy Selection + Path', shortcut: '', disabled: false });
    }
    sections.push(chatItems);
  }

  if (surface === 'monaco' && canEdit) {
    sections.push([
      { id: 'find', label: 'Find', shortcut: 'Ctrl+F', disabled: false },
      { id: 'replace', label: 'Replace', shortcut: 'Ctrl+H', disabled: false },
      { id: 'changeAll', label: 'Change All Occurrences', shortcut: 'Ctrl+F2', disabled: !hasSelection },
      { id: 'gotoLine', label: 'Go to Line...', shortcut: 'Ctrl+G', disabled: false },
      { id: 'format', label: 'Format Document', shortcut: 'Shift+Alt+F', disabled: false },
    ]);
    sections.push([
      { id: 'undo', label: 'Undo', shortcut: 'Ctrl+Z', disabled: false },
      { id: 'redo', label: 'Redo', shortcut: 'Ctrl+Y', disabled: false },
    ]);
  }

  const fileItems = [];
  if (surface === 'select') {
    fileItems.push({ id: 'exitSelectMode', label: 'Return to Editor', shortcut: 'Esc', disabled: false });
  }
  if (canSave) {
    fileItems.push({ id: 'save', label: isDirty ? 'Save ●' : 'Save', shortcut: 'Ctrl+S', disabled: false });
  }
  fileItems.push({ id: 'revealExplorer', label: 'Reveal in File Explorer', shortcut: '', disabled: false });
  fileItems.push({ id: 'copyPath', label: 'Copy File Path', shortcut: '', disabled: false });
  if (surface === 'monaco') {
    fileItems.push({ id: 'commandPalette', label: 'Command Palette...', shortcut: 'F1', disabled: false });
  }
  sections.push(fileItems);

  return sections;
}
