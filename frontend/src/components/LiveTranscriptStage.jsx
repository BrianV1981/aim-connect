import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import Icon from './Icons';
import MarkdownBody from './MarkdownBody';
import { extractOperatorTurnAttachments } from '../shotMarkupUtils';
import {
  HOP_BOTTOM_THRESHOLD_PX,
  buildLiveStreamSignature,
  computeScrollDistanceFromBottom,
  decideTurnScrollAction,
  resolveScrollPinOnScroll,
  resolveTurnAssistantSegments,
} from '../sessionScrollUtils';
import {
  computeTurnsSignature,
  shouldShowFreshSessionReset,
} from '../slashCommandUtils';
import { resolveGateBannerModel } from '../gatePromptUtils';
import { resolveBackgroundTasksModel, resolveThinkingActivityModel } from '../thinkingActivityUtils';

const VESSEL_ENGINE_LABELS = {
  AGY: 'AGY',
  CLAUDE: 'CLAUDE',
  GROK: 'GROK',
  OC: 'OC',
  OPENCODE: 'OC',
  CDX: 'CDX',
  CODEX: 'CDX',
  GEMINI: 'GEMINI',
  AIDER: 'AIDER',
};

function normalizeVesselBadge(raw) {
  const up = String(raw || 'AGY').trim().toUpperCase();
  return VESSEL_ENGINE_LABELS[up] || up || 'AGY';
}

const nowMs = () => (typeof performance !== 'undefined' ? performance.now() : Date.now());

export default function LiveTranscriptStage({
  activeSession = '',
  fleetItem = null,
  operatorStyle = 'cyan',
  operatorSide = 'right',
  termFontSize = 14,
  termTheme = 'match',
  autoScroll = true,
  optimisticMessages = [],
  resetMarker = null,
  onSnapshotMeta,
  onResetResolved,
  onReconcileOptimistic,
  onOpenFileLink,
  onDownloadAttachment,
  onSpeakText,
  onSendRawCommand,
  onInterruptSession,
  onPasteText,
  onGateActionSent,
  onSwitchToTerminal,
}) {
  const [turnsData, setTurnsData] = useState({
    vessel: 'AGY',
    source: '',
    turns: [],
    loadedFor: '',
  });
  const [loading, setLoading] = useState(true);
  const [isScrolledUp, setIsScrolledUp] = useState(false);
  const [hasUnseenBelow, setHasUnseenBelow] = useState(false);
  const [writeInOpen, setWriteInOpen] = useState(false);
  const [writeInText, setWriteInText] = useState('');
  const scrollRef = useRef(null);
  const contentRef = useRef(null);
  const activeSessionRef = useRef(activeSession);
  const onSnapshotMetaRef = useRef(onSnapshotMeta);
  const onReconcileOptimisticRef = useRef(onReconcileOptimistic);
  const fleetVesselRef = useRef(fleetItem?.vessel);
  const autoScrollRef = useRef(autoScroll);
  const prevAutoScrollRef = useRef(autoScroll);
  const needsBottomAnchorRef = useRef(true);
  const wasPinnedRef = useRef(true);
  const lastScrollTopRef = useRef(0);
  const programmaticUntilRef = useRef(0);
  const rafScrollIdRef = useRef(0);
  const touchLastYRef = useRef(null);
  const prevOptimisticLenRef = useRef(0);
  const lastTurnSigRef = useRef('');
  const prevTurnCountRef = useRef(0);

  activeSessionRef.current = activeSession;
  onSnapshotMetaRef.current = onSnapshotMeta;
  onReconcileOptimisticRef.current = onReconcileOptimistic;
  fleetVesselRef.current = fleetItem?.vessel;
  autoScrollRef.current = autoScroll;

  const scrollToBottomInstant = useCallback(() => {
    const el = scrollRef.current;
    if (!el) return;
    programmaticUntilRef.current = nowMs() + 140;
    el.scrollTop = el.scrollHeight;
    lastScrollTopRef.current = el.scrollTop;
    if (rafScrollIdRef.current) {
      window.cancelAnimationFrame(rafScrollIdRef.current);
    }
    rafScrollIdRef.current = window.requestAnimationFrame(() => {
      rafScrollIdRef.current = 0;
      const node = scrollRef.current;
      if (!node) return;
      programmaticUntilRef.current = nowMs() + 140;
      node.scrollTop = node.scrollHeight;
      lastScrollTopRef.current = node.scrollTop;
    });
  }, []);

  useEffect(() => {
    return () => {
      if (rafScrollIdRef.current) {
        window.cancelAnimationFrame(rafScrollIdRef.current);
      }
    };
  }, []);

  const handleStreamScroll = useCallback(() => {
    const el = scrollRef.current;
    if (!el) return;
    const dist = computeScrollDistanceFromBottom(el.scrollHeight, el.scrollTop, el.clientHeight);
    const deltaTop = el.scrollTop - lastScrollTopRef.current;
    lastScrollTopRef.current = el.scrollTop;
    const isProgrammatic = nowMs() < programmaticUntilRef.current;

    wasPinnedRef.current = resolveScrollPinOnScroll({
      wasPinned: wasPinnedRef.current,
      distanceFromBottomPx: dist,
      scrollTopDeltaPx: deltaTop,
      isProgrammatic,
    });

    const up = dist > HOP_BOTTOM_THRESHOLD_PX;
    setIsScrolledUp((prev) => (prev === up ? prev : up));
    if (!up) {
      setHasUnseenBelow((prev) => (prev ? false : prev));
    }
  }, []);

  const handleStreamWheel = useCallback((e) => {
    if (e.deltaY < -2) {
      wasPinnedRef.current = false;
    }
  }, []);

  const handleStreamTouchStart = useCallback((e) => {
    touchLastYRef.current = e.touches?.[0]?.clientY ?? null;
  }, []);

  const handleStreamTouchMove = useCallback((e) => {
    const curY = e.touches?.[0]?.clientY;
    if (typeof curY !== 'number') return;
    if (touchLastYRef.current !== null && curY - touchLastYRef.current > 5) {
      // Dragging finger downward scrolls viewport upward -> disengage stick-to-bottom immediately.
      wasPinnedRef.current = false;
    }
    touchLastYRef.current = curY;
  }, []);

  const hopToBottom = useCallback(() => {
    wasPinnedRef.current = true;
    setHasUnseenBelow(false);
    setIsScrolledUp(false);
    scrollToBottomInstant();
  }, [scrollToBottomInstant]);

  const handleStreamKeyDown = useCallback((e) => {
    if (e.key === 'PageUp' || e.key === 'ArrowUp' || e.key === 'Home') {
      wasPinnedRef.current = false;
    } else if (e.key === 'End') {
      hopToBottom();
    }
  }, [hopToBottom]);

  // Keep viewport glued to bottom across composer growth, waiting gate-banner mounts,
  // split-pane resizes, and async Markdown/card layout shifts whenever pinned (#334).
  useEffect(() => {
    const scrollEl = scrollRef.current;
    const contentEl = contentRef.current;
    if (!scrollEl || typeof ResizeObserver === 'undefined') return undefined;

    const observer = new ResizeObserver(() => {
      const node = scrollRef.current;
      if (!node) return;
      if (needsBottomAnchorRef.current || (autoScrollRef.current && wasPinnedRef.current)) {
        scrollToBottomInstant();
        setIsScrolledUp((prev) => (prev ? false : prev));
        setHasUnseenBelow((prev) => (prev ? false : prev));
      } else {
        const dist = computeScrollDistanceFromBottom(node.scrollHeight, node.scrollTop, node.clientHeight);
        const up = dist > HOP_BOTTOM_THRESHOLD_PX;
        setIsScrolledUp((prev) => (prev === up ? prev : up));
      }
    });

    observer.observe(scrollEl);
    if (contentEl) observer.observe(contentEl);
    return () => observer.disconnect();
  }, [activeSession, scrollToBottomInstant]);

  const inFlightRef = useRef(false);
  const abortControllerRef = useRef(null);

  const fetchLiveTurns = useCallback(async (isInitial = false, targetSession = activeSession) => {
    if (!targetSession) return;
    if (!isInitial && inFlightRef.current) return;
    if (isInitial) {
      abortControllerRef.current?.abort();
      setLoading(true);
    }
    const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
    abortControllerRef.current = controller;
    inFlightRef.current = true;
    try {
      const res = await fetch(
        `/api/sessions/${encodeURIComponent(targetSession)}/live-turns?limit=30`,
        controller ? { signal: controller.signal } : undefined
      );
      if (res.ok && activeSessionRef.current === targetSession) {
        const data = await res.json();
        const nextTurns = Array.isArray(data.turns) ? data.turns : [];
        const rewound = !isInitial && nextTurns.length < prevTurnCountRef.current;
        prevTurnCountRef.current = nextTurns.length;
        setTurnsData({
          vessel: data.vessel || (fleetVesselRef.current || 'AGY').toUpperCase(),
          source: data.source || '',
          turns: nextTurns,
          loadedFor: targetSession,
        });
        onSnapshotMetaRef.current?.(targetSession, {
          source: data.source || '',
          sig: computeTurnsSignature(nextTurns),
        });
        onReconcileOptimisticRef.current?.(targetSession, nextTurns, { rewound });
      }
    } catch {
      // Keep last known turns on transient failure or abort
    } finally {
      if (abortControllerRef.current === controller) {
        inFlightRef.current = false;
        if (isInitial && activeSessionRef.current === targetSession) {
          setLoading(false);
        }
      }
    }
  }, [activeSession]);

  useEffect(() => {
    needsBottomAnchorRef.current = true;
    wasPinnedRef.current = true;
    lastScrollTopRef.current = 0;
    prevOptimisticLenRef.current = 0;
    lastTurnSigRef.current = '';
    prevTurnCountRef.current = 0;
    setIsScrolledUp(false);
    setHasUnseenBelow(false);
    setTurnsData((prev) =>
      prev.loadedFor === activeSession
        ? prev
        : {
            vessel: (fleetVesselRef.current || 'AGY').toUpperCase(),
            source: '',
            turns: [],
            loadedFor: '',
          }
    );
    fetchLiveTurns(true, activeSession);
    const timer = setInterval(() => {
      if (typeof document === 'undefined' || document.visibilityState === 'visible') {
        fetchLiveTurns(false, activeSession);
      }
    }, 2800);
    return () => {
      clearInterval(timer);
      abortControllerRef.current?.abort();
      abortControllerRef.current = null;
      inFlightRef.current = false;
    };
  }, [activeSession, fetchLiveTurns]);

  // Gold-standard stick-to-bottom controller (#261, #277, #334):
  // Anchor on session open, user submit, or toggling Auto-Scroll ON; follow streaming tools/replies while pinned.
  const thinkingHud = resolveThinkingActivityModel(fleetItem);
  const thinkingHudSig = thinkingHud?.signature || '';
  const bgTasksModel = resolveBackgroundTasksModel(fleetItem);
  const bgTasksSig = bgTasksModel?.signature || '';

  useLayoutEffect(() => {
    const el = scrollRef.current;
    const autoScrollToggledOn = Boolean(autoScroll && !prevAutoScrollRef.current);
    prevAutoScrollRef.current = autoScroll;

    if (!el || turnsData.loadedFor !== activeSession) return undefined;

    const baseSig = buildLiveStreamSignature({
      activeSession,
      turns: turnsData.turns,
      optimisticCount: optimisticMessages.length,
      fleetStatus: fleetItem?.status || '',
    });
    const sigParts = [baseSig, thinkingHudSig, bgTasksSig].filter(Boolean);
    const sig = sigParts.join('::');
    const optimisticAdded = optimisticMessages.length > prevOptimisticLenRef.current;
    prevOptimisticLenRef.current = optimisticMessages.length;

    if (needsBottomAnchorRef.current) {
      needsBottomAnchorRef.current = false;
      wasPinnedRef.current = true;
      lastTurnSigRef.current = sig;
      setIsScrolledUp(false);
      setHasUnseenBelow(false);
      scrollToBottomInstant();
      return undefined;
    }

    if (sig === lastTurnSigRef.current && !autoScrollToggledOn) return undefined;
    lastTurnSigRef.current = sig;

    const dist = computeScrollDistanceFromBottom(el.scrollHeight, el.scrollTop, el.clientHeight);
    const decision = decideTurnScrollAction({
      autoScroll,
      autoScrollToggledOn,
      wasPinnedBeforeUpdate: wasPinnedRef.current,
      postRenderDistancePx: dist,
      optimisticAdded,
    });

    if (decision.shouldScrollToBottom) {
      if (autoScroll) {
        wasPinnedRef.current = true;
      }
      scrollToBottomInstant();
      setIsScrolledUp(false);
      setHasUnseenBelow(false);
    } else {
      const up = dist > HOP_BOTTOM_THRESHOLD_PX;
      setIsScrolledUp(up);
      if (decision.markUnseenBelow) {
        setHasUnseenBelow(true);
      }
    }
    return undefined;
  }, [
    activeSession,
    autoScroll,
    turnsData.loadedFor,
    turnsData.turns,
    optimisticMessages.length,
    fleetItem?.status,
    thinkingHudSig,
    bgTasksSig,
    scrollToBottomInstant,
  ]);

  const overrideStyle =
    termTheme === 'hacker'
      ? { background: '#010802', color: '#22c55e' }
      : termTheme === 'contrast' || termTheme === 'high-contrast'
        ? { background: '#000000', color: '#ffffff' }
        : undefined;

  const isFreshReset =
    Boolean(resetMarker) &&
    turnsData.loadedFor === activeSession &&
    shouldShowFreshSessionReset(resetMarker, turnsData);

  useEffect(() => {
    if (
      resetMarker &&
      turnsData.loadedFor === activeSession &&
      !shouldShowFreshSessionReset(resetMarker, turnsData)
    ) {
      onResetResolved?.(activeSession);
    }
  }, [activeSession, resetMarker, turnsData, onResetResolved]);

  useEffect(() => {
    setWriteInOpen(false);
    setWriteInText('');
  }, [
    activeSession,
    fleetItem?.status,
    fleetItem?.gate_info?.question,
    fleetItem?.gate_info?.step_current,
  ]);

  const visibleTurns = isFreshReset ? [] : turnsData.turns;

  const vesselLabel = normalizeVesselBadge(turnsData.vessel || fleetItem?.vessel || 'AGY');
  const serverPrompts = new Set(
    visibleTurns.map((t) => (t.user || '').trim()).filter(Boolean)
  );
  const pendingOptimistic = optimisticMessages.filter(
    (m) => m.text && !serverPrompts.has(m.text.trim())
  );

  return (
    <div className="live-transcript-stage" style={overrideStyle}>
      <div
        className="stream-scroll"
        ref={scrollRef}
        tabIndex={0}
        onScroll={handleStreamScroll}
        onWheel={handleStreamWheel}
        onTouchStart={handleStreamTouchStart}
        onTouchMove={handleStreamTouchMove}
        onKeyDown={handleStreamKeyDown}
      >
        <div className="stream-scroll-content" ref={contentRef}>
          {isFreshReset && (
            <div className="fresh-session-banner">
              <Icon name="zap" size={14} />
              <span>
                Fresh {vesselLabel} session started (<code>/new</code>) — send your first prompt below.
              </span>
            </div>
          )}
          {loading && visibleTurns.length === 0 && !isFreshReset ? (
            <div className="fleet-empty-state">Loading live structured session turns...</div>
          ) : visibleTurns.length === 0 && pendingOptimistic.length === 0 ? (
            isFreshReset ? null : (
              <div className="fleet-empty-state">
                No structured turns recorded yet for {activeSession}. Send a directive below or switch to RAW TERM.
              </div>
            )
          ) : (
            visibleTurns.map((turn) => (
              <div key={`turn-${turn.idx}`} style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
                <div className={`transmission-block op-style-${operatorStyle} op-side-${operatorSide}`}>
                  <div className="transmission-header" style={{ color: 'var(--op-accent, var(--text-muted))' }}>
                    {operatorSide === 'right' ? (
                      <>
                        <div className="transmission-rule" />
                        <span>[OPERATOR // {turn.stamp || 'TURN'}]</span>
                        <span className="op-dot-ind" />
                      </>
                    ) : (
                      <>
                        <span className="op-dot-ind" />
                        <span>[OPERATOR // {turn.stamp || 'TURN'}]</span>
                        <div className="transmission-rule" />
                      </>
                    )}
                  </div>
                  <div
                    className="transmission-body-operator"
                    style={{ fontSize: `${termFontSize}px`, whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}
                  >
                    {(() => {
                      const parsedOp = extractOperatorTurnAttachments(turn.user);
                      return (
                        <>
                          {parsedOp.cleanText && <div>{parsedOp.cleanText}</div>}
                          {parsedOp.attachments.length > 0 && (
                            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px' }}>
                              {parsedOp.attachments.map((att) => (
                                <div key={att.id} className="chat-shot-attachment-card">
                                  <Icon name="camera" size={12} />
                                  <button
                                    type="button"
                                    className="shot-link-btn"
                                    onClick={() => onOpenFileLink?.(att.path)}
                                    title={`Preview ${att.path} in Files`}
                                  >
                                    {att.filename}
                                  </button>
                                  <button
                                    type="button"
                                    className="shot-chip-icon-btn"
                                    onClick={() => onDownloadAttachment?.(att)}
                                    title={`Download ${att.filename}`}
                                    aria-label={`Download ${att.filename}`}
                                  >
                                    <Icon name="downloadSm" size={11} />
                                  </button>
                                </div>
                              ))}
                            </div>
                          )}
                        </>
                      );
                    })()}
                  </div>
                </div>

                {resolveTurnAssistantSegments(turn).map((seg, segIdx, segArr) => (
                  <div key={`${turn.idx}-seg-${segIdx}`} className="transmission-block">
                    <div className="transmission-header" style={{ color: 'var(--accent)' }}>
                      <span
                        style={{
                          width: '7px',
                          height: '7px',
                          borderRadius: '50%',
                          background: 'var(--accent)',
                          boxShadow: '0 0 8px var(--accent)',
                        }}
                      />
                      <span>
                        [J.O.S.H.U.A. // {vesselLabel} ENGINE{fleetItem?.model_short ? ` · ${fleetItem.model_short}` : ''}]
                      </span>
                      {segArr.length > 1 && seg.stamp && (
                        <span style={{ color: 'var(--text-muted)', fontSize: '10px' }}>
                          {seg.stamp}
                        </span>
                      )}
                      <div className="transmission-rule" />
                    </div>
                    <div className="transmission-body-agent">
                      {Array.isArray(seg.tools) && seg.tools.length > 0 && (
                        <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
                          {seg.tools.map((tStr, i) => (
                            <div
                              key={`${turn.idx}-${segIdx}-t-${i}`}
                              className="tool-exec-pill"
                              style={{ fontSize: `${Math.max(11, termFontSize - 1)}px`, overflowWrap: 'anywhere' }}
                            >
                              <Icon name="terminal" size={12} />
                              <span>{tStr}</span>
                            </div>
                          ))}
                        </div>
                      )}

                      {seg.body && (
                        <MarkdownBody
                          content={seg.body}
                          fontSize={termFontSize}
                          onOpenFileLink={onOpenFileLink}
                        />
                      )}

                      {seg.spoken && (
                        <div className="spoken-brief-card" style={{ fontSize: `${termFontSize}px` }}>
                          <button
                            type="button"
                            className="ghost-btn"
                            style={{ height: '24px', padding: '0 5px', color: 'var(--accent-secondary)', flexShrink: 0 }}
                            onClick={() => onSpeakText?.(seg.spoken)}
                            title="Speak this summary aloud"
                          >
                            <Icon name="volume" size={14} />
                          </button>
                          <div style={{ overflowWrap: 'anywhere' }}>{seg.spoken}</div>
                        </div>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            ))
          )}

          {pendingOptimistic.map((msg) => (
            <div
              key={msg.id}
              className={`transmission-block op-style-${operatorStyle} op-side-${operatorSide}`}
            >
              <div className="transmission-header" style={{ color: 'var(--op-accent, var(--text-muted))' }}>
                {operatorSide === 'right' ? (
                  <>
                    <div className="transmission-rule" />
                    <span>[OPERATOR // LIVE]</span>
                    <span className="op-dot-ind" />
                  </>
                ) : (
                  <>
                    <span className="op-dot-ind" />
                    <span>[OPERATOR // LIVE]</span>
                    <div className="transmission-rule" />
                  </>
                )}
              </div>
              <div
                className="transmission-body-operator"
                style={{ fontSize: `${termFontSize}px`, whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}
              >
                {msg.text && <div>{msg.text}</div>}
                {Array.isArray(msg.attachments) && msg.attachments.length > 0 && (
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px' }}>
                    {msg.attachments.map((att) => (
                      <div key={att.id} className="chat-shot-attachment-card">
                        <Icon name="camera" size={12} />
                        <button
                          type="button"
                          className="shot-link-btn"
                          onClick={() => onOpenFileLink?.(att.path)}
                          title={`Preview ${att.path} in Files`}
                        >
                          {att.filename}
                        </button>
                        {att.dims && <span style={{ color: 'var(--text-muted)' }}>· {att.dims}</span>}
                        <button
                          type="button"
                          className="shot-chip-icon-btn"
                          onClick={() => onDownloadAttachment?.(att)}
                          title={`Download ${att.filename}`}
                          aria-label={`Download ${att.filename}`}
                        >
                          <Icon name="downloadSm" size={11} />
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          ))}

          {fleetItem?.status === 'THINKING' && (
            thinkingHud ? (
              <div
                className="agy-thinking-hud-card"
                data-testid="agy-thinking-hud"
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '7px',
                  padding: '10px 12px',
                  borderRadius: '10px',
                  border: '1px solid rgba(0, 255, 163, 0.24)',
                  background: 'rgba(6, 18, 14, 0.78)',
                  fontFamily: 'var(--font-mono)',
                  fontSize: '11.5px',
                  lineHeight: 1.45,
                }}
              >
                {thinkingHud.toolCall && (
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: '6px',
                      color: 'var(--accent, #00ffa3)',
                      fontWeight: 600,
                      overflowWrap: 'anywhere',
                    }}
                  >
                    <span>{thinkingHud.toolCall}</span>
                  </div>
                )}

                <div
                  style={{
                    display: 'flex',
                    alignItems: 'flex-start',
                    justifyContent: 'space-between',
                    gap: '10px',
                    color: 'var(--accent-secondary, #38bdf8)',
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px', minWidth: 0, flexWrap: 'wrap' }}>
                    <span className="state-indicator thinking" style={{ flexShrink: 0 }} />
                    {thinkingHud.stepProgress && (
                      <span
                        style={{
                          padding: '1px 6px',
                          borderRadius: '5px',
                          background: 'rgba(56, 189, 248, 0.14)',
                          border: '1px solid rgba(56, 189, 248, 0.32)',
                          fontSize: '10.5px',
                          fontWeight: 700,
                          color: 'var(--accent-secondary, #38bdf8)',
                        }}
                      >
                        {thinkingHud.stepProgress}
                      </span>
                    )}
                    <span style={{ color: 'var(--text-primary, #e2e8f0)', overflowWrap: 'anywhere' }}>
                      {thinkingHud.thoughtPreview || `${activeSession} is executing tools / reasoning...`}
                    </span>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '6px', flexShrink: 0 }}>
                    {thinkingHud.elapsed && (
                      <span
                        style={{
                          flexShrink: 0,
                          padding: '1px 7px',
                          borderRadius: '999px',
                          border: '1px solid var(--border-hairline, rgba(255,255,255,0.12))',
                          background: 'rgba(255, 255, 255, 0.04)',
                          color: 'var(--text-muted, #94a3b8)',
                          fontSize: '10px',
                        }}
                      >
                        {thinkingHud.elapsed}
                      </span>
                    )}
                    {onInterruptSession && (
                      <button
                        type="button"
                        className="subbar-util-btn chat-gate-reject-btn"
                        style={{ height: '22px', padding: '0 8px', fontSize: '10px' }}
                        onClick={() => onInterruptSession()}
                        title="Cancel / Interrupt active turn (Esc)"
                      >
                        CANCEL (ESC)
                      </button>
                    )}
                  </div>
                </div>

                {thinkingHud.checklist.length > 0 && (
                  <div
                    style={{
                      display: 'flex',
                      flexDirection: 'column',
                      gap: '3px',
                      paddingTop: '4px',
                      borderTop: '1px dashed rgba(255, 255, 255, 0.08)',
                    }}
                  >
                    {thinkingHud.checklist.map((step, sIdx) => {
                      const rowColor =
                        step.status === 'done'
                          ? 'var(--accent, #00ffa3)'
                          : step.status === 'in_progress'
                            ? 'var(--accent-secondary, #38bdf8)'
                            : step.status === 'failed'
                              ? '#f87171'
                              : 'var(--text-muted, #64748b)';
                      return (
                        <div
                          key={`${sIdx}-${step.title}`}
                          style={{
                            display: 'flex',
                            alignItems: 'baseline',
                            gap: '6px',
                            color: rowColor,
                            fontWeight: step.status === 'in_progress' ? 700 : 400,
                          }}
                        >
                          <span
                            style={{
                              width: '16px',
                              flexShrink: 0,
                              color: 'var(--text-muted, #64748b)',
                              textAlign: 'right',
                            }}
                          >
                            {sIdx === 0 ? '⎿' : ''}
                          </span>
                          <span style={{ width: '12px', flexShrink: 0, textAlign: 'center' }}>{step.symbol}</span>
                          <span
                            style={{
                              color:
                                step.status === 'in_progress'
                                  ? 'var(--text-primary, #f8fafc)'
                                  : rowColor,
                              overflowWrap: 'anywhere',
                            }}
                          >
                            {step.title}
                          </span>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            ) : (
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px', fontFamily: 'var(--font-mono)', fontSize: '11px', color: 'var(--accent-secondary)', flexWrap: 'wrap' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <span className="state-indicator thinking" />
                  <span>{activeSession} is executing tools / reasoning...</span>
                </div>
                {onInterruptSession && (
                  <button
                    type="button"
                    className="subbar-util-btn chat-gate-reject-btn"
                    style={{ height: '22px', padding: '0 8px', fontSize: '10px' }}
                    onClick={() => onInterruptSession()}
                    title="Cancel / Interrupt active turn (Esc)"
                  >
                    CANCEL (ESC)
                  </button>
                )}
              </div>
            )
          )}

          {bgTasksModel && (
            <div
              data-testid="bg-tasks-strip"
              style={{
                display: 'flex',
                flexDirection: 'column',
                gap: '5px',
                padding: '8px 11px',
                borderRadius: '10px',
                border: '1px solid rgba(148, 163, 184, 0.24)',
                background: 'rgba(15, 23, 42, 0.55)',
                fontFamily: 'var(--font-mono)',
                fontSize: '11px',
                lineHeight: 1.4,
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: '7px', color: 'var(--text-secondary)', fontWeight: 600 }}>
                <span
                  style={{
                    width: '7px',
                    height: '7px',
                    borderRadius: '999px',
                    background: 'var(--accent, #00ffa3)',
                    flexShrink: 0,
                  }}
                />
                <span>
                  {bgTasksModel.count === 1 ? 'BACKGROUND TASK RUNNING' : `${bgTasksModel.count} BACKGROUND TASKS RUNNING`}
                </span>
              </div>
              {bgTasksModel.tasks.map((task, tIdx) => (
                <div
                  key={`${tIdx}-${task.startedAt}-${task.label}`}
                  style={{ display: 'flex', alignItems: 'baseline', gap: '7px', color: 'var(--text-muted)', overflowWrap: 'anywhere' }}
                >
                  {task.startedAt && (
                    <span style={{ color: 'var(--accent, #00ffa3)', flexShrink: 0 }}>[{task.startedAt}]</span>
                  )}
                  <span style={{ color: 'var(--text-primary)' }}>{task.label}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {isScrolledUp && (
        <button
          type="button"
          className={`hop-bottom-fab ${hasUnseenBelow ? 'has-unseen' : ''}`}
          style={fleetItem?.status === 'WAITING' ? { bottom: '58px' } : undefined}
          onClick={hopToBottom}
          title="Hop to bottom of session"
          aria-label="Hop to bottom of session"
        >
          <Icon name="arrowDown" size={14} />
          {hasUnseenBelow && <span>NEW</span>}
        </button>
      )}

      {fleetItem?.status === 'WAITING' && (() => {
        const gateModel = resolveGateBannerModel(fleetItem);
        if (!gateModel) return null;
        const hasOptionCards = Array.isArray(gateModel.optionCards) && gateModel.optionCards.length > 0;
        const showWriteInInput = Boolean(gateModel.writeInActive || writeInOpen);
        const submitWriteInAnswer = () => {
          const trimmed = writeInText.trim();
          if (!trimmed) return;
          if (onPasteText) {
            onPasteText(trimmed, { submit: true });
          } else {
            onSendRawCommand?.(`${trimmed}\r`);
          }
          setWriteInText('');
          setWriteInOpen(false);
          onGateActionSent?.();
        };
        const cancelWriteInAnswer = () => {
          onSendRawCommand?.('\x1b');
          setWriteInText('');
          setWriteInOpen(false);
          onGateActionSent?.();
        };
        return (
          <div className={`chat-gate-banner ${hasOptionCards ? 'has-option-cards' : ''}`}>
            <div className="chat-gate-content">
              <div className="chat-gate-header">
                <Icon name="alert" size={14} />
                <span className="chat-gate-kicker">{gateModel.title}</span>
              </div>
              <div className="chat-gate-question">{gateModel.question}</div>
              {gateModel.details.length > 0 && (
                <div className="chat-gate-details">
                  {gateModel.details.map((line, i) => (
                    <div key={`${i}-${line}`} className="chat-gate-detail-line">
                      {line}
                    </div>
                  ))}
                </div>
              )}
              {hasOptionCards && !showWriteInInput && (
                <div className="chat-gate-option-list" role="group" aria-label={gateModel.title}>
                  {gateModel.optionCards.map((opt) => (
                    <button
                      key={opt.id}
                      type="button"
                      disabled={Boolean(opt.disabled)}
                      className={`chat-gate-option-btn ${opt.selected ? 'is-selected' : ''} ${opt.checked ? 'is-checked' : ''}`}
                      onClick={() => {
                        if (opt.disabled) return;
                        if (opt.isWriteIn) {
                          if (!gateModel.writeInActive) {
                            onSendRawCommand?.(opt.payload);
                            onGateActionSent?.();
                          }
                          setWriteInOpen(true);
                          return;
                        }
                        onSendRawCommand?.(opt.payload);
                        onGateActionSent?.();
                      }}
                    >
                      <span className="chat-gate-opt-key">{opt.key}</span>
                      {gateModel.multiSelect && !opt.isWriteIn && (
                        <span className="chat-gate-opt-check" aria-hidden="true">
                          {opt.checked ? '[✓]' : '[ ]'}
                        </span>
                      )}
                      <span className="chat-gate-opt-copy">
                        <span className="chat-gate-opt-label">{opt.label}</span>
                        {opt.description && (
                          <span className="chat-gate-opt-desc">{opt.description}</span>
                        )}
                      </span>
                    </button>
                  ))}
                </div>
              )}
              {showWriteInInput && (
                <div className="chat-gate-writein-row">
                  <input
                    type="text"
                    className="chat-gate-writein-input"
                    placeholder="Type custom answer and press Enter..."
                    value={writeInText}
                    autoFocus
                    onChange={(e) => setWriteInText(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        e.preventDefault();
                        submitWriteInAnswer();
                      } else if (e.key === 'Escape') {
                        e.preventDefault();
                        cancelWriteInAnswer();
                      }
                    }}
                  />
                  <button
                    type="button"
                    className="neon-cta-btn"
                    style={{ height: '28px', padding: '0 10px', fontSize: '10.5px' }}
                    disabled={!writeInText.trim()}
                    onClick={submitWriteInAnswer}
                  >
                    SEND
                  </button>
                  <button
                    type="button"
                    className="subbar-util-btn chat-gate-reject-btn"
                    style={{ height: '28px', padding: '0 10px', fontSize: '10.5px' }}
                    onClick={cancelWriteInAnswer}
                  >
                    CANCEL
                  </button>
                </div>
              )}
            </div>
            <div className="chat-gate-actions">
              {gateModel.actions.map((act) => (
                <button
                  key={act.id}
                  type="button"
                  className={
                    act.variant === 'primary'
                      ? 'neon-cta-btn'
                      : act.variant === 'danger'
                        ? 'subbar-util-btn chat-gate-reject-btn'
                        : 'subbar-util-btn active'
                  }
                  style={{ height: '27px', padding: '0 10px', fontSize: '10.5px' }}
                  onClick={() => {
                    onSendRawCommand?.(act.payload);
                    onGateActionSent?.();
                  }}
                >
                  {act.label}
                </button>
              ))}
              <button
                type="button"
                className="subbar-util-btn"
                style={{ height: '27px', padding: '0 10px', fontSize: '10.5px' }}
                onClick={onSwitchToTerminal}
              >
                OPEN RAW TERM
              </button>
            </div>
          </div>
        );
      })()}
    </div>
  );
}
