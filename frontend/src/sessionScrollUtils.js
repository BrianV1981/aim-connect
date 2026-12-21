export const HOP_BOTTOM_THRESHOLD_PX = 90;
export const SCROLL_REENGAGE_THRESHOLD_PX = 36;
export const STAGE_MODE_STORAGE_KEY = 'aim-agent-stage-mode';
export const AUTOSCROLL_STORAGE_KEY = 'aim-session-autoscroll';
export const GOLD_SCROLL_MIGRATION_KEY = 'aim-chat-autoscroll-gold-v1';

export function ensureGoldScrollMigration(storage) {
  if (!storage || typeof storage.getItem !== 'function' || typeof storage.setItem !== 'function') {
    return;
  }
  try {
    if (storage.getItem(GOLD_SCROLL_MIGRATION_KEY) === '1') {
      return;
    }
    storage.setItem(STAGE_MODE_STORAGE_KEY, 'chat');
    storage.setItem(AUTOSCROLL_STORAGE_KEY, 'true');
    storage.setItem(GOLD_SCROLL_MIGRATION_KEY, '1');
  } catch {
    // Ignore restricted/private storage environments
  }
}

export function loadAgentStageMode(storage) {
  ensureGoldScrollMigration(storage);
  try {
    const raw = storage?.getItem?.(STAGE_MODE_STORAGE_KEY);
    return raw === 'pty' ? 'pty' : 'chat';
  } catch {
    return 'chat';
  }
}

export function saveAgentStageMode(storage, mode) {
  const next = mode === 'pty' ? 'pty' : 'chat';
  try {
    storage?.setItem?.(GOLD_SCROLL_MIGRATION_KEY, '1');
    storage?.setItem?.(STAGE_MODE_STORAGE_KEY, next);
  } catch {
    // Ignore storage write errors
  }
  return next;
}

export function loadSessionAutoScroll(storage) {
  ensureGoldScrollMigration(storage);
  try {
    const raw = storage?.getItem?.(AUTOSCROLL_STORAGE_KEY);
    return raw === 'false' ? false : true;
  } catch {
    return true;
  }
}

export function saveSessionAutoScroll(storage, enabled) {
  const next = Boolean(enabled);
  try {
    storage?.setItem?.(GOLD_SCROLL_MIGRATION_KEY, '1');
    storage?.setItem?.(AUTOSCROLL_STORAGE_KEY, String(next));
  } catch {
    // Ignore storage write errors
  }
  return next;
}

export function computeScrollDistanceFromBottom(scrollHeight, scrollTop, clientHeight) {
  return Math.max(
    0,
    (Number(scrollHeight) || 0) - (Number(scrollTop) || 0) - (Number(clientHeight) || 0)
  );
}

export function isViewportScrolledUp(
  scrollHeight,
  scrollTop,
  clientHeight,
  threshold = HOP_BOTTOM_THRESHOLD_PX
) {
  return computeScrollDistanceFromBottom(scrollHeight, scrollTop, clientHeight) > threshold;
}

export function resolveTurnAssistantSegments(turn) {
  if (!turn || typeof turn !== 'object') return [];
  if (Array.isArray(turn.segments) && turn.segments.length > 0) {
    return turn.segments
      .map((seg) => {
        if (!seg || typeof seg !== 'object') return null;
        const tools = Array.isArray(seg.tools) ? seg.tools.filter(Boolean) : [];
        const body = String(seg.body || '');
        const spoken = String(seg.spoken || '');
        if (tools.length === 0 && !body && !spoken) return null;
        return {
          stamp: String(seg.stamp || turn.stamp || ''),
          tools,
          body,
          spoken,
        };
      })
      .filter(Boolean);
  }
  const tools = Array.isArray(turn.tools) ? turn.tools.filter(Boolean) : [];
  const body = String(turn.body || '');
  const spoken = String(turn.spoken || '');
  if (tools.length === 0 && !body && !spoken) return [];
  return [
    {
      stamp: String(turn.stamp || ''),
      tools,
      body,
      spoken,
    },
  ];
}

export function buildLiveStreamSignature({
  activeSession = '',
  turns = [],
  optimisticCount = 0,
  fleetStatus = '',
} = {}) {
  const list = Array.isArray(turns) ? turns : [];
  const lastTurn = list[list.length - 1];
  const segments = resolveTurnAssistantSegments(lastTurn);
  const lastSeg = segments[segments.length - 1];
  const tools = lastSeg ? lastSeg.tools : Array.isArray(lastTurn?.tools) ? lastTurn.tools : [];
  const lastTool = tools.length > 0 ? String(tools[tools.length - 1] || '') : '';
  return [
    activeSession || '',
    list.length,
    lastTurn?.idx ?? '',
    (lastTurn?.user || '').length,
    segments.length,
    tools.length,
    lastTool.length,
    lastTool.slice(-32),
    (lastSeg?.body ?? lastTurn?.body ?? '').length,
    (lastSeg?.spoken ?? lastTurn?.spoken ?? '').length,
    (lastTurn?.body || '').length,
    (lastTurn?.spoken || '').length,
    Number(optimisticCount) || 0,
    fleetStatus || '',
  ].join(':');
}

export function resolveScrollPinOnScroll({
  wasPinned = true,
  distanceFromBottomPx = 0,
  scrollTopDeltaPx = 0,
  isProgrammatic = false,
  reengageThresholdPx = SCROLL_REENGAGE_THRESHOLD_PX,
} = {}) {
  const dist = Math.max(0, Number(distanceFromBottomPx) || 0);
  const delta = Number(scrollTopDeltaPx) || 0;

  // Reaching the bottom always re-engages smart stick-to-bottom.
  if (dist <= reengageThresholdPx) {
    return true;
  }

  // Never drop pin state during our own programmatic scroll adjustments.
  if (isProgrammatic) {
    return Boolean(wasPinned);
  }

  // Real upward movement (scrollbar drag / momentum / wheel scrollTop decrease) disengages immediately.
  if (delta < -2) {
    return false;
  }

  // Container resize (gate banner, composer auto-grow, split resize) or appended content without upward
  // scrollTop motion preserves the existing pin state so layout shifts never falsely lock autoscroll.
  return Boolean(wasPinned);
}

export function decideTurnScrollAction({
  autoScroll = true,
  autoScrollToggledOn = false,
  wasPinnedBeforeUpdate = true,
  postRenderDistancePx = 0,
  optimisticAdded = false,
} = {}) {
  const dist = Math.max(0, Number(postRenderDistancePx) || 0);

  // Industry gold standard: submitting your own message or turning Auto-Scroll ON always anchors to bottom.
  if (optimisticAdded || autoScrollToggledOn) {
    return { shouldScrollToBottom: true, markUnseenBelow: false };
  }

  if (autoScroll) {
    if (wasPinnedBeforeUpdate) {
      return { shouldScrollToBottom: true, markUnseenBelow: false };
    }
    return {
      shouldScrollToBottom: false,
      markUnseenBelow: dist > HOP_BOTTOM_THRESHOLD_PX,
    };
  }

  // Explicit Parked Reading Mode (Auto-Scroll OFF): keep viewport parked and light ↓ NEW when content extends below.
  return {
    shouldScrollToBottom: false,
    markUnseenBelow: dist > HOP_BOTTOM_THRESHOLD_PX,
  };
}

export const RAW_TERM_EXIT_SUPPRESS_MS = 2400;

export function shouldShowRawTermHopBottom({
  xtermScrolledUp = false,
  serverInCopyMode = false,
  optimisticCopyMode = false,
  exitedAgoMs = Infinity,
  suppressWindowMs = RAW_TERM_EXIT_SUPPRESS_MS,
} = {}) {
  const recentlyExited =
    Number.isFinite(Number(exitedAgoMs)) &&
    Number(exitedAgoMs) >= 0 &&
    Number(exitedAgoMs) < suppressWindowMs;
  if (recentlyExited) {
    return Boolean(xtermScrolledUp || optimisticCopyMode);
  }
  return Boolean(xtermScrolledUp || optimisticCopyMode || serverInCopyMode);
}

/**
 * Return action-oriented button metadata for the `.node-subbar` Chat/Terminal switch pill (#383).
 * When currently viewing `chat`, the button offers `RAW TERM`; when viewing `pty`, it offers `CHAT VIEW`.
 */
export function resolveAgentStageToggleMeta(currentMode = 'chat') {
  if (currentMode === 'chat') {
    return {
      label: 'RAW TERM',
      icon: 'terminal',
      nextMode: 'pty',
      title: 'Switch to Raw Interactive Terminal (RAW TERM)',
    };
  }
  return {
    label: 'CHAT VIEW',
    icon: 'message',
    nextMode: 'chat',
    title: 'Switch to Structured Chat View (CHAT VIEW)',
  };
}


