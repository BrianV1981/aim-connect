import { isJoshuaVesselItem, resolveVesselTelemetry } from './vesselModeUtils.js';

export function isRawTmuxItem(it) {
  if (!it) return false;
  return (
    it.vessel === 'service' ||
    (it.vessel === 'shell' && !it.tokens_used && Number(it.compaction_count || 0) === 0)
  );
}

export function computeFleetFilterCounts(items = [], unreadSessions = [], recentSessions = []) {
  const unreadSet = new Set(Array.isArray(unreadSessions) ? unreadSessions : []);
  const recentSet = new Set(Array.isArray(recentSessions) ? recentSessions : []);
  let thinking = 0;
  let unread = 0;
  let waiting = 0;
  let critical = 0;
  let warning = 0;
  let recent = 0;
  let rawTmux = 0;

  items.forEach((it) => {
    const isRaw = isRawTmuxItem(it);
    if (isRaw) rawTmux += 1;
    if (recentSet.has(it.session_name)) recent += 1;
    if (!isRaw && it.status === 'THINKING') thinking += 1;
    if (!isRaw && unreadSet.has(it.session_name) && it.status !== 'THINKING') unread += 1;
    if (it.status === 'WAITING') waiting += 1;
    if (!isRaw) {
      if (it.tier === 'critical' || Number(it.compaction_count || 0) > 0) critical += 1;
      else if (it.tier === 'warning') warning += 1;
    }
  });

  return {
    total: items.length,
    thinking,
    unread,
    waiting,
    critical,
    warning,
    recent,
    rawTmux,
  };
}

export function filterFleetItems(
  items = [],
  { statusFilter = 'all', filterText = '', unreadSessions = [], recentSessions = [] } = {}
) {
  const q = String(filterText || '').trim().toLowerCase();
  const unreadSet = new Set(Array.isArray(unreadSessions) ? unreadSessions : []);
  // #320: RECENT = sessions the Operator opened, most recent first (shared across devices).
  const recentOrder = new Map(
    (Array.isArray(recentSessions) ? recentSessions : []).map((name, idx) => [name, idx])
  );

  const matched = items.filter((it) => {
    const isRaw = isRawTmuxItem(it);
    if (statusFilter === 'thinking' && (isRaw || it.status !== 'THINKING')) return false;
    if (
      statusFilter === 'new' &&
      (isRaw || !unreadSet.has(it.session_name) || it.status === 'THINKING')
    ) {
      return false;
    }
    if (statusFilter === 'recent' && !recentOrder.has(it.session_name)) return false;
    if (statusFilter === 'tmux' && !isRaw) return false;
    if (statusFilter === 'waiting' && it.status !== 'WAITING') return false;
    if (
      statusFilter === 'high_ctx' &&
      (isRaw || (it.tier === 'normal' && Number(it.compaction_count || 0) === 0))
    ) {
      return false;
    }
    if (!q) return true;
    return (
      it.session_name.toLowerCase().includes(q) ||
      (it.vessel || '').toLowerCase().includes(q) ||
      (it.model_short || '').toLowerCase().includes(q) ||
      (it.model || '').toLowerCase().includes(q) ||
      (it.branch || '').toLowerCase().includes(q) ||
      (it.repo_name || '').toLowerCase().includes(q)
    );
  });
  if (statusFilter === 'recent') {
    return matched.sort((a, b) => recentOrder.get(a.session_name) - recentOrder.get(b.session_name));
  }
  return matched;
}

export function reconcileUnreadSessions(
  prevUnread = [],
  liveSessions = [],
  fleet = [],
  newlyCompleted = [],
  activeSession = ''
) {
  const liveSet =
    Array.isArray(liveSessions) && liveSessions.length > 0 ? new Set(liveSessions) : null;
  const thinkingSet = new Set(
    (Array.isArray(fleet) ? fleet : [])
      .filter((item) => item && item.status === 'THINKING' && item.session_name)
      .map((item) => item.session_name)
  );

  const retained = (Array.isArray(prevUnread) ? prevUnread : []).filter((s) => {
    if (!s || s === activeSession) return false;
    if (liveSet && !liveSet.has(s)) return false;
    if (thinkingSet.has(s)) return false;
    return true;
  });

  const merged = Array.from(
    new Set([
      ...retained,
      ...(Array.isArray(newlyCompleted) ? newlyCompleted : []).filter(
        (s) => s && s !== activeSession && !thinkingSet.has(s)
      ),
    ])
  );

  if (
    Array.isArray(prevUnread) &&
    merged.length === prevUnread.length &&
    merged.every((val, idx) => val === prevUnread[idx])
  ) {
    return prevUnread;
  }
  return merged;
}


export function formatUnreadDocumentTitle(baseTitle = 'AIM-CONNECT', unreadCount = 0) {
  const cleanBase = String(baseTitle || 'AIM-CONNECT')
    .replace(/^\(\d+\)\s+/, '')
    .trim() || 'AIM-CONNECT';
  const count = Math.max(0, Number(unreadCount) || 0);
  return count > 0 ? `(${count}) ${cleanBase}` : cleanBase;
}


export function deriveFleetTaskChip(item, isRawTmux, effectiveTier, isCompacted, histCount) {
  if (isRawTmux) {
    const wCnt = item.window_count || 1;
    const pCnt = item.pane_count || 1;
    return {
      kind: 'server',
      label: wCnt > 1 ? `${wCnt}W · ${pCnt}P DAEMONS` : `${pCnt}P DAEMON`,
    };
  }
  if (item.browser_waiting_for_human) {
    return { kind: 'gate', label: 'BROWSER 2FA / LOGIN' };
  }
  if (item.status === 'WAITING') {
    return { kind: 'gate', label: 'GATE HOLD [y/n]' };
  }
  if (item.status === 'THINKING') {
    return item.has_browser_lease
      ? { kind: 'mapping', label: 'ACTIVE · WEB' }
      : { kind: 'typing', label: 'THINKING' };
  }
  const isVesselSeat = isJoshuaVesselItem(item);
  const vesselInfo = isVesselSeat ? resolveVesselTelemetry(item) : null;
  if (isVesselSeat) {
    if (effectiveTier === 'critical') {
      return {
        kind: 'gate',
        label: 'AUTO-ROLLOVER',
        title: `Reaching ${Math.round(vesselInfo.cliffTokens / 1000)}k Baton-Relay cliff — automatic GEN #${vesselInfo.genNumber + 1} rollover active`,
      };
    }
    if (vesselInfo.handoffArmed || effectiveTier === 'warning') {
      return {
        kind: 'cli',
        label: `GEN #${vesselInfo.genNumber} · ARMED`,
        title: `${Math.round(vesselInfo.warnTokens / 1000)}k auto-baton armed — no manual /handoff required`,
      };
    }
  } else {
    if (isCompacted) {
      return { kind: 'gate', label: 'HANDOFF NOW' };
    }
    if (effectiveTier === 'critical') {
      return { kind: 'gate', label: item.vessel === 'agy' ? '512K SOON' : '30% LIMIT' };
    }
  }
  const bgTasks = Array.isArray(item.background_tasks) ? item.background_tasks : [];
  const bgCount = Number(item.background_task_count || bgTasks.length || 0);
  if (bgCount > 0) {
    const summary = bgTasks
      .map((t) => (t?.started_at ? `[${t.started_at}] ${t.label}` : t?.label))
      .filter(Boolean)
      .join(' · ');
    return {
      kind: 'cli',
      label: bgCount === 1 ? '1 BG TASK' : `${bgCount} BG TASKS`,
      title: summary || 'Background task running',
    };
  }
  if (isVesselSeat) {
    return {
      kind: 'cli',
      label: `GEN #${vesselInfo.genNumber} · AUTO-MEM`,
      title: 'Controlled J.O.S.H.U.A. Vessel memory active — no manual /wiki or /handoff needed',
    };
  }
  if (!item.has_browser_lease) {
    return { kind: 'cli', label: histCount > 0 ? `CLI · ${histCount} SESS` : 'CLI · NO WEB' };
  }
  return { kind: 'idle', label: histCount > 0 ? `IDLE · ${histCount} SESS` : 'LEASE HELD' };
}
