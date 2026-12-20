// Pure normalization & signature helper for Live Antigravity CLI Execution HUD (#377).

const CHECKLIST_SYMBOL_BY_STATUS = {
  done: '✓',
  in_progress: '●',
  pending: '○',
  failed: '✗',
  skipped: '⊘',
};

const ALLOWED_CHECKLIST_STATUSES = new Set(Object.keys(CHECKLIST_SYMBOL_BY_STATUS));

export function resolveThinkingActivityModel(fleetItem) {
  if (!fleetItem || fleetItem.status !== 'THINKING') return null;
  const raw = fleetItem.thinking_activity;
  if (!raw || typeof raw !== 'object') return null;

  const toolCall = String(raw.tool_call || '').trim();
  const stepProgress = String(raw.step_progress || '').trim();
  const thoughtPreview = String(raw.thought_preview || '').trim();
  const elapsed = String(raw.elapsed || '').trim();

  const checklist = Array.isArray(raw.checklist)
    ? raw.checklist
        .map((item) => {
          if (!item || typeof item !== 'object') return null;
          const title = String(item.title || '').trim();
          if (!title) return null;
          const stRaw = String(item.status || 'pending').trim().toLowerCase();
          const status = ALLOWED_CHECKLIST_STATUSES.has(stRaw) ? stRaw : 'pending';
          return {
            status,
            symbol: CHECKLIST_SYMBOL_BY_STATUS[status] || '○',
            title,
          };
        })
        .filter(Boolean)
    : [];

  if (!toolCall && !stepProgress && !thoughtPreview && !elapsed && checklist.length === 0) {
    return null;
  }

  const checklistSig = checklist.map((c) => `${c.status}:${c.title}`).join('|');
  const signature = `${toolCall}@@${stepProgress}@@${thoughtPreview}@@${elapsed}@@${checklistSig}`;

  return {
    toolCall,
    stepProgress,
    thoughtPreview,
    elapsed,
    checklist,
    signature,
  };
}


export function resolveBackgroundTasksModel(fleetItem) {
  if (!fleetItem || fleetItem.status === 'THINKING') return null;
  const rawList = Array.isArray(fleetItem.background_tasks) ? fleetItem.background_tasks : [];
  const tasks = rawList
    .map((task) => {
      if (!task || typeof task !== 'object') return null;
      const label = String(task.label || '').trim();
      if (!label) return null;
      return {
        startedAt: String(task.started_at || '').trim(),
        label,
      };
    })
    .filter(Boolean);

  if (tasks.length === 0) return null;
  const signature = tasks.map((t) => `${t.startedAt}:${t.label}`).join('|');
  return {
    count: tasks.length,
    tasks,
    signature,
  };
}
