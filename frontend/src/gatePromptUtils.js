export function resolveGateBannerModel(fleetItem) {
  if (!fleetItem || fleetItem.status !== 'WAITING') {
    return null;
  }

  const browserHold = fleetItem.browser_waiting_for_human;
  if (browserHold && !fleetItem.gate_info) {
    return {
      kind: 'browser_hold',
      title: 'BROWSER 2FA / LOGIN GATE',
      question:
        browserHold.reason ||
        'Agent is waiting for human login or 2FA completion in the Co-Pilot Browser.',
      details: browserHold.url ? [browserHold.url] : [],
      optionCards: [],
      actions: [],
    };
  }

  const gate = fleetItem.gate_info || null;
  const kind = gate?.kind || 'yn_prompt';
  const rawPreview = String(fleetItem.preview || '').replace(/^GATE:\s*/i, '').trim();
  const question =
    String(gate?.question || '').trim() ||
    rawPreview ||
    'Interactive approval prompt active in terminal.';
  const details = Array.isArray(gate?.details)
    ? gate.details.map((ln) => String(ln || '').trim()).filter(Boolean)
    : [];

  if (kind === 'agy_question') {
    const multiSelect = Boolean(gate?.multi_select);
    const writeInActive = Boolean(gate?.write_in_active);
    const rawOpts = Array.isArray(gate?.options) ? gate.options : [];
    const optionCards = rawOpts.slice(0, 8).map((opt) => {
      const key = String(opt?.key || '');
      const isWriteIn = Boolean(opt?.is_write_in);
      return {
        id: `agy-opt-${key}`,
        key,
        label: String(opt?.label || '').trim(),
        // Antigravity CLI KeyChoice1..9 immediately invokes handleEnter on single-select (no trailing \r!)
        payload: key,
        selected: Boolean(opt?.selected),
        checked: Boolean(opt?.checked),
        isWriteIn,
      };
    });
    const writeInCard = optionCards.find((c) => c.isWriteIn) || null;
    const actions = [];
    if (multiSelect && !writeInActive) {
      actions.push({
        id: 'submit-multi',
        label: 'SUBMIT (ENTER)',
        payload: '\r',
        variant: 'primary',
      });
    }
    if (gate?.can_go_back && !writeInActive) {
      actions.push({
        id: 'prev-q',
        label: '← BACK',
        payload: '\x1b[D',
        variant: 'secondary',
      });
    }
    if (gate?.can_go_next && !writeInActive) {
      actions.push({
        id: 'next-q',
        label: 'NEXT →',
        payload: '\x1b[C',
        variant: 'secondary',
      });
    }
    actions.push({
      id: 'skip-q',
      label: writeInActive ? 'BACK (ESC)' : 'SKIP (ESC)',
      payload: '\x1b',
      variant: 'danger',
    });

    const baseTitle = String(gate?.title || 'AGENT QUESTION').trim().toUpperCase();
    const title = multiSelect ? `${baseTitle} · MULTI-SELECT` : baseTitle;

    return {
      kind,
      title,
      question,
      details,
      multiSelect,
      writeInActive,
      hasWriteIn: Boolean(writeInCard || writeInActive),
      writeInKey: writeInCard ? writeInCard.key : '',
      stepCurrent: gate?.step_current ?? null,
      stepTotal: gate?.step_total ?? null,
      optionCards,
      actions,
    };
  }

  if (kind === 'opencode_question') {
    const multiSelect = Boolean(gate?.multi_select);
    const confirmStep = Boolean(gate?.confirm_step);
    const rawOpts = Array.isArray(gate?.options) ? gate.options : [];
    const optionCards = rawOpts.slice(0, 9).map((opt) => {
      const key = String(opt?.key || '');
      return {
        id: `oc-opt-${key}`,
        key,
        label: String(opt?.label || '').trim(),
        description: String(opt?.description || '').trim(),
        // OpenCode binds digit keys 1..9 directly to select/toggle the choice.
        payload: key,
        selected: Boolean(opt?.selected),
        checked: Boolean(opt?.checked),
        isWriteIn: Boolean(opt?.is_write_in),
      };
    });
    const writeInCard = optionCards.find((c) => c.isWriteIn) || null;
    const tabs = Array.isArray(gate?.tabs) ? gate.tabs.filter(Boolean) : [];
    const actions = [];
    if (confirmStep) {
      actions.push({ id: 'oc-submit', label: 'SUBMIT (ENTER)', payload: '\r', variant: 'primary' });
      actions.push({ id: 'oc-prev-tab', label: '← BACK (SHIFT+TAB)', payload: '\x1b[Z', variant: 'secondary' });
    } else if (multiSelect || tabs.length > 1) {
      actions.push({
        id: 'oc-next-tab',
        label: multiSelect ? 'NEXT / CONFIRM (TAB)' : 'NEXT (TAB)',
        payload: '\t',
        variant: 'secondary',
      });
    }
    actions.push({
      id: 'oc-dismiss',
      label: gate?.write_in_active ? 'BACK (ESC)' : 'DISMISS (ESC)',
      payload: '\x1b',
      variant: 'danger',
    });
    return {
      kind,
      title: String(gate?.title || 'OPENCODE QUESTION').trim().toUpperCase(),
      question,
      details,
      multiSelect,
      writeInActive: Boolean(gate?.write_in_active),
      hasWriteIn: Boolean(writeInCard),
      writeInKey: writeInCard ? writeInCard.key : '',
      optionCards,
      actions,
    };
  }

  if (kind === 'opencode_permission') {
    return {
      kind,
      title: gate?.title || 'OPENCODE PERMISSION REQUIRED',
      question,
      details,
      optionCards: [],
      actions: [
        { id: 'allow-once', label: 'ALLOW ONCE', payload: '\r', variant: 'primary' },
        { id: 'allow-always', label: 'ALLOW ALWAYS', payload: '\x1b[C\r', variant: 'secondary' },
        { id: 'reject', label: 'REJECT (ESC)', payload: '\x1b', variant: 'danger' },
      ],
    };
  }

  if (kind === 'opencode_confirm') {
    return {
      kind,
      title: gate?.title || 'CONFIRM PERMISSION ACTION',
      question,
      details,
      optionCards: [],
      actions: [
        { id: 'confirm', label: 'CONFIRM (ENTER)', payload: '\r', variant: 'primary' },
        { id: 'cancel', label: 'CANCEL (ESC)', payload: '\x1b', variant: 'danger' },
      ],
    };
  }

  if (kind === 'cursor_list') {
    const rawOpts = Array.isArray(gate?.options) ? gate.options : [];
    const fallbackSel = rawOpts.findIndex((o) => Boolean(o?.selected));
    const selectedIndex = Number.isInteger(gate?.selected_index)
      ? gate.selected_index
      : fallbackSel >= 0
        ? fallbackSel
        : 0;
    const optionCards = rawOpts.slice(0, 12).map((opt, idx) => {
      const optIndex = Number.isInteger(opt?.index) ? opt.index : idx;
      const delta = optIndex - selectedIndex;
      const arrowSeq =
        delta < 0 ? '\x1b[A'.repeat(-delta) : delta > 0 ? '\x1b[B'.repeat(delta) : '';
      return {
        id: `cursor-opt-${optIndex}`,
        key: String(opt?.key || optIndex + 1),
        label: String(opt?.label || '').trim(),
        description: String(opt?.description || '').trim(),
        payload: `${arrowSeq}\r`,
        selected: Boolean(opt?.selected || optIndex === selectedIndex),
        checked: false,
        disabled: Boolean(opt?.disabled),
        isWriteIn: false,
      };
    });
    return {
      kind: 'cursor_list',
      title: String(gate?.title || 'SELECT ITEM').trim().toUpperCase(),
      question,
      details,
      multiSelect: false,
      writeInActive: false,
      hasWriteIn: false,
      writeInKey: '',
      optionCards,
      actions: [
        { id: 'cursor-up', label: '↑ UP', payload: '\x1b[A', variant: 'secondary' },
        { id: 'cursor-down', label: '↓ DOWN', payload: '\x1b[B', variant: 'secondary' },
        { id: 'cursor-select', label: 'SELECT (ENTER)', payload: '\r', variant: 'primary' },
        { id: 'cursor-cancel', label: 'CANCEL (ESC)', payload: '\x1b', variant: 'danger' },
      ],
    };
  }

  if (kind === 'numbered_choice' && Array.isArray(gate?.options) && gate.options.length >= 2) {
    const directDigit = Boolean(gate?.direct_digit);
    const numActions = gate.options.slice(0, 6).map((opt, idx) => ({
      id: `opt-${opt.key}`,
      label: `${opt.key}. ${opt.label}`,
      payload: directDigit ? `${opt.key}` : `${opt.key}\r`,
      variant: idx === 0 ? 'primary' : 'secondary',
    }));
    numActions.push({ id: 'cancel', label: 'CANCEL (ESC)', payload: '\x1b', variant: 'danger' });
    return {
      kind,
      title: gate?.title || 'APPROVAL REQUIRED',
      question,
      details,
      optionCards: [],
      actions: numActions,
    };
  }

  return {
    kind: 'yn_prompt',
    title: gate?.title || 'TERMINAL CONFIRMATION GATE',
    question,
    details,
    optionCards: [],
    actions: [
      { id: 'approve-y', label: 'APPROVE (y)', payload: 'y\r', variant: 'primary' },
      { id: 'decline-n', label: 'DECLINE (n)', payload: 'n\r', variant: 'danger' },
    ],
  };
}
