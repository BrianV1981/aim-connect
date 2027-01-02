import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { getAgentColor } from '../agentColors';
import {
  computeFleetFilterCounts,
  deriveFleetTaskChip,
  filterFleetItems,
  isRawTmuxItem,
} from '../fleetFilterUtils';
import {
  getFleetScrollStorage,
  loadFleetScrollTop,
  saveFleetScrollTop,
} from '../fleetScrollMemory';
import {
  describeAutoMemoryMenuAction,
  formatVesselMeterHeader,
  isJoshuaVesselItem,
  resolveVesselTelemetry,
} from '../vesselModeUtils';
import Icon from './Icons';

function formatTokens(n) {
  if (!n || n <= 0) return '0';
  if (n >= 1_000_000) {
    return n % 1_000_000 === 0
      ? `${n / 1_000_000}M`
      : `${(n / 1_000_000).toFixed(1)}M`;
  }
  if (n >= 1_000) return `${Math.round(n / 1_000)}k`;
  return String(n);
}

const VESSEL_LABELS = {
  agy: 'AGY',
  claude: 'CLAUDE',
  grok: 'GROK',
  opencode: 'OC',
  codex: 'CDX',
  gemini: 'GEMINI',
  aider: 'AIDER',
  service: 'TMUX',
  shell: 'TMUX',
};

const SESSION_NAME_PATTERN = /^[a-zA-Z0-9_-]{1,64}$/;
const PROTECTED_RENAME_SESSIONS = new Set(['aim-connect-workspace']);

export default function FleetSidebar({
  isOpen,
  onClose,
  sessions = [],
  fleet = [],
  activeSession = '',
  unreadSessions = [],
  historyCounts = {},
  onSelectSession,
  onCreateSession,
  onOpenRepoLauncher,
  onFastResumeSession,
  onSaveWorkspaceState,
  onRestoreWorkspaceState,
  showSidebarResurrectBar = true,
  resurrectGate = { disabled: false, title: '' },
  onKillSession,
  onRenameSession,
  onToggleAutoMemoryMode,
  onSendSessionCommand,
  onOpenWorkspaceDoc,
  recentSessions = [],
}) {
  const [filterText, setFilterText] = useState('');
  const [statusFilter, setStatusFilter] = useState('all'); // all | thinking | new | recent | tmux | high_ctx | waiting
  const [commandFeedback, setCommandFeedback] = useState({});
  const [menuSession, setMenuSession] = useState('');
  const [menuFlipUp, setMenuFlipUp] = useState(false);
  const [renamingSession, setRenamingSession] = useState('');
  const [renameDraft, setRenameDraft] = useState('');
  const [renameError, setRenameError] = useState('');
  const [isRenaming, setIsRenaming] = useState(false);
  const [togglingModeSession, setTogglingModeSession] = useState('');
  const [modeErrorsBySession, setModeErrorsBySession] = useState({});
  const renameInputRef = useRef(null);

  // Merge raw session names with enriched fleet metadata in strict alphabetical order (#257)
  const items = useMemo(() => {
    const byName = new Map();
    fleet.forEach((f) => {
      if (f && f.session_name) byName.set(f.session_name, f);
    });
    const sortedNames = [...sessions].sort((a, b) => a.localeCompare(b));
    return sortedNames.map((name) => {
      const meta = byName.get(name);
      return (
        meta || {
          session_name: name,
          vessel: 'shell',
          status: 'IDLE',
          branch: '',
          repo_name: '',
          is_worktree: false,
          tokens_used: 0,
          tokens_limit: 200_000,
          context_pct: 0,
          compaction_count: 0,
          tier: 'normal',
          preview: '',
          has_browser_lease: false,
          browser_tab_id: '',
          window_count: 1,
          pane_count: 1,
        }
      );
    });
  }, [sessions, fleet]);

  const counts = useMemo(
    () => computeFleetFilterCounts(items, unreadSessions, recentSessions),
    [items, unreadSessions, recentSessions]
  );

  const filteredItems = useMemo(
    () => filterFleetItems(items, { statusFilter, filterText, unreadSessions, recentSessions }),
    [items, filterText, statusFilter, unreadSessions, recentSessions]
  );

  const handleTriggerSkill = async (e, sessionName, command, label, vessel = '') => {
    e.stopPropagation();
    if (!onSendSessionCommand) return;
    const key = `${sessionName}:${label}`;
    setCommandFeedback((prev) => ({ ...prev, [key]: 'SENDING...' }));
    try {
      await onSendSessionCommand(sessionName, command, vessel);
      setCommandFeedback((prev) => ({ ...prev, [key]: 'SENT ✓' }));
    } catch {
      setCommandFeedback((prev) => ({ ...prev, [key]: 'FAILED' }));
    }
    setTimeout(() => {
      setCommandFeedback((prev) => {
        const next = { ...prev };
        delete next[key];
        return next;
      });
    }, 2200);
  };

  // #318: remember the list scroll position across close/reopen (the sidebar unmounts when closed).
  const listRef = useRef(null);
  const saveRafRef = useRef(0);
  const pendingRestoreRef = useRef(0);
  const ignoreNextScrollRef = useRef(false);

  const handleListScroll = useCallback(() => {
    // Our own restore assignment fires one scroll event; never persist a clamped interim value.
    if (ignoreNextScrollRef.current) {
      ignoreNextScrollRef.current = false;
      return;
    }
    if (saveRafRef.current) return;
    saveRafRef.current = window.requestAnimationFrame(() => {
      saveRafRef.current = 0;
      const el = listRef.current;
      if (!el) return;
      saveFleetScrollTop(getFleetScrollStorage(), el.scrollTop);
      // Stop retrying once the saved position is reached or the user has moved the list.
      pendingRestoreRef.current = 0;
    });
  }, []);

  useLayoutEffect(() => {
    if (!isOpen) return undefined;
    pendingRestoreRef.current = loadFleetScrollTop(getFleetScrollStorage());
    return () => {
      if (saveRafRef.current) {
        window.cancelAnimationFrame(saveRafRef.current);
        saveRafRef.current = 0;
      }
    };
  }, [isOpen]);

  // Re-apply after each render that changes list length, so a reopen before fleet data has
  // loaded still lands on the saved spot once the cards exist.
  useLayoutEffect(() => {
    const el = listRef.current;
    const target = pendingRestoreRef.current;
    if (!isOpen || !el || !target) return;
    const before = el.scrollTop;
    el.scrollTop = target;
    if (el.scrollTop !== before) ignoreNextScrollRef.current = true;
    if (Math.abs(el.scrollTop - target) <= 1) pendingRestoreRef.current = 0;
  }, [isOpen, filteredItems.length]);

  useEffect(() => {
    if (!menuSession) return undefined;
    const handlePointerDown = (e) => {
      if (e.target && typeof e.target.closest === 'function' && e.target.closest('.fleet-card-menu-wrap')) {
        return;
      }
      setMenuSession('');
    };
    const handleKeyDown = (e) => {
      if (e.key === 'Escape') {
        setMenuSession('');
      }
    };
    document.addEventListener('mousedown', handlePointerDown);
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('mousedown', handlePointerDown);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [menuSession]);

  useEffect(() => {
    if (!renamingSession) return;
    const el = renameInputRef.current;
    if (el) {
      el.focus();
      el.select();
    }
  }, [renamingSession]);

  const toggleCardMenu = (e, sessionName, idx, total) => {
    e.stopPropagation();
    if (menuSession === sessionName) {
      setMenuSession('');
      return;
    }
    const btnRect = e.currentTarget?.getBoundingClientRect?.();
    const listRect = listRef.current?.getBoundingClientRect?.();
    let shouldFlipUp = total > 1 && idx >= total - 1;
    if (btnRect && listRect && listRect.bottom > listRect.top) {
      shouldFlipUp = btnRect.bottom + 96 > listRect.bottom;
    }
    setMenuFlipUp(shouldFlipUp);
    setMenuSession(sessionName);
  };

  const startInlineRename = (sessionName) => {
    setMenuSession('');
    setRenamingSession(sessionName);
    setRenameDraft(sessionName);
    setRenameError('');
    setIsRenaming(false);
  };

  const cancelInlineRename = () => {
    setRenamingSession('');
    setRenameDraft('');
    setRenameError('');
    setIsRenaming(false);
  };

  const submitInlineRename = async (e, oldName) => {
    e.preventDefault();
    e.stopPropagation();
    const trimmed = renameDraft.trim();
    if (!trimmed || trimmed === oldName) {
      cancelInlineRename();
      return;
    }
    if (!SESSION_NAME_PATTERN.test(trimmed)) {
      setRenameError('Use letters, numbers, hyphens, underscores (max 64)');
      return;
    }
    if (PROTECTED_RENAME_SESSIONS.has(trimmed)) {
      setRenameError('Protected system session name');
      return;
    }
    if (!onRenameSession) {
      cancelInlineRename();
      return;
    }
    setIsRenaming(true);
    setRenameError('');
    try {
      const result = await onRenameSession(oldName, trimmed);
      if (result && result.ok) {
        cancelInlineRename();
      } else {
        setIsRenaming(false);
        setRenameError(result?.error || 'Rename failed');
      }
    } catch {
      setIsRenaming(false);
      setRenameError('Rename request failed');
    }
  };

  if (!isOpen) return null;

  return (
    <aside className="fleet-sidebar" aria-label="Fleet Session Sidebar">
      <div className="fleet-sidebar-header">
        <div className="fleet-sidebar-title-row">
          <span className="fleet-sidebar-title" style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
            <Icon name="cpu" size={14} />
            <span>FLEET // {String(counts.total).padStart(2, '0')} NODES</span>
          </span>
        </div>
        <div style={{ display: 'flex', gap: '4px', flexShrink: 0 }}>
          {onOpenRepoLauncher && (
            <button
              type="button"
              className="ghost-btn"
              style={{ height: '24px', padding: '0 7px' }}
              onClick={onOpenRepoLauncher}
              title="Open local Git repository in tmux (with -c fast resume)"
            >
              <Icon name="gitBranch" size={11} />
              <span>REPOS</span>
            </button>
          )}
          <button
            type="button"
            className="ghost-btn"
            style={{ height: '24px', padding: '0 8px' }}
            onClick={onCreateSession}
            title="Spawn new isolated tmux session"
          >
            <Icon name="plus" size={12} />
            <span>NEW</span>
          </button>
          <button
            type="button"
            className="ghost-btn mobile-only-close"
            style={{ height: '24px', padding: '0 6px' }}
            onClick={onClose}
            title="Close Fleet Sidebar"
          >
            <Icon name="close" size={13} />
          </button>
        </div>
      </div>

      <div className="fleet-sidebar-controls">
        <div style={{ position: 'relative' }}>
          <span
            style={{
              position: 'absolute',
              left: '9px',
              top: '50%',
              transform: 'translateY(-50%)',
              color: 'var(--text-muted)',
              display: 'flex',
              pointerEvents: 'none',
            }}
          >
            <Icon name="search" size={13} />
          </span>
          <input
            type="text"
            className="fleet-search-input"
            style={{ paddingLeft: '28px' }}
            placeholder="Filter session, branch, vessel..."
            value={filterText}
            onChange={(e) => setFilterText(e.target.value)}
          />
        </div>
        <div className="fleet-filter-pills">
          <button
            type="button"
            className={`fleet-filter-pill ${statusFilter === 'all' ? 'active' : ''}`}
            onClick={() => setStatusFilter('all')}
          >
            ALL ({counts.total})
          </button>
          <button
            type="button"
            className={`fleet-filter-pill ${statusFilter === 'thinking' ? 'active' : ''} ${
              counts.thinking > 0 ? 'has-thinking' : ''
            }`}
            onClick={() => setStatusFilter('thinking')}
            title="Actively working / thinking AI agent sessions"
          >
            THINKING ({counts.thinking})
          </button>
          <button
            type="button"
            className={`fleet-filter-pill ${statusFilter === 'new' ? 'active' : ''} ${
              counts.unread > 0 ? 'has-new' : ''
            }`}
            onClick={() => setStatusFilter('new')}
            title="Agents that finished a turn and replied while in the background"
          >
            NEW ({counts.unread})
          </button>
          <button
            type="button"
            className={`fleet-filter-pill ${statusFilter === 'recent' ? 'active' : ''}`}
            onClick={() => setStatusFilter('recent')}
            title="Sessions you opened most recently, newest first (shared across your devices)"
          >
            RECENT ({counts.recent})
          </button>
          <button
            type="button"
            className={`fleet-filter-pill ${statusFilter === 'tmux' ? 'active' : ''}`}
            onClick={() => setStatusFilter('tmux')}
            title="Non-Agent Split-Pane Tmux Server & Shell Sessions"
          >
            TMUX ({counts.rawTmux})
          </button>
          <button
            type="button"
            className={`fleet-filter-pill ${statusFilter === 'high_ctx' ? 'active' : ''}`}
            onClick={() => setStatusFilter('high_ctx')}
            title="Sessions in Warning, Critical, or Compacted context state (>=30% AGY)"
          >
            CTX &ge;30% ({counts.warning + counts.critical})
          </button>
        </div>
      </div>

      <div className="fleet-session-list" ref={listRef} onScroll={handleListScroll}>
        {filteredItems.length === 0 ? (
          <div className="fleet-empty-state">
            {statusFilter === 'thinking'
              ? 'No agents currently thinking'
              : statusFilter === 'new'
                ? 'No unread agent replies'
                : 'No matching sessions'}
          </div>
        ) : (
          filteredItems.map((item, idx) => {
            const isActive = item.session_name === activeSession;
            const isUnread = unreadSessions.includes(item.session_name) && item.status !== 'THINKING';
            const dotStatusClass =
              isUnread && (item.status || 'IDLE') === 'IDLE'
                ? 'unread'
                : (item.status || 'IDLE').toLowerCase();
            const compactionCount = Number(item.compaction_count || 0);
            const isCompacted = compactionCount > 0;
            const isRawTmux = isRawTmuxItem(item);
            const vesselCode = VESSEL_LABELS[item.vessel] || 'TMUX';
            const rawPct = Math.min(100, Math.max(0, Number(item.context_pct || 0)));
            const isVesselSeat = !isRawTmux && isJoshuaVesselItem(item);
            const vesselInfo = isVesselSeat ? resolveVesselTelemetry(item) : null;
            const barWidth = isCompacted ? Math.max(6, rawPct) : Math.max(4, rawPct);
            const effectiveTier = !isVesselSeat && isCompacted ? 'critical' : item.tier || 'normal';
            const agentColor = getAgentColor(item.session_name);
            const wikiKey = `${item.session_name}:wiki`;
            const handoffKey = `${item.session_name}:handoff`;
            const histCnt = Number(historyCounts[item.session_name] || 0);
            const taskChip = deriveFleetTaskChip(item, isRawTmux, effectiveTier, isCompacted, histCnt);
            const branchDisplay = isVesselSeat
              ? `VESSEL · ${vesselInfo.templateLabel}`
              : item.branch ||
                (isRawTmux
                  ? `${item.window_count || 1} windows · ${item.pane_count || 1}p`
                  : 'workspace');
            const isMenuOpen = menuSession === item.session_name;
            const isRenamingThis = renamingSession === item.session_name;
            const isProtectedRename = PROTECTED_RENAME_SESSIONS.has(item.session_name);
            const isTogglingMode = togglingModeSession === item.session_name;
            const autoMemAction = describeAutoMemoryMenuAction(item, isTogglingMode);
            const modeErrorMsg = modeErrorsBySession[item.session_name] || '';

            return (
              <div
                key={item.session_name}
                className={`fleet-session-card spotlight-card ${isActive ? 'active' : ''} ${
                  isUnread ? 'is-unread' : ''
                } tier-${effectiveTier} ${isMenuOpen ? 'menu-open' : ''}`}
                style={{ '--agent-color': agentColor.hex, '--agent-rgb': agentColor.rgb }}
                onPointerMove={(e) => {
                  const rect = e.currentTarget.getBoundingClientRect();
                  e.currentTarget.style.setProperty('--spot-x', `${e.clientX - rect.left}px`);
                  e.currentTarget.style.setProperty('--spot-y', `${e.clientY - rect.top}px`);
                }}
                onClick={() => {
                  if (isRenamingThis) return;
                  if (isMenuOpen) {
                    setMenuSession('');
                    return;
                  }
                  onSelectSession(item.session_name);
                  if (window.innerWidth < 768 && onClose) {
                    onClose();
                  }
                }}
              >
                <div className="fleet-card-top">
                  <div style={{ display: 'flex', alignItems: 'center', gap: '6px', minWidth: 0, flex: 1 }}>
                    <span
                      className={`fleet-status-dot ${dotStatusClass}`}
                      title={
                        isUnread
                          ? `New reply ready (${item.status || 'IDLE'})`
                          : `Status: ${item.status || 'IDLE'}`
                      }
                    />
                    {isRenamingThis ? (
                      <form
                        className="fleet-rename-form"
                        onSubmit={(e) => submitInlineRename(e, item.session_name)}
                        onClick={(e) => e.stopPropagation()}
                      >
                        <input
                          ref={renameInputRef}
                          type="text"
                          className="fleet-rename-input"
                          value={renameDraft}
                          disabled={isRenaming}
                          maxLength={64}
                          aria-label={`New name for session ${item.session_name}`}
                          onChange={(e) => {
                            setRenameDraft(e.target.value);
                            if (renameError) setRenameError('');
                          }}
                          onKeyDown={(e) => {
                            if (e.key === 'Escape') {
                              e.preventDefault();
                              e.stopPropagation();
                              cancelInlineRename();
                            }
                          }}
                        />
                        <button
                          type="submit"
                          className="fleet-rename-action-btn confirm"
                          disabled={isRenaming}
                          title="Save session name (Enter)"
                          aria-label="Save session name"
                        >
                          <Icon name="check" size={11} />
                        </button>
                        <button
                          type="button"
                          className="fleet-rename-action-btn cancel"
                          disabled={isRenaming}
                          onClick={(e) => {
                            e.stopPropagation();
                            cancelInlineRename();
                          }}
                          title="Cancel rename (Escape)"
                          aria-label="Cancel rename"
                        >
                          <Icon name="close" size={11} />
                        </button>
                      </form>
                    ) : (
                      <span
                        className="fleet-session-name fleet-agent-name-pill"
                        style={{ '--agent-color': agentColor.hex, '--agent-rgb': agentColor.rgb }}
                        title={`${item.session_name} · Node color: ${agentColor.name} (${agentColor.hex})`}
                      >
                        {item.session_name}
                      </span>
                    )}
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '4px', flexShrink: 0 }}>
                    {isUnread && (
                      <span className="fleet-unread-badge" title="Completed turn while in background">
                        NEW
                      </span>
                    )}
                    {item.has_browser_lease && (
                      <span
                        className="fleet-vessel-badge"
                        style={{
                          color: 'var(--accent)',
                          borderColor: 'rgba(var(--accent-rgb), 0.45)',
                          background: 'rgba(var(--accent-rgb), 0.1)',
                          display: 'inline-flex',
                          alignItems: 'center',
                        }}
                        title="Leased Co-Pilot Browser Tab Open"
                      >
                        <Icon name="globe" size={11} />
                      </span>
                    )}
                    {isVesselSeat && (
                      <span
                        className="fleet-vessel-seat-pill"
                        title={`Controlled J.O.S.H.U.A. Vessel Seat (${vesselInfo.templateLabel}) — GEN #${vesselInfo.genNumber} automatic Baton-Relay & memory (no manual /wiki or /handoff)`}
                      >
                        VESSEL
                      </span>
                    )}
                    <span className={`fleet-vessel-badge vessel-${item.vessel || 'shell'}`}>
                      {vesselCode}
                    </span>
                    <div className="fleet-card-menu-wrap" onClick={(e) => e.stopPropagation()}>
                      <button
                        type="button"
                        className={`fleet-menu-btn ${isMenuOpen ? 'active' : ''}`}
                        onClick={(e) => toggleCardMenu(e, item.session_name, idx, filteredItems.length)}
                        title={`Session actions for ${item.session_name}`}
                        aria-label={`Session actions for ${item.session_name}`}
                        aria-haspopup="menu"
                        aria-expanded={isMenuOpen}
                      >
                        <Icon name="moreVertical" size={13} />
                      </button>
                      {isMenuOpen && (
                        <div
                          className={`fleet-card-menu ${menuFlipUp ? 'flip-up' : ''} ${
                            autoMemAction.visible ? 'has-mode-toggle' : ''
                          }`}
                          role="menu"
                          aria-label={`Actions for ${item.session_name}`}
                        >
                          {autoMemAction.visible && onToggleAutoMemoryMode && (
                            <button
                              type="button"
                              className={`fleet-card-menu-item auto-memory-item ${
                                autoMemAction.isOn ? 'is-on' : ''
                              }`}
                              role="menuitemcheckbox"
                              aria-checked={autoMemAction.isOn}
                              disabled={autoMemAction.disabled}
                              title={autoMemAction.title}
                              onClick={async (e) => {
                                e.stopPropagation();
                                if (autoMemAction.disabled) return;
                                setMenuSession('');
                                setTogglingModeSession(item.session_name);
                                setModeErrorsBySession((prev) => {
                                  if (!prev[item.session_name]) return prev;
                                  const next = { ...prev };
                                  delete next[item.session_name];
                                  return next;
                                });
                                try {
                                  const res = await onToggleAutoMemoryMode(
                                    item.session_name,
                                    autoMemAction.nextTarget
                                  );
                                  if (res && res.ok === false && res.error) {
                                    setModeErrorsBySession((prev) => ({
                                      ...prev,
                                      [item.session_name]: res.error,
                                    }));
                                  }
                                } finally {
                                  setTogglingModeSession((cur) =>
                                    cur === item.session_name ? '' : cur
                                  );
                                }
                              }}
                            >
                              <div className="fleet-menu-mode-top">
                                <span className="fleet-menu-mode-title">
                                  <Icon name="cpu" size={12} />
                                  <span>{autoMemAction.label}</span>
                                </span>
                                <span
                                  className={`fleet-menu-mode-pill ${
                                    autoMemAction.isOn
                                      ? 'is-on'
                                      : autoMemAction.isUpstreamKernel
                                        ? 'is-locked'
                                        : 'is-off'
                                  }`}
                                >
                                  {autoMemAction.badge}
                                </span>
                              </div>
                              {autoMemAction.subtitle && (
                                <span className="fleet-menu-mode-sub">{autoMemAction.subtitle}</span>
                              )}
                            </button>
                          )}
                          <button
                            type="button"
                            className="fleet-card-menu-item"
                            role="menuitem"
                            disabled={isProtectedRename}
                            title={
                              isProtectedRename
                                ? 'System workspace session cannot be renamed'
                                : `Rename ${item.session_name}`
                            }
                            onClick={(e) => {
                              e.stopPropagation();
                              if (!isProtectedRename) startInlineRename(item.session_name);
                            }}
                          >
                            <Icon name="edit" size={12} />
                            <span>Rename</span>
                          </button>
                          <button
                            type="button"
                            className="fleet-card-menu-item danger"
                            role="menuitem"
                            title={`Delete ${item.session_name}`}
                            onClick={(e) => {
                              e.stopPropagation();
                              setMenuSession('');
                              onKillSession?.(item.session_name);
                            }}
                          >
                            <Icon name="trash" size={12} />
                            <span>Delete</span>
                          </button>
                        </div>
                      )}
                    </div>
                  </div>
                </div>

                {isRenamingThis && renameError && (
                  <div className="fleet-rename-error" role="alert" onClick={(e) => e.stopPropagation()}>
                    {renameError}
                  </div>
                )}

                {!isRenamingThis && modeErrorMsg && (
                  <div
                    className="fleet-rename-error"
                    role="alert"
                    title="Click to dismiss"
                    onClick={(e) => {
                      e.stopPropagation();
                      setModeErrorsBySession((prev) => {
                        const next = { ...prev };
                        delete next[item.session_name];
                        return next;
                      });
                    }}
                  >
                    {modeErrorMsg}
                  </div>
                )}

                <div className="card-branch-row">
                  <span
                    className={`fleet-branch-badge ${!isVesselSeat && item.is_worktree ? 'worktree' : ''} ${
                      isVesselSeat ? 'is-vessel-seat' : ''
                    }`}
                    style={{ minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}
                    title={
                      isVesselSeat
                        ? `${vesselInfo.vesselName} (${vesselInfo.templateLabel}) · ${item.path || 'vessel seat'}`
                        : item.path || branchDisplay
                    }
                  >
                    <Icon name={isVesselSeat ? 'shield' : 'gitBranch'} size={11} /> {branchDisplay}
                    {item.pane_count > 1 && !isRawTmux ? ` · ${item.pane_count}p` : ''}
                  </span>
                  <div className="card-branch-chips">
                    {!isRawTmux && (item.model_short || item.model) && (
                      <span
                        className="fleet-model-badge"
                        title={`Active Model: ${item.model || item.model_short}`}
                      >
                        {item.model_short || item.model}
                      </span>
                    )}
                    <span className={`task-mode-chip ${taskChip.kind}`} title={taskChip.title}>{taskChip.label}</span>
                  </div>
                </div>

                {isRawTmux ? (
                  <div className="fleet-context-section">
                    <div className="fleet-context-header">
                      <span className="fleet-context-label" style={{ color: '#34d399' }}>
                        DAEMON ONLINE
                      </span>
                      <span className="fleet-context-pct">
                        {`${item.pane_count || 1} ${(item.pane_count || 1) === 1 ? 'PANE' : 'PANES'}`}
                      </span>
                    </div>
                    <div className="fleet-context-track">
                      <div
                        className="fleet-context-fill tier-normal"
                        style={{ width: '100%', opacity: 0.55 }}
                      />
                    </div>
                  </div>
                ) : (
                  <div className="fleet-context-section">
                    <div className="fleet-context-header">
                      <span
                        className={`fleet-context-label tier-${effectiveTier}`}
                        title={
                          isVesselSeat
                            ? `Controlled Vessel Baton-Relay (GEN #${vesselInfo.genNumber}) — arms at ${formatTokens(vesselInfo.warnTokens)}, auto-rolls over at ${formatTokens(vesselInfo.cliffTokens)} with zero manual /handoff`
                            : isCompacted
                              ? `Auto-compacted ${compactionCount}x by AGY (512k cliff) — stays RED until /handoff to a fresh session`
                              : item.vessel === 'agy' && effectiveTier === 'critical'
                                ? 'Approaching 512k (51.2%) Point of No Return — backend auto-compaction imminent'
                                : item.vessel === 'agy' && effectiveTier === 'warning'
                                  ? 'Crossed 30% (300k) Save / Handoff checkpoint — safe headroom before 512k cliff'
                                  : undefined
                        }
                      >
                        {isVesselSeat
                          ? formatVesselMeterHeader(item, effectiveTier)
                          : isCompacted
                            ? `COMPACTED ${compactionCount}X`
                            : effectiveTier === 'critical'
                              ? item.vessel === 'agy'
                                ? '512K CLIFF ALERT'
                                : '30% RULE'
                              : effectiveTier === 'warning'
                                ? item.vessel === 'agy'
                                  ? 'SAVE / HANDOFF'
                                  : 'WIKI SOON'
                                : 'CONTEXT'}
                      </span>
                      <span className={`fleet-context-pct tier-${effectiveTier}`}>
                        {`${Number(item.context_pct || 0).toFixed(1)}% · ${formatTokens(item.tokens_used)}/${formatTokens(item.tokens_limit)}`}
                      </span>
                    </div>
                    <div
                      className={`fleet-context-track ${!isVesselSeat && isCompacted ? 'is-compacted' : ''}`}
                      title={
                        isVesselSeat
                          ? `Controlled Vessel Context Meter (Auto-Baton Arm @ ${vesselInfo.warnPct}% / ${formatTokens(vesselInfo.warnTokens)} · Auto-Rollover Cliff @ ${vesselInfo.cliffPct}% / ${formatTokens(vesselInfo.cliffTokens)})`
                          : isCompacted
                            ? `Session auto-compacted ${compactionCount}x — run /wiki & /handoff before multi-generation drift`
                            : item.vessel === 'agy'
                              ? 'AGY Context Meter (Amber >= 30% Save/Handoff · Red >= 45% · 51.2% / 512k Point of No Return)'
                              : 'J.O.S.H.U.A. 30%-Rule Context Saturation Meter (Red >= 30%)'
                      }
                    >
                      <div
                        className={`fleet-context-fill tier-${effectiveTier}`}
                        style={{ width: `${barWidth}%` }}
                      />
                      <div
                        className={`fleet-context-30-marker ${item.vessel === 'agy' || isVesselSeat ? 'agy-warn-marker' : ''}`}
                        style={{ left: `${isVesselSeat ? vesselInfo.warnPct : 30}%` }}
                        title={
                          isVesselSeat
                            ? `${vesselInfo.warnPct}% (${formatTokens(vesselInfo.warnTokens)}) Auto-Baton Arm`
                            : '30% Save / Handoff Warning'
                        }
                      />
                      {(item.vessel === 'agy' || isVesselSeat) && (
                        <div
                          className="fleet-context-512-marker"
                          style={{ left: `${isVesselSeat ? vesselInfo.cliffPct : 51.2}%` }}
                          title={
                            isVesselSeat
                              ? `${vesselInfo.cliffPct}% (${formatTokens(vesselInfo.cliffTokens)}) Auto-Rollover Cliff`
                              : '51.2% Point of No Return (512k — hard backend auto-compaction cliff)'
                          }
                        />
                      )}
                    </div>
                  </div>
                )}

                {item.preview && (
                  <div className="fleet-card-preview" title={item.preview}>
                    {item.preview}
                  </div>
                )}

                {!isRawTmux && isVesselSeat && (
                  <div
                    className="fleet-card-actions vessel-telemetry-footer"
                    onClick={(e) => e.stopPropagation()}
                  >
                    <span
                      className={`fleet-vessel-gen-chip ${vesselInfo.handoffArmed ? 'is-armed' : ''}`}
                      title={`Active Baton-Relay Generation #${vesselInfo.genNumber}${
                        vesselInfo.messageCount > 0 ? ` (${vesselInfo.messageCount} msgs)` : ''
                      } — rolls over automatically at ${formatTokens(vesselInfo.cliffTokens)}`}
                    >
                      GEN #{vesselInfo.genNumber}
                    </span>
                    <span
                      className="fleet-vessel-mem-chip"
                      title="Controlled autopilot memory (profile.md + bounded memory-wiki/ + auto HANDOFF.md) — manual /wiki and /handoff disabled"
                    >
                      {`AUTO-MEM${vesselInfo.wikiPageCount > 0 ? ` · ${vesselInfo.wikiPageCount}W` : ''}${
                        vesselInfo.twoTierAutonomy ? ' · 2-TIER' : ''
                      }`}
                    </span>
                    {onOpenWorkspaceDoc && item.path && (
                      <button
                        type="button"
                        className="fleet-action-btn vessel-doc-btn"
                        onClick={(e) => {
                          e.stopPropagation();
                          onOpenWorkspaceDoc(item.session_name, `${item.path.replace(/\/+$/, '')}/VESSEL.md`);
                        }}
                        title="Open VESSEL.md capability card in Files"
                      >
                        VESSEL.md
                      </button>
                    )}
                  </div>
                )}

                {!isRawTmux && !isVesselSeat && (isActive || effectiveTier === 'warning' || effectiveTier === 'critical') && (
                  <div className="fleet-card-actions" onClick={(e) => e.stopPropagation()}>
                    <button
                      type="button"
                      className="fleet-action-btn wiki"
                      onClick={(e) => handleTriggerSkill(e, item.session_name, '/aim-memory-wiki', 'wiki', item.vessel)}
                      title="Inject /aim-memory-wiki into session"
                    >
                      {commandFeedback[wikiKey] || '/wiki'}
                    </button>
                    <button
                      type="button"
                      className={`fleet-action-btn handoff ${effectiveTier === 'critical' ? 'critical-pulse' : ''}`}
                      onClick={(e) => handleTriggerSkill(e, item.session_name, '/aim-handoff', 'handoff', item.vessel)}
                      title="Inject /aim-handoff into session (Baton Pass)"
                    >
                      {commandFeedback[handoffKey] || '/handoff'}
                    </button>
                  </div>
                )}

                {isRawTmux && item.vessel === 'shell' && isActive && onFastResumeSession && (
                  <div className="fleet-card-actions" onClick={(e) => e.stopPropagation()}>
                    <button
                      type="button"
                      className="fleet-action-btn wiki"
                      onClick={(e) => {
                        e.stopPropagation();
                        onFastResumeSession(item.session_name);
                      }}
                      title="Resume the most recent AI agent conversation in this session's directory"
                    >
                      ▶ RESUME
                    </button>
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>

      {showSidebarResurrectBar && (onSaveWorkspaceState || onRestoreWorkspaceState) && (
        <div
          style={{
            padding: '7px 10px',
            borderTop: '1px solid var(--border-hairline)',
            display: 'flex',
            gap: '6px',
            flexShrink: 0,
          }}
        >
          {onSaveWorkspaceState && (
            <button
              type="button"
              className="ghost-btn"
              style={{ flex: 1, justifyContent: 'center', height: '26px', fontSize: '10.5px' }}
              onClick={onSaveWorkspaceState}
              disabled={resurrectGate.disabled}
              title={
                resurrectGate.disabled
                  ? resurrectGate.title
                  : 'Snapshot all tmux sessions and pin each agent pane to its exact conversation (Protected by Empty-Save Guardrail)'
              }
            >
              <Icon name="upload" size={11} />
              <span>SAVE STATE</span>
            </button>
          )}
          {onRestoreWorkspaceState && (
            <button
              type="button"
              className="ghost-btn"
              style={{ flex: 1, justifyContent: 'center', height: '26px', fontSize: '10.5px' }}
              onClick={onRestoreWorkspaceState}
              disabled={resurrectGate.disabled}
              title={
                resurrectGate.disabled
                  ? resurrectGate.title
                  : 'Restore saved tmux sessions and resume every agent pane in its exact saved conversation'
              }
            >
              <Icon name="refresh" size={11} />
              <span>RESTORE</span>
            </button>
          )}
        </div>
      )}
    </aside>
  );
}
