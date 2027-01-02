import { useCallback, useEffect, useRef, useState } from 'react';
import { getAgentColor, resolveTabAgentInfo } from '../agentColors';
import {
  ingestHudPayload,
  pruneExpiredHudMap,
  resolveHudForTarget,
} from '../browserHudUtils';
import { resolveBrowserKeyAction } from '../browserKeyUtils';
import {
  isReopenClosedTabShortcut,
  popRecentlyClosedTab,
  pushRecentlyClosedTab,
} from '../browserTabHistoryUtils';
import {
  clampContextMenuPosition,
  describeBlankBrowserTabState,
  describeDownloadEvent,
  isBlankBrowserTabUrl,
  resolveDownloadDirPresets,
  resolveScreencastFrameSrc,
  shouldAutoEnableOperatorControl,
  shouldHandleDocumentPaste,
  shouldReadClipboardFallback,
} from '../browserFrameUtils';
import { computeBrowserWsReconnectDelay } from '../asyncSessionGuards';
import {
  clampFloatingMenuPosition,
  downloadWorkspacePath,
  extractLocalPathFromBrowserUrl,
  handleTabAuxClose,
  isFilePreviewUrl,
  mintAndOpenInLocalBrowser,
  preventMiddleClickAutoscroll,
  revealFileOnHostPc,
} from '../fileContextUtils';
import {
  getOtherClosableTabIds,
  getOtherMutableTabIds,
  getRightClosableTabIds,
  resolveNewTabUrl,
  resolveTabSpeakerUi,
  toggleTabMutedInList,
  toggleTabPinnedInList,
} from '../browserTabAudioUtils';
import Icon from './Icons';

export default function BrowserPane({
  isOpen,
  splitMode,
  apiToken,
  activeSession = '',
  preferredTargetId = '',
  fleet = [],
  onAttachToComposer,
  onSendSessionCommand,
  onActiveTargetChange,
  onToggleSplitMode,
  onClose,
  requestedUrl = null,
  onOpenFileInExplorer,
}) {
  const [daemonRunning, setDaemonRunning] = useState(false);
  const [startingDaemon, setStartingDaemon] = useState(false);
  const [isHeadless, setIsHeadless] = useState(true);
  const [hasDisplay, setHasDisplay] = useState(true);
  const [cleanSignIn, setCleanSignIn] = useState({ active: false, pid: 0, url: '' });
  const [switchingWindowMode, setSwitchingWindowMode] = useState(false);
  const [tabs, setTabs] = useState([]);
  const [favorites, setFavorites] = useState([]);
  const [activeTargetId, setActiveTargetId] = useState('');
  const [addressInput, setAddressInput] = useState('');
  const [controlMode, setControlMode] = useState(false);
  const [showTextBar, setShowTextBar] = useState(false);
  const [quickText, setQuickText] = useState('');
  const [statusMsg, setStatusMsg] = useState('');
  const [hudByTarget, setHudByTarget] = useState({});
  const [sendContinueOnResume, setSendContinueOnResume] = useState(true);
  const [resumingLease, setResumingLease] = useState(false);
  const [extFlash, setExtFlash] = useState(false);
  const [shotFlash, setShotFlash] = useState(false);
  const [shotFullPage, setShotFullPage] = useState(false);
  const [showDownloadsPopover, setShowDownloadsPopover] = useState(false);
  const [downloads, setDownloads] = useState([]);
  const [dismissedDownloadIds, setDismissedDownloadIds] = useState([]);
  const [downloadNotice, setDownloadNotice] = useState(null);
  const [browserSettings, setBrowserSettings] = useState(null);
  const [showDownloadSettingsModal, setShowDownloadSettingsModal] = useState(false);
  const [downloadDirInput, setDownloadDirInput] = useState('');
  const [savingDownloadSettings, setSavingDownloadSettings] = useState(false);
  const [downloadSettingsError, setDownloadSettingsError] = useState('');
  const [draggingTabId, setDraggingTabId] = useState('');
  const [dragOverTabId, setDragOverTabId] = useState('');
  const [stoppingDaemon, setStoppingDaemon] = useState(false);
  const [openFolderId, setOpenFolderId] = useState('');
  const [creatingFolder, setCreatingFolder] = useState(false);
  const [newFolderTitle, setNewFolderTitle] = useState('');
  const [editingFavItem, setEditingFavItem] = useState(null);
  const [draggingFavId, setDraggingFavId] = useState('');
  const [dragOverFavKey, setDragOverFavKey] = useState('');
  const [activeJsDialog, setActiveJsDialog] = useState(null);
  const [dialogPromptInput, setDialogPromptInput] = useState('');
  const [pendingFileChooser, setPendingFileChooser] = useState(null);
  const [uploadingChooserFiles, setUploadingChooserFiles] = useState(false);
  const [pickElementMode, setPickElementMode] = useState(false);
  const [pickFlash, setPickFlash] = useState(false);
  const [consoleErrors, setConsoleErrors] = useState([]);
  const [failedRequests, setFailedRequests] = useState([]);
  const [showErrorsPopover, setShowErrorsPopover] = useState(false);
  const [recentlyClosedTabs, setRecentlyClosedTabs] = useState([]);
  const [contextMenu, setContextMenu] = useState(null);
  const [tabContextMenu, setTabContextMenu] = useState(null);
  const lastHandledRequestedUrlSeqRef = useRef(0);
  const recentlyClosedRef = useRef([]);

  const canvasRef = useRef(null);
  const canvasStageWrapRef = useRef(null);
  const stageRef = useRef(null);
  const stageSizeRef = useRef({ width: 1280, height: 900 });
  const viewportMetaRef = useRef({ deviceWidth: 1280, deviceHeight: 900 });
  const wsRef = useRef(null);
  const activeTargetRef = useRef('');
  const closingIdsRef = useRef(new Set());
  const hudTimerRef = useRef(null);
  const lastMoveSentRef = useRef(0);
  const touchLastYRef = useRef(null);
  const lastCanvasPasteAtRef = useRef(0);
  const controlModeRef = useRef(controlMode);
  const daemonRunningRef = useRef(daemonRunning);
  const urlInputRef = useRef(null);
  const urlInputFocusedRef = useRef(false);
  const lastAutoSyncedSessionRef = useRef('');
  const preferredTargetIdRef = useRef(preferredTargetId);
  const activeSessionPropRef = useRef(activeSession);
  const fleetPropRef = useRef(fleet);
  const onActiveTargetChangeRef = useRef(onActiveTargetChange);
  onActiveTargetChangeRef.current = onActiveTargetChange;
  controlModeRef.current = controlMode;
  daemonRunningRef.current = daemonRunning;

  useEffect(() => {
    preferredTargetIdRef.current = preferredTargetId;
  }, [preferredTargetId]);

  useEffect(() => {
    activeSessionPropRef.current = activeSession;
  }, [activeSession]);

  useEffect(() => {
    fleetPropRef.current = fleet;
  }, [fleet]);

  const measureStageSize = useCallback(() => {
    const el = stageRef.current;
    if (!el) return stageSizeRef.current;
    const rect = el.getBoundingClientRect();
    const w = Math.round(rect.width);
    const h = Math.round(rect.height);
    if (w >= 320 && h >= 200) {
      stageSizeRef.current = { width: w, height: h };
    }
    return stageSizeRef.current;
  }, []);

  useEffect(() => {
    activeTargetRef.current = activeTargetId;
  }, [activeTargetId]);

  const showHud = useCallback((hud) => {
    if (!hud || typeof hud !== 'object') return;
    setHudByTarget((prev) => ingestHudPayload(prev, hud, Date.now()));
    if (hudTimerRef.current) clearTimeout(hudTimerRef.current);
    hudTimerRef.current = setTimeout(() => {
      setHudByTarget((prev) => pruneExpiredHudMap(prev, Date.now(), 4500));
    }, 4600);
  }, []);

  const refreshStatus = useCallback(async () => {
    try {
      const curTarget = activeTargetRef.current;
      const statusUrl = curTarget
        ? `/api/browser/status?target_id=${encodeURIComponent(curTarget)}`
        : '/api/browser/status';
      const res = await fetch(statusUrl);
      if (!res.ok) return null;
      const data = await res.json();
      setDaemonRunning(Boolean(data.running));
      if (typeof data.headless === 'boolean') setIsHeadless(data.headless);
      if (typeof data.has_display === 'boolean') setHasDisplay(data.has_display);
      if (data.clean_signin && typeof data.clean_signin === 'object') {
        setCleanSignIn(data.clean_signin);
      }
      if (Array.isArray(data.favorites)) {
        setFavorites(data.favorites);
      }
      const rawTabs = Array.isArray(data.tabs) ? data.tabs : [];
      const nextTabs = rawTabs.filter((t) => !closingIdsRef.current.has(t.id));
      setTabs(nextTabs);
      if (data.hud) showHud(data.hud);
      if (nextTabs.length > 0) {
        const cur = activeTargetRef.current;
        const found = nextTabs.find((t) => t.id === cur) || nextTabs[0];
        if (found.id !== cur) {
          activeTargetRef.current = found.id;
          setActiveTargetId(found.id);
        }
        if (!urlInputFocusedRef.current) {
          setAddressInput((prev) => (found.id !== cur ? found.url || '' : prev || found.url || ''));
        }
      } else {
        setConsoleErrors([]);
        setFailedRequests([]);
        setShowErrorsPopover(false);
      }
      return data;
    } catch {
      return null;
    }
  }, [showHud]);

  const isOpenRef = useRef(isOpen);
  isOpenRef.current = isOpen;
  const wsReconnectTimerRef = useRef(null);
  const wsReconnectAttemptRef = useRef(0);

  const connectScreencast = useCallback(
    (targetIdToAttach = '') => {
      const token =
        apiToken ||
        localStorage.getItem('aim-token') ||
        '';
      if (!token) return;
      if (wsReconnectTimerRef.current) {
        clearTimeout(wsReconnectTimerRef.current);
        wsReconnectTimerRef.current = null;
      }
      if (wsRef.current) {
        const prev = wsRef.current;
        wsRef.current = null;
        try {
          prev._disposed = true;
          prev.close();
        } catch {}
      }

      const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const socket = new WebSocket(`${proto}//${window.location.host}/ws/browser`);
      wsRef.current = socket;

      socket.onopen = () => {
        wsReconnectAttemptRef.current = 0;
        const dims = measureStageSize();
        socket.send(
          JSON.stringify({
            type: 'auth',
            token,
            target_id: targetIdToAttach || activeTargetRef.current || '',
            width: dims.width,
            height: dims.height,
          })
        );
      };

      socket.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          if (msg.type === 'ready') {
            setDaemonRunning(true);
            setStatusMsg('');
            if (msg.target_id) {
              activeTargetRef.current = msg.target_id;
              setActiveTargetId(msg.target_id);
            }
            if (msg.url !== undefined && !urlInputFocusedRef.current) {
              setAddressInput(msg.url);
            }
            refreshStatus();
          } else if (msg.type === 'daemon_offline') {
            setDaemonRunning(false);
            setStatusMsg('Browser daemon stopped — tap Launch Browser to start.');
          } else if (msg.type === 'navigated') {
            if (!msg.target_id || msg.target_id === activeTargetRef.current) {
              if (msg.url && !urlInputFocusedRef.current) setAddressInput(msg.url);
            }
            refreshStatus();
          } else if (msg.type === 'hud' && msg.hud) {
            showHud(msg.hud);
          } else if (msg.type === 'leases_updated') {
            refreshStatus();
          } else if (msg.type === 'js_dialog' && msg.dialog) {
            if (!msg.target_id || msg.target_id === activeTargetRef.current) {
              setActiveJsDialog(msg.dialog);
              setDialogPromptInput(msg.dialog.defaultPrompt || '');
            }
          } else if (msg.type === 'js_dialog_closed') {
            setActiveJsDialog(null);
            setDialogPromptInput('');
          } else if (msg.type === 'file_chooser') {
            if (!msg.target_id || msg.target_id === activeTargetRef.current) {
              setPendingFileChooser({
                mode: msg.mode || 'selectSingle',
                backend_node_id: msg.backend_node_id,
              });
              fetchDownloads();
            }
          } else if (msg.type === 'file_chooser_resolved') {
            setPendingFileChooser(null);
            setStatusMsg(`Attached ${msg.count || 1} file(s) to browser upload.`);
            setTimeout(() => setStatusMsg(''), 2200);
          } else if (msg.type === 'download_event') {
            const desc = describeDownloadEvent(msg);
            if (desc) {
              setDownloadNotice({
                ...desc,
                ts: Date.now(),
              });
              setStatusMsg(desc.message);
              if (desc.kind === 'completed') {
                setTimeout(() => setStatusMsg(''), 4000);
              }
            }
            fetchDownloads();
          } else if (msg.type === 'clipboard_copied') {
            if (msg.text && navigator.clipboard?.writeText) {
              navigator.clipboard.writeText(msg.text).catch(() => {});
              setStatusMsg(`Copied ${msg.text.length} char(s) to clipboard.`);
              setTimeout(() => setStatusMsg(''), 1800);
            }
          } else if (msg.type === 'context_probe_result') {
            setContextMenu((prev) => {
              if (!prev || (msg.request_id && prev.requestId !== msg.request_id)) return prev;
              return {
                ...prev,
                loading: false,
                isEditable: Boolean(msg.is_editable),
                hasSelection: Boolean(msg.has_selection),
                linkHref: String(msg.link_href || ''),
                imageSrc: String(msg.image_src || ''),
              };
            });
          } else if (msg.type === 'tab_telemetry') {
            if (!msg.target_id || !activeTargetRef.current || msg.target_id === activeTargetRef.current) {
              setConsoleErrors(Array.isArray(msg.console_errors) ? msg.console_errors : []);
              setFailedRequests(Array.isArray(msg.failed_requests) ? msg.failed_requests : []);
            }
          } else if (msg.type === 'element_inspected') {
            if (msg.path) {
              const originSession = activeSessionPropRef.current || '';
              onAttachToComposer?.(
                {
                  id: `${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
                  filename: msg.filename,
                  path: msg.path,
                  dims: msg.element?.selector || msg.size || 'DOM',
                  url: msg.element?.url || 'dom-inspector',
                },
                originSession
              );
              setPickFlash(true);
              setTimeout(() => setPickFlash(false), 1500);
              setStatusMsg(`Picked ${msg.element?.selector || 'element'} -> Composer`);
              setTimeout(() => setStatusMsg(''), 2200);
            }
          } else if (msg.type === 'error') {
            setStatusMsg(msg.message || 'Browser error');
          } else if (msg.type === 'frame' && msg.data) {
            if (msg.target_id && activeTargetRef.current && msg.target_id !== activeTargetRef.current) {
              return;
            }
            const meta = msg.metadata || {};
            const dw = Number(meta.deviceWidth) || 1280;
            const dh = Number(meta.deviceHeight) || 800;
            viewportMetaRef.current = { deviceWidth: dw, deviceHeight: dh };

            const canvas = canvasRef.current;
            if (!canvas) return;
            const frameSrc = resolveScreencastFrameSrc(msg.data);
            if (!frameSrc) return;
            const img = new Image();
            img.onload = () => {
              if (!canvasRef.current) return;
              if (canvasRef.current.width !== dw || canvasRef.current.height !== dh) {
                canvasRef.current.width = dw;
                canvasRef.current.height = dh;
              }
              const ctx = canvasRef.current.getContext('2d');
              if (ctx) ctx.drawImage(img, 0, 0, dw, dh);
            };
            img.src = frameSrc;
          }
        } catch {
          /* ignore malformed frame */
        }
      };

      socket.onclose = (ev) => {
        if (wsRef.current === socket) {
          wsRef.current = null;
        }
        if (socket._disposed || !isOpenRef.current || ev?.code === 1008 || ev?.code === 4003) {
          return;
        }
        const nextAttempt = wsReconnectAttemptRef.current + 1;
        const delayMs = computeBrowserWsReconnectDelay(nextAttempt);
        if (delayMs !== null) {
          wsReconnectAttemptRef.current = nextAttempt;
          wsReconnectTimerRef.current = setTimeout(() => {
            wsReconnectTimerRef.current = null;
            if (isOpenRef.current) {
              connectScreencast(activeTargetRef.current || '');
            }
          }, delayMs);
        }
      };
    },
    [apiToken, measureStageSize, refreshStatus, showHud]
  );

  const sendWs = (payload) => {
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify(payload));
    }
  };

  const handleSelectTab = useCallback(
    (tab, opts = {}) => {
      if (!tab?.id) return;
      setActiveJsDialog(null);
      setPendingFileChooser(null);
      setConsoleErrors([]);
      setFailedRequests([]);
      setShowErrorsPopover(false);
      setContextMenu(null);
      setTabContextMenu(null);
      setActiveTargetId(tab.id);
      activeTargetRef.current = tab.id;
      setAddressInput(tab.url || '');
      if (opts.persist !== false) {
        onActiveTargetChangeRef.current?.(tab.id, activeSessionPropRef.current);
      }
      const dims = measureStageSize();
      if (wsRef.current?.readyState === WebSocket.OPEN) {
        wsRef.current.send(
          JSON.stringify({ type: 'switch_target', target_id: tab.id, width: dims.width, height: dims.height })
        );
      } else {
        connectScreencast(tab.id);
      }
      if (controlModeRef.current && !urlInputFocusedRef.current && typeof window !== 'undefined') {
        window.requestAnimationFrame?.(() => {
          canvasRef.current?.focus({ preventScroll: true });
        });
      }
    },
    [connectScreencast, measureStageSize]
  );

  // Auto-focus active session's associated/leased tab when switching nodes while leaving
  // the current tab untouched if the newly selected session has no associated tab (#260, #261).
  useEffect(() => {
    if (!isOpen || tabs.length === 0 || !activeSession) return;
    const syncKey = `${activeSession}:${preferredTargetId}`;
    if (lastAutoSyncedSessionRef.current === syncKey) return;

    const byId = preferredTargetId ? tabs.find((t) => t.id === preferredTargetId) : null;
    const byOwner =
      byId ||
      tabs.find((t) => {
        const tHud = resolveHudForTarget(hudByTarget, null, t.id);
        const info = resolveTabAgentInfo(t, tHud, fleet);
        return info?.agentKey && info.agentKey.toLowerCase() === activeSession.toLowerCase();
      });

    lastAutoSyncedSessionRef.current = syncKey;
    if (byOwner && byOwner.id !== activeTargetRef.current) {
      handleSelectTab(byOwner, { persist: false });
    }
  }, [isOpen, tabs, activeSession, preferredTargetId, hudByTarget, fleet, handleSelectTab]);

  // Zero CPU / bandwidth when pane is closed; keep /ws/browser open across session switches (#261)
  useEffect(() => {
    if (!isOpen) {
      lastAutoSyncedSessionRef.current = '';
      wsReconnectAttemptRef.current = 0;
      if (wsReconnectTimerRef.current) {
        clearTimeout(wsReconnectTimerRef.current);
        wsReconnectTimerRef.current = null;
      }
      if (wsRef.current) {
        const prev = wsRef.current;
        wsRef.current = null;
        try {
          prev._disposed = true;
          prev.close();
        } catch {}
      }
      return undefined;
    }

    let cancelled = false;
    (async () => {
      const st = await refreshStatus();
      if (!cancelled && st?.running) {
        const curSess = activeSessionPropRef.current;
        const curPref = preferredTargetIdRef.current;
        const curFleet = fleetPropRef.current;
        const ownerTab =
          curSess && Array.isArray(st.tabs)
            ? st.tabs.find((t) => {
                const tHud = resolveHudForTarget({}, st.hud || null, t.id);
                const info = resolveTabAgentInfo(t, tHud, curFleet);
                return info?.agentKey && info.agentKey.toLowerCase() === curSess.toLowerCase();
              })
            : null;
        const pref =
          (curPref && st.tabs?.find((t) => t.id === curPref)?.id) ||
          ownerTab?.id ||
          (activeTargetRef.current && st.tabs?.find((t) => t.id === activeTargetRef.current)?.id) ||
          st.tabs?.[0]?.id ||
          '';
        connectScreencast(pref);
      }
    })();

    const poll = setInterval(() => {
      refreshStatus();
      if (wsRef.current?.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({ type: 'ping' }));
      }
    }, 6000);

    return () => {
      cancelled = true;
      clearInterval(poll);
      if (hudTimerRef.current) clearTimeout(hudTimerRef.current);
      if (wsReconnectTimerRef.current) {
        clearTimeout(wsReconnectTimerRef.current);
        wsReconnectTimerRef.current = null;
      }
      if (wsRef.current) {
        const prev = wsRef.current;
        wsRef.current = null;
        try {
          prev._disposed = true;
          prev.close();
        } catch {}
      }
    };
  }, [isOpen, connectScreencast, refreshStatus]);

  // Dynamically match Chromium viewport height & width to the full split/full pane stage (#249)
  useEffect(() => {
    if (!isOpen || !stageRef.current || typeof ResizeObserver === 'undefined') return undefined;
    let resizeTimer = null;
    const observer = new ResizeObserver((entries) => {
      const entry = entries[0];
      if (!entry) return;
      const w = Math.round(entry.contentRect.width);
      const h = Math.round(entry.contentRect.height);
      if (w < 320 || h < 200) return;
      const prev = stageSizeRef.current;
      if (Math.abs(w - prev.width) < 4 && Math.abs(h - prev.height) < 4) return;
      stageSizeRef.current = { width: w, height: h };
      if (resizeTimer) clearTimeout(resizeTimer);
      resizeTimer = setTimeout(() => {
        if (wsRef.current?.readyState === WebSocket.OPEN) {
          wsRef.current.send(JSON.stringify({ type: 'resize_viewport', width: w, height: h }));
        }
      }, 100);
    });
    observer.observe(stageRef.current);
    return () => {
      if (resizeTimer) clearTimeout(resizeTimer);
      observer.disconnect();
    };
  }, [isOpen, daemonRunning, splitMode]);

  const handleStartBrowser = async () => {
    setStartingDaemon(true);
    setStatusMsg('Starting headless loopback Chromium CDP...');
    try {
      const startUrl = addressInput || resolveNewTabUrl(browserSettings, '') || 'https://example.com';
      const res = await fetch('/api/browser/start', {
        method: 'POST',
        headers: authHeaders(),
        body: JSON.stringify({ mode: 'auto', url: startUrl === 'about:blank' ? 'https://example.com' : startUrl }),
      });
      const data = await res.json();
      if (!res.ok) {
        setStatusMsg(data.detail || 'Failed to start browser');
        return;
      }
      setDaemonRunning(true);
      setTabs(data.tabs || []);
      const tid = data.tabs?.[0]?.id || '';
      setActiveTargetId(tid);
      setStatusMsg('');
      connectScreencast(tid);
    } catch (err) {
      setStatusMsg(`Start failed: ${err.message}`);
    } finally {
      setStartingDaemon(false);
    }
  };

  const handleNewTab = async (initialUrl = '') => {
    try {
      const targetUrl = resolveNewTabUrl(browserSettings, initialUrl);
      const res = await fetch('/api/browser/tabs', {
        method: 'POST',
        headers: authHeaders(),
        body: JSON.stringify({ url: targetUrl, lease: '', background: false }),
      });
      if (!res.ok) return;
      const data = await res.json();
      if (data.tabs) setTabs(data.tabs.filter((t) => !closingIdsRef.current.has(t.id)));
      if (browserSettings?.auto_control_operator_tabs !== false) {
        setControlMode(true);
      }
      if (data.tab?.id) {
        const createdUrl = data.tab.url || targetUrl;
        handleSelectTab({ id: data.tab.id, url: createdUrl });
        if (targetUrl === 'about:blank') {
          urlInputFocusedRef.current = true;
          setAddressInput('');
          setTimeout(() => {
            urlInputRef.current?.focus();
          }, 20);
        }
      }
    } catch {}
  };

  const detachActiveViewportStream = () => {
    if (wsReconnectTimerRef.current) {
      clearTimeout(wsReconnectTimerRef.current);
      wsReconnectTimerRef.current = null;
    }
    if (wsRef.current) {
      const prev = wsRef.current;
      wsRef.current = null;
      try {
        prev._disposed = true;
        prev.close();
      } catch {}
    }
    setConsoleErrors([]);
    setFailedRequests([]);
    setShowErrorsPopover(false);
    setActiveJsDialog(null);
    setPendingFileChooser(null);
    setActiveTargetId('');
    activeTargetRef.current = '';
  };

  const recordClosedTab = useCallback((closedTab) => {
    setRecentlyClosedTabs((prev) => {
      const next = pushRecentlyClosedTab(prev, closedTab);
      recentlyClosedRef.current = next;
      return next;
    });
  }, []);

  const handleToggleTabMute = async (e, tab) => {
    e?.stopPropagation?.();
    if (!tab?.id) return;
    const nextMuted = !Boolean(tab.muted);
    setTabs((prev) => toggleTabMutedInList(prev, tab.id, nextMuted));
    try {
      const res = await fetch(`/api/browser/tabs/${encodeURIComponent(tab.id)}/mute`, {
        method: 'POST',
        headers: authHeaders(),
        body: JSON.stringify({ muted: nextMuted }),
      });
      if (res.ok) {
        const data = await res.json();
        setTabs((prev) => toggleTabMutedInList(prev, tab.id, Boolean(data?.muted)));
      } else {
        setTabs((prev) => toggleTabMutedInList(prev, tab.id, !nextMuted));
      }
    } catch {
      setTabs((prev) => toggleTabMutedInList(prev, tab.id, !nextMuted));
    }
  };

  const handleMuteOtherTabs = async (tab) => {
    if (!tab?.id) return;
    const otherIds = getOtherMutableTabIds(tabs, tab.id);
    if (otherIds.length === 0) return;
    setTabs((prev) => prev.map((t) => (otherIds.includes(t.id) ? { ...t, muted: true } : t)));
    await Promise.all(
      otherIds.map((tid) =>
        fetch(`/api/browser/tabs/${encodeURIComponent(tid)}/mute`, {
          method: 'POST',
          headers: authHeaders(),
          body: JSON.stringify({ muted: true }),
        }).catch(() => {})
      )
    );
    setStatusMsg(`Muted ${otherIds.length} other tab(s).`);
    setTimeout(() => setStatusMsg(''), 2000);
  };

  const handleToggleTabPin = async (tab) => {
    if (!tab?.id) return;
    const nextPinned = !Boolean(tab.pinned);
    setTabs((prev) => toggleTabPinnedInList(prev, tab.id, nextPinned));
    try {
      const res = await fetch(`/api/browser/tabs/${encodeURIComponent(tab.id)}/pin`, {
        method: 'POST',
        headers: authHeaders(),
        body: JSON.stringify({ pinned: nextPinned }),
      });
      if (res.ok) {
        const data = await res.json();
        if (Array.isArray(data?.tabs)) {
          setTabs(data.tabs.filter((t) => !closingIdsRef.current.has(t.id)));
        }
      } else {
        setTabs((prev) => toggleTabPinnedInList(prev, tab.id, !nextPinned));
      }
    } catch {
      setTabs((prev) => toggleTabPinnedInList(prev, tab.id, !nextPinned));
    }
  };

  const handleReloadTab = async (tab) => {
    if (!tab?.id) return;
    try {
      const res = await fetch(`/api/browser/tabs/${encodeURIComponent(tab.id)}/reload`, {
        method: 'POST',
        headers: authHeaders(),
      });
      if (res.ok) {
        setStatusMsg(`Reloading ${tab.title || 'tab'}...`);
        setTimeout(() => setStatusMsg(''), 1800);
      }
    } catch {}
  };

  const handleDuplicateTab = async (tab) => {
    if (!tab) return;
    await handleNewTab(tab.url || 'about:blank');
  };

  const handleCopyTabUrl = (tab) => {
    const url = String(tab?.url || '').trim();
    if (!url) return;
    navigator.clipboard?.writeText?.(url).catch(() => {});
    setStatusMsg('Copied tab URL to clipboard.');
    setTimeout(() => setStatusMsg(''), 1800);
  };

  const handleBookmarkTab = async (tab) => {
    const url = String(tab?.url || '').trim();
    if (!url || url === 'about:blank') return;
    try {
      const res = await fetch('/api/browser/favorites', {
        method: 'POST',
        headers: authHeaders(),
        body: JSON.stringify({ url, title: tab.title || '', folderId: '' }),
      });
      if (res.ok) {
        const data = await res.json();
        if (Array.isArray(data?.favorites)) setFavorites(data.favorites);
        setStatusMsg(`Bookmarked ${tab.title || url}`);
        setTimeout(() => setStatusMsg(''), 2000);
      }
    } catch {}
  };

  const handleCloseMultipleTabs = async (tabIds = []) => {
    const ids = (tabIds || []).filter((id) => {
      const found = tabs.find((t) => t.id === id);
      return found && !found.pinned;
    });
    if (ids.length === 0) return;
    const idSet = new Set(ids);
    tabs.filter((t) => idSet.has(t.id)).forEach((t) => recordClosedTab(t));
    ids.forEach((id) => closingIdsRef.current.add(id));
    const remaining = tabs.filter((t) => !idSet.has(t.id));
    setTabs(remaining);
    if (idSet.has(activeTargetId)) {
      if (remaining.length > 0) {
        handleSelectTab(remaining[0]);
      } else {
        detachActiveViewportStream();
        setAddressInput('');
      }
    }
    try {
      for (const tid of ids) {
        await fetch(`/api/browser/tabs/${encodeURIComponent(tid)}`, {
          method: 'DELETE',
          headers: authHeaders(),
        }).catch(() => {});
      }
      await refreshStatus();
    } finally {
      setTimeout(() => {
        ids.forEach((id) => closingIdsRef.current.delete(id));
      }, 4000);
    }
  };

  const handleCloseTab = async (e, tabId) => {
    e?.stopPropagation?.();
    const closingObj = tabs.find((t) => t.id === tabId);
    if (closingObj?.pinned) return;
    if (closingObj) recordClosedTab(closingObj);
    closingIdsRef.current.add(tabId);
    const closedIdx = tabs.findIndex((t) => t.id === tabId);
    const optimisticRemaining = tabs.filter((t) => t.id !== tabId);
    setTabs(optimisticRemaining);

    if (tabId === activeTargetId) {
      if (optimisticRemaining.length > 0) {
        const nextIdx = Math.min(Math.max(0, closedIdx), optimisticRemaining.length - 1);
        handleSelectTab(optimisticRemaining[nextIdx]);
      } else {
        detachActiveViewportStream();
        setAddressInput('');
      }
    }

    try {
      const res = await fetch(`/api/browser/tabs/${encodeURIComponent(tabId)}`, {
        method: 'DELETE',
        headers: authHeaders(),
      });
      if (res.ok) {
        const data = await res.json();
        const serverTabs = (data.tabs || []).filter((t) => t.id !== tabId && !closingIdsRef.current.has(t.id));
        setTabs(serverTabs);
        if (serverTabs.length === 0) {
          await refreshStatus();
        }
      }
    } catch {
      /* refreshStatus will reconcile if DELETE failed */
    } finally {
      setTimeout(() => {
        closingIdsRef.current.delete(tabId);
      }, 4000);
    }
  };

  const handleCloseAllTabs = async () => {
    if (tabs.length === 0) return;
    const closable = tabs.filter((t) => !t.pinned);
    if (closable.length === 0) {
      setStatusMsg('All open tabs are pinned — unpin a tab to close it.');
      setTimeout(() => setStatusMsg(''), 2200);
      return;
    }
    closable.forEach((t) => recordClosedTab(t));
    const prevIds = closable.map((t) => t.id);
    prevIds.forEach((id) => closingIdsRef.current.add(id));
    const keptPinned = tabs.filter((t) => t.pinned);
    setTabs(keptPinned);
    if (keptPinned.length > 0) {
      if (!keptPinned.some((t) => t.id === activeTargetId)) {
        handleSelectTab(keptPinned[0]);
      }
    } else {
      detachActiveViewportStream();
      setAddressInput('');
    }
    try {
      const res = await fetch('/api/browser/tabs/close-all', {
        method: 'POST',
        headers: authHeaders(),
        body: JSON.stringify({ keep_leased: false, keep_pinned: true }),
      });
      if (res.ok) {
        const data = await res.json();
        setDaemonRunning(Boolean(data.running));
        setTabs((data.tabs || []).filter((t) => !closingIdsRef.current.has(t.id)));
      }
    } catch {} finally {
      setTimeout(() => {
        prevIds.forEach((id) => closingIdsRef.current.delete(id));
      }, 4000);
    }
  };

  const handleReopenClosedTab = useCallback(async () => {
    const { reopened, nextStack } = popRecentlyClosedTab(recentlyClosedRef.current);
    if (!reopened?.url) return;
    recentlyClosedRef.current = nextStack;
    setRecentlyClosedTabs(nextStack);
    if (!daemonRunning) {
      setStartingDaemon(true);
      try {
        const res = await fetch('/api/browser/start', {
          method: 'POST',
          headers: authHeaders(),
          body: JSON.stringify({ mode: 'auto', url: reopened.url }),
        });
        const data = await res.json();
        if (res.ok) {
          setDaemonRunning(true);
          setTabs(data.tabs || []);
          const tid = data.tabs?.[0]?.id || '';
          setActiveTargetId(tid);
          connectScreencast(tid);
        }
      } finally {
        setStartingDaemon(false);
      }
      return;
    }
    await handleNewTab(reopened.url);
  }, [connectScreencast, daemonRunning]);

  useEffect(() => {
    if (!isOpen) return undefined;
    const onKeyDown = (ev) => {
      if (isReopenClosedTabShortcut(ev) && recentlyClosedRef.current.length > 0) {
        ev.preventDefault();
        handleReopenClosedTab();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isOpen, handleReopenClosedTab]);

  const handleOpenAllInFolder = async (folderBookmarks) => {
    const valid = (folderBookmarks || []).filter((b) => b?.url);
    if (valid.length === 0) return;
    setOpenFolderId('');
    const [first, ...rest] = valid;
    if (!daemonRunning) {
      setStartingDaemon(true);
      try {
        const res = await fetch('/api/browser/start', {
          method: 'POST',
          headers: authHeaders(),
          body: JSON.stringify({ mode: 'auto', url: first.url }),
        });
        const data = await res.json();
        if (res.ok) {
          setDaemonRunning(true);
          const tid = data.tabs?.[0]?.id || '';
          setActiveTargetId(tid);
          connectScreencast(tid);
        }
      } finally {
        setStartingDaemon(false);
      }
    } else {
      await handleNewTab(first.url);
    }
    for (const bm of rest) {
      try {
        await fetch('/api/browser/tabs', {
          method: 'POST',
          headers: authHeaders(),
          body: JSON.stringify({ url: bm.url, lease: '', background: true }),
        });
      } catch {}
    }
    await refreshStatus();
  };

  useEffect(() => {
    if (!isOpen || !requestedUrl?.url || !requestedUrl?.seq) return;
    if (lastHandledRequestedUrlSeqRef.current === requestedUrl.seq) return;
    lastHandledRequestedUrlSeqRef.current = requestedUrl.seq;
    const targetUrl = requestedUrl.url;
    (async () => {
      if (!daemonRunning) {
        setStartingDaemon(true);
        setStatusMsg('Starting Co-Pilot Browser to open local file...');
        try {
          const res = await fetch('/api/browser/start', {
            method: 'POST',
            headers: authHeaders(),
            body: JSON.stringify({ mode: 'auto', url: targetUrl }),
          });
          const data = await res.json();
          if (res.ok) {
            setDaemonRunning(true);
            setTabs(data.tabs || []);
            if (data.started === false && !data.opened_target_id) {
              setStatusMsg('');
              await handleNewTab(targetUrl);
            } else {
              const tid = data.opened_target_id || data.tabs?.[0]?.id || '';
              setActiveTargetId(tid);
              setControlMode(true);
              setStatusMsg('');
              if (tid) connectScreencast(tid);
            }
          } else {
            setStatusMsg(data?.detail || 'Failed to open URL in Co-Pilot Browser');
          }
        } catch (err) {
          setStatusMsg(`Open failed: ${err.message}`);
        } finally {
          setStartingDaemon(false);
        }
      } else {
        await handleNewTab(targetUrl);
      }
    })();
  }, [isOpen, requestedUrl?.seq]);

  const handleStopBrowser = async () => {
    if (stoppingDaemon) return;
    const activeLeasedCount = tabs.filter((t) => Boolean(t.lease)).length;
    if (
      activeLeasedCount > 0 &&
      typeof window !== 'undefined' &&
      !window.confirm(`Shut down :9222 browser and close ${activeLeasedCount} leased agent tab(s)?`)
    ) {
      return;
    }
    setStoppingDaemon(true);
    detachActiveViewportStream();
    try {
      const res = await fetch('/api/browser/stop', {
        method: 'POST',
        headers: authHeaders(),
      });
      if (res.ok) {
        setDaemonRunning(false);
        setTabs([]);
        setAddressInput('');
        setStatusMsg('Browser shut down (0% RAM/CPU).');
      }
    } catch (err) {
      setStatusMsg(`Stop failed: ${err.message}`);
    } finally {
      setStoppingDaemon(false);
    }
  };

  const handleTabDrop = async (e, targetTabId) => {
    e.preventDefault();
    const draggedId = draggingTabId || e.dataTransfer?.getData('text/aim-tab-id') || '';
    setDraggingTabId('');
    setDragOverTabId('');
    if (!draggedId || !targetTabId || draggedId === targetTabId) return;
    const fromIdx = tabs.findIndex((t) => t.id === draggedId);
    const toIdx = tabs.findIndex((t) => t.id === targetTabId);
    if (fromIdx < 0 || toIdx < 0) return;

    const reordered = [...tabs];
    const [moved] = reordered.splice(fromIdx, 1);
    reordered.splice(toIdx, 0, moved);
    setTabs(reordered);

    try {
      const res = await fetch('/api/browser/tabs/order', {
        method: 'PUT',
        headers: authHeaders(),
        body: JSON.stringify({ target_ids: reordered.map((t) => t.id) }),
      });
      if (res.ok) {
        const data = await res.json();
        if (Array.isArray(data.tabs)) {
          setTabs(data.tabs.filter((t) => !closingIdsRef.current.has(t.id)));
        }
      }
    } catch {}
  };

  const handleNavigateSubmit = (e) => {
    e.preventDefault();
    urlInputFocusedRef.current = false;
    if (!addressInput.trim()) return;
    if (!daemonRunning) {
      handleStartBrowser();
      return;
    }
    if (tabs.length === 0 || !activeTargetRef.current) {
      handleNewTab(addressInput.trim());
      return;
    }
    const curTab = tabs.find((t) => t.id === activeTargetRef.current) || null;
    if (browserSettings?.auto_control_operator_tabs !== false && shouldAutoEnableOperatorControl(curTab)) {
      setControlMode(true);
    }
    sendWs({ type: 'navigate', url: addressInput.trim() });
  };

  const mapCanvasCoords = (clientX, clientY) => {
    const canvas = canvasRef.current;
    if (!canvas) return { x: 0, y: 0 };
    const rect = canvas.getBoundingClientRect();
    const { deviceWidth, deviceHeight } = viewportMetaRef.current;
    const x = Math.max(0, Math.min(deviceWidth, ((clientX - rect.left) / Math.max(1, rect.width)) * deviceWidth));
    const y = Math.max(0, Math.min(deviceHeight, ((clientY - rect.top) / Math.max(1, rect.height)) * deviceHeight));
    return { x: Math.round(x), y: Math.round(y) };
  };

  const submitCanvasPasteText = useCallback((rawText, coords = null) => {
    const pasted = String(rawText || '');
    if (!pasted) return false;
    lastCanvasPasteAtRef.current = typeof performance !== 'undefined' ? performance.now() : Date.now();
    const payload = { type: 'insert_text', text: pasted };
    if (coords && Number.isFinite(coords.x) && Number.isFinite(coords.y)) {
      payload.x = coords.x;
      payload.y = coords.y;
    }
    sendWs(payload);
    setStatusMsg(`Pasted ${pasted.length} char(s) to browser.`);
    setTimeout(() => setStatusMsg(''), 1600);
    return true;
  }, []);

  useEffect(() => {
    if (!isOpen || !controlMode || !daemonRunning || typeof document === 'undefined') return undefined;
    const handleDocPaste = (e) => {
      const activeEl = document.activeElement;
      const isInsideStage = Boolean(
        activeEl &&
          (activeEl === canvasRef.current || canvasStageWrapRef.current?.contains(activeEl))
      );
      if (
        !shouldHandleDocumentPaste({
          isOpen,
          controlMode: controlModeRef.current,
          daemonRunning: daemonRunningRef.current,
          activeTagName: activeEl?.tagName || '',
          activeContentEditable: Boolean(activeEl?.isContentEditable),
          isInsideBrowserStage: isInsideStage,
        })
      ) {
        return;
      }
      const pasted = e.clipboardData?.getData('text/plain') || '';
      if (!pasted) return;
      e.preventDefault();
      e.stopPropagation();
      submitCanvasPasteText(pasted);
    };
    document.addEventListener('paste', handleDocPaste, true);
    return () => document.removeEventListener('paste', handleDocPaste, true);
  }, [isOpen, controlMode, daemonRunning, submitCanvasPasteText]);

  useEffect(() => {
    if (!contextMenu && !tabContextMenu) return undefined;
    if (typeof window === 'undefined') return undefined;
    const handleDismiss = (e) => {
      if (e.type === 'keydown' && e.key !== 'Escape') return;
      setContextMenu(null);
      setTabContextMenu(null);
    };
    window.addEventListener('keydown', handleDismiss);
    window.addEventListener('mousedown', handleDismiss);
    return () => {
      window.removeEventListener('keydown', handleDismiss);
      window.removeEventListener('mousedown', handleDismiss);
    };
  }, [contextMenu, tabContextMenu]);

  const handlePointerMouse = (eventType, e) => {
    if (!daemonRunning) return;
    if (contextMenu && eventType === 'mousePressed') {
      setContextMenu(null);
    }
    if (pickElementMode) {
      if (eventType === 'mousePressed') {
        e.preventDefault();
        e.stopPropagation();
        const { x, y } = mapCanvasCoords(e.clientX, e.clientY);
        setPickElementMode(false);
        sendWs({ type: 'inspect_element', x, y });
      }
      return;
    }
    if (!controlMode) return;
    if (e.button === 2 && !e.shiftKey) {
      return;
    }
    if (eventType === 'mouseMoved') {
      const now = performance.now();
      if (now - lastMoveSentRef.current < 40) return;
      lastMoveSentRef.current = now;
    }
    if (eventType === 'mousePressed') {
      canvasRef.current?.focus();
    }
    const { x, y } = mapCanvasCoords(e.clientX, e.clientY);
    const button = e.button === 2 ? 'right' : eventType === 'mouseMoved' ? 'none' : 'left';
    sendWs({ type: 'mouse', eventType, x, y, button, clickCount: 1 });
  };

  const handleCanvasContextMenu = (e) => {
    if (!controlMode || !daemonRunning) return;
    e.preventDefault();
    e.stopPropagation();
    if (e.shiftKey) return;
    canvasRef.current?.focus();
    const { x, y } = mapCanvasCoords(e.clientX, e.clientY);
    const wrapRect = canvasStageWrapRef.current?.getBoundingClientRect();
    const localX = wrapRect ? e.clientX - wrapRect.left : 16;
    const localY = wrapRect ? e.clientY - wrapRect.top : 16;
    const { left, top } = clampContextMenuPosition(
      localX,
      localY,
      wrapRect?.width || 600,
      wrapRect?.height || 420
    );
    const requestId = `ctx-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
    setContextMenu({
      left,
      top,
      x,
      y,
      requestId,
      loading: true,
      isEditable: false,
      hasSelection: false,
      linkHref: '',
      imageSrc: '',
    });
    sendWs({ type: 'context_probe', x, y, request_id: requestId });
  };

  const handleCanvasWheel = (e) => {
    if (!controlMode || !daemonRunning) return;
    e.preventDefault();
    const { x, y } = mapCanvasCoords(e.clientX, e.clientY);
    sendWs({ type: 'wheel', x, y, deltaX: e.deltaX, deltaY: e.deltaY });
  };

  const handleCanvasKeyDown = (e) => {
    if (!controlMode || !daemonRunning) return;
    const resolved = resolveBrowserKeyAction(e);
    if (resolved.action === 'allow_paste') {
      const pressedAt = typeof performance !== 'undefined' ? performance.now() : Date.now();
      window.setTimeout(async () => {
        const nowCheck = typeof performance !== 'undefined' ? performance.now() : Date.now();
        if (!shouldReadClipboardFallback(lastCanvasPasteAtRef.current, Math.max(nowCheck, pressedAt), 120)) {
          return;
        }
        if (!navigator.clipboard?.readText) return;
        try {
          const clipText = await navigator.clipboard.readText();
          const afterRead = typeof performance !== 'undefined' ? performance.now() : Date.now();
          if (clipText && shouldReadClipboardFallback(lastCanvasPasteAtRef.current, afterRead, 120)) {
            submitCanvasPasteText(clipText);
          }
        } catch {
          // Clipboard read permission declined or unavailable; native paste listener remains active
        }
      }, 45);
      return;
    }
    e.preventDefault();
    if (resolved.action === 'ignore') {
      return;
    }
    if (resolved.action === 'copy_selection') {
      sendWs({
        type: 'key',
        eventType: 'keyDown',
        key: resolved.key,
        code: resolved.code,
        windowsVirtualKeyCode: resolved.windowsVirtualKeyCode,
        modifiers: resolved.modifiers,
      });
      sendWs({
        type: 'key',
        eventType: 'keyUp',
        key: resolved.key,
        code: resolved.code,
        windowsVirtualKeyCode: resolved.windowsVirtualKeyCode,
        modifiers: resolved.modifiers,
      });
      sendWs({ type: 'copy_selection' });
      return;
    }
    if (resolved.action === 'insert_text') {
      sendWs({ type: 'insert_text', text: resolved.text });
      return;
    }
    sendWs({
      type: 'key',
      eventType: 'keyDown',
      key: resolved.key,
      code: resolved.code,
      text: resolved.text,
      unmodifiedText: resolved.unmodifiedText,
      windowsVirtualKeyCode: resolved.windowsVirtualKeyCode,
      modifiers: resolved.modifiers,
    });
    sendWs({
      type: 'key',
      eventType: 'keyUp',
      key: resolved.key,
      code: resolved.code,
      windowsVirtualKeyCode: resolved.windowsVirtualKeyCode,
      modifiers: resolved.modifiers,
    });
  };

  const handleCanvasPaste = (e) => {
    if (!controlMode || !daemonRunning) return;
    const now = typeof performance !== 'undefined' ? performance.now() : Date.now();
    if (!shouldReadClipboardFallback(lastCanvasPasteAtRef.current, now, 120)) {
      e.preventDefault();
      e.stopPropagation();
      return;
    }
    const pasted = e.clipboardData?.getData('text/plain') || '';
    if (!pasted) return;
    e.preventDefault();
    e.stopPropagation();
    submitCanvasPasteText(pasted);
  };

  const handleContextPasteAction = async () => {
    const target = contextMenu ? { x: contextMenu.x, y: contextMenu.y } : null;
    setContextMenu(null);
    if (!navigator.clipboard?.readText) {
      setShowTextBar(true);
      setStatusMsg('Clipboard API unavailable — paste into Quick Text bar or press Ctrl+V.');
      setTimeout(() => setStatusMsg(''), 2600);
      return;
    }
    try {
      const clipText = await navigator.clipboard.readText();
      if (clipText) {
        submitCanvasPasteText(clipText, target);
      } else {
        setStatusMsg('Clipboard is empty.');
        setTimeout(() => setStatusMsg(''), 1800);
      }
    } catch {
      setShowTextBar(true);
      setStatusMsg('Clipboard read blocked by browser — use Ctrl+V or Quick Text bar.');
      setTimeout(() => setStatusMsg(''), 2600);
    }
    canvasRef.current?.focus({ preventScroll: true });
  };

  const handleContextPassRightClick = () => {
    if (!contextMenu) return;
    const { x, y } = contextMenu;
    setContextMenu(null);
    canvasRef.current?.focus({ preventScroll: true });
    sendWs({ type: 'mouse', eventType: 'mousePressed', x, y, button: 'right', clickCount: 1 });
    sendWs({ type: 'mouse', eventType: 'mouseReleased', x, y, button: 'right', clickCount: 1 });
  };

  const handleSendQuickText = (e) => {
    e.preventDefault();
    if (!quickText) return;
    sendWs({ type: 'insert_text', text: quickText });
    setQuickText('');
  };

  const handleResolveJsDialog = (accept) => {
    const payload = { type: 'handle_dialog', accept: Boolean(accept) };
    if (activeJsDialog?.dialogType === 'prompt') {
      payload.promptText = dialogPromptInput;
    }
    sendWs(payload);
    setActiveJsDialog(null);
    setDialogPromptInput('');
  };

  const handleDeviceFilesChosen = async (ev) => {
    const fileList = Array.from(ev.target.files || []);
    if (!fileList.length || !pendingFileChooser?.backend_node_id) return;
    setUploadingChooserFiles(true);
    try {
      const stagedPaths = [];
      for (const file of fileList) {
        const dataUrl = await new Promise((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = () => resolve(String(reader.result || ''));
          reader.onerror = () => reject(new Error('Failed to read selected file'));
          reader.readAsDataURL(file);
        });
        const res = await fetch('/api/browser/upload-staging', {
          method: 'POST',
          headers: authHeaders(),
          body: JSON.stringify({ filename: file.name, data_base64: dataUrl }),
        });
        const data = await res.json();
        if (!res.ok || !data?.path) {
          throw new Error(data?.detail || 'Upload staging failed');
        }
        stagedPaths.push(data.path);
      }
      sendWs({
        type: 'set_file_chooser',
        backend_node_id: pendingFileChooser.backend_node_id,
        files: stagedPaths,
      });
    } catch (err) {
      setStatusMsg(`Upload failed: ${err.message}`);
    } finally {
      setUploadingChooserFiles(false);
      ev.target.value = '';
    }
  };

  const handleChooseExistingDownloadForUpload = (dlPath) => {
    if (!dlPath || !pendingFileChooser?.backend_node_id) return;
    sendWs({
      type: 'set_file_chooser',
      backend_node_id: pendingFileChooser.backend_node_id,
      files: [dlPath],
    });
  };

  const normalizeComparableUrl = (raw) => {
    const u = String(raw || '').trim();
    if (!u || u === 'about:blank') return '';
    const withProto = u.includes('://')
      ? u
      : u.startsWith('localhost') || u.startsWith('127.0.0.1')
        ? `http://${u}`
        : `https://${u}`;
    return withProto.replace(/\/+$/, '').toLowerCase();
  };

  const activeTabObj = tabs.find((t) => t.id === activeTargetId) || null;
  const candidateUrl = (addressInput || activeTabObj?.url || '').trim();
  const normCandidate = normalizeComparableUrl(candidateUrl);
  const favoriteFolders = favorites.filter((f) => f.type === 'folder');
  const rootFavorites = favorites.filter((f) => !f.folderId);
  const activeOpenFolder = openFolderId
    ? favoriteFolders.find((f) => f.id === openFolderId) || null
    : null;
  const openFolderBookmarks = activeOpenFolder
    ? favorites.filter((f) => f.type !== 'folder' && f.folderId === activeOpenFolder.id)
    : [];
  const matchedFavorite = normCandidate
    ? favorites.find((f) => f.type !== 'folder' && normalizeComparableUrl(f.url) === normCandidate) || null
    : null;

  const handleToggleFavorite = async (targetFolderId = '') => {
    if (!normCandidate) return;
    try {
      if (matchedFavorite && !targetFolderId) {
        const res = await fetch(`/api/browser/favorites/${encodeURIComponent(matchedFavorite.id)}`, {
          method: 'DELETE',
          headers: authHeaders(),
        });
        if (res.ok) {
          const data = await res.json();
          setFavorites(data.favorites || []);
        }
      } else {
        const res = await fetch('/api/browser/favorites', {
          method: 'POST',
          headers: authHeaders(),
          body: JSON.stringify({
            url: candidateUrl,
            title: activeTabObj?.title || '',
            folderId: targetFolderId || '',
          }),
        });
        if (res.ok) {
          const data = await res.json();
          setFavorites(data.favorites || []);
        }
      }
    } catch {}
  };

  const handleDeleteFavoriteChip = async (e, favId) => {
    e?.stopPropagation?.();
    try {
      const res = await fetch(`/api/browser/favorites/${encodeURIComponent(favId)}`, {
        method: 'DELETE',
        headers: authHeaders(),
      });
      if (res.ok) {
        const data = await res.json();
        setFavorites(data.favorites || []);
        if (openFolderId === favId) setOpenFolderId('');
        if (editingFavItem?.id === favId) setEditingFavItem(null);
      }
    } catch {}
  };

  const handleCreateFavoriteFolder = async (e) => {
    e.preventDefault();
    const clean = newFolderTitle.trim();
    if (!clean) return;
    try {
      const res = await fetch('/api/browser/favorites/folders', {
        method: 'POST',
        headers: authHeaders(),
        body: JSON.stringify({ title: clean }),
      });
      if (res.ok) {
        const data = await res.json();
        setFavorites(data.favorites || []);
        setNewFolderTitle('');
        setCreatingFolder(false);
        if (data.folder?.id) setOpenFolderId(data.folder.id);
      }
    } catch {}
  };

  const startEditingFavItem = (e, item) => {
    e.preventDefault();
    e.stopPropagation();
    setEditingFavItem({
      id: item.id,
      type: item.type === 'folder' ? 'folder' : 'link',
      title: item.title || '',
      url: item.url || '',
      folderId: item.folderId || '',
    });
  };

  const handleSaveEditedFavItem = async (e) => {
    e.preventDefault();
    if (!editingFavItem?.id || !editingFavItem.title.trim()) return;
    const payload = { title: editingFavItem.title.trim() };
    if (editingFavItem.type !== 'folder') {
      payload.url = editingFavItem.url.trim();
      payload.folderId = editingFavItem.folderId || '';
    }
    try {
      const res = await fetch(`/api/browser/favorites/${encodeURIComponent(editingFavItem.id)}`, {
        method: 'PATCH',
        headers: authHeaders(),
        body: JSON.stringify(payload),
      });
      if (res.ok) {
        const data = await res.json();
        setFavorites(data.favorites || []);
        setEditingFavItem(null);
      }
    } catch {}
  };

  const persistFavoriteOrder = async (nextList) => {
    setFavorites(nextList);
    try {
      const res = await fetch('/api/browser/favorites/order', {
        method: 'PUT',
        headers: authHeaders(),
        body: JSON.stringify({ ids: nextList.map((f) => f.id) }),
      });
      if (res.ok) {
        const data = await res.json();
        if (Array.isArray(data.favorites)) setFavorites(data.favorites);
      }
    } catch {}
  };

  const moveFavoriteToFolder = async (itemId, destFolderId) => {
    try {
      const res = await fetch(`/api/browser/favorites/${encodeURIComponent(itemId)}`, {
        method: 'PATCH',
        headers: authHeaders(),
        body: JSON.stringify({ folderId: destFolderId || '' }),
      });
      if (res.ok) {
        const data = await res.json();
        if (Array.isArray(data.favorites)) setFavorites(data.favorites);
      }
    } catch {}
  };

  const handleFavoriteDropOnItem = async (e, targetItem) => {
    e.preventDefault();
    e.stopPropagation();
    const draggedId = draggingFavId || e.dataTransfer?.getData('text/aim-fav-id') || '';
    setDraggingFavId('');
    setDragOverFavKey('');
    if (!draggedId || !targetItem?.id || draggedId === targetItem.id) return;

    const draggedObj = favorites.find((f) => f.id === draggedId);
    if (!draggedObj) return;

    // Dropping a bookmark directly onto a Folder chip files it inside that folder!
    if (targetItem.type === 'folder' && draggedObj.type !== 'folder') {
      await moveFavoriteToFolder(draggedObj.id, targetItem.id);
      setOpenFolderId(targetItem.id);
      return;
    }

    // If dragged bookmark came from a different folder/root, align its folderId with targetItem first
    const targetFolderId = targetItem.type === 'folder' ? '' : targetItem.folderId || '';
    let working = [...favorites];
    const fromIdx = working.findIndex((f) => f.id === draggedId);
    const toIdx = working.findIndex((f) => f.id === targetItem.id);
    if (fromIdx < 0 || toIdx < 0) return;

    const [moved] = working.splice(fromIdx, 1);
    const updatedMoved =
      moved.type !== 'folder' && (moved.folderId || '') !== targetFolderId
        ? { ...moved, folderId: targetFolderId }
        : moved;
    working.splice(toIdx, 0, updatedMoved);

    if (moved.type !== 'folder' && (moved.folderId || '') !== targetFolderId) {
      await moveFavoriteToFolder(moved.id, targetFolderId);
    }
    await persistFavoriteOrder(working);
  };

  const handleDropFavoriteToRootBar = async (e) => {
    e.preventDefault();
    const draggedId = draggingFavId || e.dataTransfer?.getData('text/aim-fav-id') || '';
    setDraggingFavId('');
    setDragOverFavKey('');
    if (!draggedId) return;
    const draggedObj = favorites.find((f) => f.id === draggedId);
    if (draggedObj && draggedObj.type !== 'folder' && draggedObj.folderId) {
      await moveFavoriteToFolder(draggedObj.id, '');
    }
  };

  const handleOpenFavorite = async (fav, openInNewTab = false) => {
    if (!fav?.url) return;
    setAddressInput(fav.url);
    if (!daemonRunning) {
      setStartingDaemon(true);
      try {
        const res = await fetch('/api/browser/start', {
          method: 'POST',
          headers: authHeaders(),
          body: JSON.stringify({ mode: 'auto', url: fav.url }),
        });
        const data = await res.json();
        if (res.ok) {
          setDaemonRunning(true);
          setTabs(data.tabs || []);
          const tid = data.tabs?.[0]?.id || '';
          setActiveTargetId(tid);
          connectScreencast(tid);
        }
      } finally {
        setStartingDaemon(false);
      }
      return;
    }

    if (openInNewTab || tabs.length === 0 || !activeTargetRef.current) {
      await handleNewTab(fav.url);
      return;
    }

    sendWs({ type: 'navigate', url: fav.url });
  };

  const fetchBrowserSettings = useCallback(async () => {
    try {
      const res = await fetch('/api/browser/settings');
      if (res.ok) {
        const data = await res.json();
        setBrowserSettings(data);
      }
    } catch {}
  }, []);

  const fetchDownloads = useCallback(async () => {
    try {
      const res = await fetch('/api/browser/downloads');
      if (res.ok) {
        const data = await res.json();
        setDownloads(data.downloads || []);
      }
    } catch {}
  }, []);

  const visibleDownloads = downloads.filter((d) => !dismissedDownloadIds.includes(d.id));
  const hasStreamingDl = visibleDownloads.some((d) => d.status === 'streaming');

  useEffect(() => {
    if (!isOpen) return undefined;
    fetchDownloads();
    fetchBrowserSettings();
    if (!showDownloadsPopover && !hasStreamingDl) return undefined;
    const timer = setInterval(fetchDownloads, 3000);
    return () => clearInterval(timer);
  }, [isOpen, showDownloadsPopover, hasStreamingDl, fetchDownloads, fetchBrowserSettings]);

  const handleOpenDownloadSettingsModal = () => {
    const currentDir =
      browserSettings?.effective_download_dir ||
      browserSettings?.download_dir ||
      browserSettings?.default_download_dir ||
      '';
    setDownloadDirInput(currentDir);
    setDownloadSettingsError('');
    setShowDownloadsPopover(false);
    setShowDownloadSettingsModal(true);
    fetchBrowserSettings();
  };

  const handleSaveDownloadDir = async (nextDir) => {
    setSavingDownloadSettings(true);
    setDownloadSettingsError('');
    try {
      const res = await fetch('/api/browser/settings', {
        method: 'PUT',
        headers: authHeaders(),
        body: JSON.stringify({ download_dir: String(nextDir ?? '') }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setDownloadSettingsError(data?.detail || `HTTP ${res.status}`);
        return;
      }
      setBrowserSettings(data);
      setDownloadDirInput(data.effective_download_dir || '');
      setShowDownloadSettingsModal(false);
      setStatusMsg(`Download folder set to ${data.effective_download_dir}`);
      setTimeout(() => setStatusMsg(''), 3500);
      fetchDownloads();
    } catch (err) {
      setDownloadSettingsError(err?.message || 'Failed to update download folder');
    } finally {
      setSavingDownloadSettings(false);
    }
  };

  const handleOpenChromeSettings = async () => {
    setShowDownloadsPopover(false);
    setShowDownloadSettingsModal(false);
    if (!daemonRunning) {
      await handleStartBrowser();
    }
    await handleNewTab('chrome://settings');
  };

  const handleOpenExternalBrowser = () => {
    const targetUrl = candidateUrl && candidateUrl !== 'about:blank' ? candidateUrl : 'https://example.com';
    const full = targetUrl.includes('://') ? targetUrl : `https://${targetUrl}`;
    window.open(full, '_blank', 'noopener,noreferrer');
    setExtFlash(true);
    setTimeout(() => setExtFlash(false), 1400);
  };

  const authHeaders = () => {
    const tok =
      apiToken ||
      localStorage.getItem('aim-token') ||
      '';
    return {
      'Content-Type': 'application/json',
      ...(tok ? { 'x-api-token': tok } : {}),
    };
  };

  const handleToggleHostWindow = async () => {
    if (switchingWindowMode) return;
    const nextAction = daemonRunning && !isHeadless ? 'hide' : 'show';
    setSwitchingWindowMode(true);
    setStatusMsg(
      nextAction === 'show'
        ? 'Opening live :9222 browser window on host desktop...'
        : 'Docking live browser back to headless mode...'
    );
    try {
      const res = await fetch('/api/browser/host-window', {
        method: 'POST',
        headers: authHeaders(),
        body: JSON.stringify({
          action: nextAction,
          url: candidateUrl || 'https://accounts.google.com',
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        setStatusMsg(data.detail || 'Could not switch host window mode');
        return;
      }
      setDaemonRunning(Boolean(data.running));
      setIsHeadless(Boolean(data.headless));
      const nextTabs = (data.tabs || []).filter((t) => !closingIdsRef.current.has(t.id));
      setTabs(nextTabs);
      const nextTid = nextTabs.find((t) => t.id === activeTargetRef.current)?.id || nextTabs[0]?.id || '';
      if (nextTid) {
        setActiveTargetId(nextTid);
        activeTargetRef.current = nextTid;
        connectScreencast(nextTid);
      }
      setStatusMsg('');
    } catch (err) {
      setStatusMsg(`Host window switch failed: ${err.message}`);
    } finally {
      setSwitchingWindowMode(false);
    }
  };

  const handleStartCleanSignIn = async (overrideUrl = '') => {
    if (switchingWindowMode) return;
    setSwitchingWindowMode(true);
    setStatusMsg('Launching stock zero-CDP Chrome on host desktop for trusted Sign-In / 2FA...');
    try {
      const res = await fetch('/api/browser/clean-signin', {
        method: 'POST',
        headers: authHeaders(),
        body: JSON.stringify({
          url: overrideUrl || candidateUrl || 'https://accounts.google.com',
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        setStatusMsg(data.detail || 'Clean Sign-In launch failed');
        return;
      }
      setDaemonRunning(Boolean(data.running));
      if (data.clean_signin) setCleanSignIn(data.clean_signin);
      setStatusMsg('');
    } catch (err) {
      setStatusMsg(`Clean Sign-In failed: ${err.message}`);
    } finally {
      setSwitchingWindowMode(false);
    }
  };

  const handleResumeCleanSignIn = async (mode = 'headless') => {
    if (switchingWindowMode) return;
    setSwitchingWindowMode(true);
    setStatusMsg('Saving cookies and resuming :9222 Co-Pilot mirror...');
    try {
      const res = await fetch('/api/browser/clean-signin/resume', {
        method: 'POST',
        headers: authHeaders(),
        body: JSON.stringify({ mode }),
      });
      const data = await res.json();
      if (!res.ok) {
        setStatusMsg(data.detail || 'Resume failed');
        return;
      }
      setCleanSignIn(data.clean_signin || { active: false, pid: 0, url: '' });
      setDaemonRunning(Boolean(data.running));
      setIsHeadless(Boolean(data.headless));
      const nextTabs = (data.tabs || []).filter((t) => !closingIdsRef.current.has(t.id));
      setTabs(nextTabs);
      const nextTid = nextTabs[0]?.id || '';
      setActiveTargetId(nextTid);
      activeTargetRef.current = nextTid;
      setStatusMsg('');
      if (nextTid) connectScreencast(nextTid);
    } catch (err) {
      setStatusMsg(`Resume failed: ${err.message}`);
    } finally {
      setSwitchingWindowMode(false);
    }
  };

  const handleScreenshotToChat = async (ev) => {
    const captureFull = Boolean(shotFullPage || ev?.shiftKey);
    const originSession = activeSessionPropRef.current || activeSession || '';
    try {
      const res = await fetch('/api/browser/screenshot', {
        method: 'POST',
        headers: authHeaders(),
        body: JSON.stringify({
          target_id: activeTargetId || '',
          session: originSession,
          full_page: captureFull,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        setStatusMsg(data.detail || 'Screenshot capture failed');
        return;
      }
      onAttachToComposer?.(
        {
          id: `${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
          filename: data.filename,
          path: data.path,
          dims: data.dims,
          url: data.url,
          fullPage: Boolean(data.full_page),
        },
        originSession
      );
      setShotFlash(true);
      setTimeout(() => setShotFlash(false), 1500);
    } catch (err) {
      setStatusMsg(`Screenshot failed: ${err.message}`);
    }
  };

  const totalTabIssues = consoleErrors.length + failedRequests.length;

  const handleClearTabTelemetry = async () => {
    const tid = activeTargetRef.current || activeTargetId || '';
    setConsoleErrors([]);
    setFailedRequests([]);
    setShowErrorsPopover(false);
    sendWs({ type: 'clear_telemetry' });
    try {
      await fetch('/api/browser/telemetry/clear', {
        method: 'POST',
        headers: authHeaders(),
        body: JSON.stringify({ target_id: tid }),
      });
    } catch {}
  };

  const handleAttachErrorsToComposer = async () => {
    if (totalTabIssues === 0) return;
    const lines = [
      `# Browser Console & Network Errors`,
      `- **URL:** \`${candidateUrl || 'about:blank'}\``,
      '',
    ];
    if (consoleErrors.length > 0) {
      lines.push(`## Console / Uncaught Exceptions (${consoleErrors.length})`);
      consoleErrors.forEach((err) => {
        lines.push(`- **[${err.source || 'error'}]** ${err.text}${err.url ? ` (\`${err.url}\`)` : ''}`);
      });
      lines.push('');
    }
    if (failedRequests.length > 0) {
      lines.push(`## Failed Network Requests (${failedRequests.length})`);
      failedRequests.forEach((req) => {
        lines.push(`- \`${req.method || 'GET'} ${req.status || req.errorText}\` — \`${req.url}\``);
      });
      lines.push('');
    }
    try {
      const res = await fetch('/api/browser/diagnostics/save', {
        method: 'POST',
        headers: authHeaders(),
        body: JSON.stringify({
          kind: 'errors',
          url: candidateUrl || 'about:blank',
          content_markdown: lines.join('\n'),
        }),
      });
      const data = await res.json();
      if (res.ok && data?.path) {
        onAttachToComposer?.({
          id: `${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
          filename: data.filename,
          path: data.path,
          dims: `${totalTabIssues} issue(s)`,
          url: candidateUrl || 'browser-errors',
        });
        setShowErrorsPopover(false);
        setStatusMsg(`Attached ${totalTabIssues} browser error(s) to composer.`);
        setTimeout(() => setStatusMsg(''), 2000);
      }
    } catch {}
  };

  const handleTakeControlForTab = (tab) => {
    if (tab?.id && tab.id !== activeTargetId) {
      handleSelectTab(tab);
    }
    setControlMode(true);
    setShowTextBar(true);
    setTimeout(() => {
      canvasRef.current?.focus();
    }, 60);
  };

  const handleResumeAgentFromHold = async (tab) => {
    const leaseKey = tab?.lease || '';
    if (!leaseKey || resumingLease) return;
    setResumingLease(true);
    try {
      const tok =
        apiToken ||
        localStorage.getItem('aim-token') ||
        '';
      const res = await fetch(`/api/browser/leases/${encodeURIComponent(leaseKey)}/clear-human`, {
        method: 'POST',
        headers: tok ? { 'x-api-token': tok } : {},
      });
      if (res.ok) {
        const data = await res.json();
        if (Array.isArray(data.tabs)) {
          setTabs(data.tabs.filter((t) => !closingIdsRef.current.has(t.id)));
        }
      }
      setControlMode(false);
      setShowTextBar(false);

      const tabHud = resolveHudForTarget(hudByTarget, null, tab.id);
      const agentInfo = resolveTabAgentInfo(tab, tabHud, fleet);
      const owningSess =
        (tab.session && fleet.some((f) => f?.session_name === tab.session) ? tab.session : '') ||
        (agentInfo?.agentKey &&
        fleet.some((f) => f?.session_name?.toLowerCase() === agentInfo.agentKey.toLowerCase())
          ? fleet.find((f) => f.session_name.toLowerCase() === agentInfo.agentKey.toLowerCase())
              .session_name
          : '');
      if (sendContinueOnResume && owningSess && onSendSessionCommand) {
        await onSendSessionCommand(owningSess, 'continue').catch(() => {});
      }
      await refreshStatus();
    } finally {
      setResumingLease(false);
    }
  };

  if (!isOpen) return null;

  const hudOverlay = resolveHudForTarget(hudByTarget, null, activeTargetId);
  const hudVisibleOnCurrentTab =
    hudOverlay &&
    (!hudOverlay.targetId || !activeTargetId || hudOverlay.targetId === activeTargetId);
  const hudLeftPct =
    hudVisibleOnCurrentTab && typeof hudOverlay.x === 'number'
      ? Math.min(96, Math.max(4, (hudOverlay.x / (viewportMetaRef.current.deviceWidth || 1280)) * 100))
      : null;
  const hudTopPct =
    hudVisibleOnCurrentTab && typeof hudOverlay.y === 'number'
      ? Math.min(96, Math.max(4, (hudOverlay.y / (viewportMetaRef.current.deviceHeight || 800)) * 100))
      : null;
  const activeAgentInfo = resolveTabAgentInfo(activeTabObj, hudOverlay, fleet);
  const blankTabState = describeBlankBrowserTabState(activeTabObj, activeAgentInfo);
  const allTabsBlank = tabs.length > 0 && tabs.every((t) => isBlankBrowserTabUrl(t?.url));
  const hudColor = hudOverlay
    ? getAgentColor(hudOverlay.session || hudOverlay.actor || hudOverlay.lease)
    : null;

  const activeFleetEntry = activeSession
    ? fleet.find((f) => f && f.session_name === activeSession)
    : null;
  const sessionHasAssociatedTab = Boolean(
    activeFleetEntry?.has_browser_lease ||
      (activeSession &&
        tabs.some((t) => {
          const tHud = resolveHudForTarget(hudByTarget, null, t.id);
          const info = resolveTabAgentInfo(t, tHud, fleet);
          return info?.agentKey && info.agentKey.toLowerCase() === activeSession.toLowerCase();
        }))
  );
  const sessionLacksLease = Boolean(activeSession && activeFleetEntry && !sessionHasAssociatedTab);

  return (
    <div
      className={`file-explorer-pane browser-copilot-pane ${splitMode ? 'split-mode' : 'full-mode'}`}
    >
      <div className="copilot-top-bar">
        <div className="copilot-top-left">
          <span
            className="pulse-led"
            style={!daemonRunning ? { background: '#6b7280', boxShadow: 'none' } : undefined}
          />
          <span style={{ fontFamily: 'var(--font-mono)', fontSize: '11px', fontWeight: 700, letterSpacing: '0.1em', whiteSpace: 'nowrap' }}>
            CO-PILOT // :9222
          </span>
          {!daemonRunning ? (
            <button
              type="button"
              className="subbar-util-btn active"
              disabled={startingDaemon}
              onClick={handleStartBrowser}
            >
              <span>{startingDaemon ? 'STARTING...' : 'LAUNCH BROWSER'}</span>
            </button>
          ) : (
            <>
              <button
                type="button"
                className={`fav-chip ${controlMode ? 'active' : ''}`}
                style={{ display: 'inline-flex', alignItems: 'center', gap: '5px', ...(controlMode ? { borderColor: 'var(--accent)', color: 'var(--accent)' } : {}) }}
                onClick={() => setControlMode((prev) => !prev)}
                title="Toggle Watch-Only vs Interactive Pointer/Keyboard Takeover (aim-login-hold)"
              >
                <Icon name={controlMode ? 'gamepad' : 'eye'} size={12} />
                <span>{controlMode ? 'CONTROL ON' : 'WATCH ONLY'}</span>
              </button>
              <button
                type="button"
                className={`fav-chip ${showTextBar ? 'active' : ''}`}
                style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}
                onClick={() => setShowTextBar((prev) => !prev)}
                title="Type or paste 2FA / password text directly into the focused browser input"
              >
                <Icon name="key" size={12} />
                <span>TYPE / 2FA</span>
              </button>
              {hasDisplay && (
                <>
                  <button
                    type="button"
                    className={`fav-chip ${!isHeadless ? 'active' : ''}`}
                    style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}
                    disabled={switchingWindowMode}
                    onClick={handleToggleHostWindow}
                    title={
                      !isHeadless
                        ? 'Live :9222 Chrome window is open on your host desktop — click to dock back to headless'
                        : 'Pop out the actual live mirrored :9222 Chrome window onto your host desktop (WSLg)'
                    }
                  >
                    <Icon name="monitor" size={12} />
                    <span>{!isHeadless ? 'DOCK WINDOW' : 'POPOUT LIVE'}</span>
                  </button>
                  <button
                    type="button"
                    className={`fav-chip ${cleanSignIn?.active ? 'active' : ''}`}
                    style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}
                    disabled={switchingWindowMode}
                    onClick={() => handleStartCleanSignIn()}
                    title="Recommended for Passkeys, Google / SSO & 2FA: pause :9222 CDP, sign in using stock desktop Chrome on this exact profile, then click Save Cookies & Resume Co-Pilot"
                  >
                    <Icon name="shield" size={12} />
                    <span>CLEAN LOGIN</span>
                  </button>
                </>
              )}
              <button
                type="button"
                className="fav-chip"
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '4px',
                  color: '#fca5a5',
                  borderColor: 'rgba(248, 113, 113, 0.35)',
                }}
                disabled={stoppingDaemon}
                onClick={handleStopBrowser}
                title="Shut down the :9222 Chrome daemon completely (0% RAM/CPU; keeps cookies & favorites)"
              >
                <Icon name="power" size={11} />
                <span>{stoppingDaemon ? 'STOPPING...' : 'QUIT'}</span>
              </button>
            </>
          )}
        </div>

        <div className="cp-topright-actions">
          {totalTabIssues > 0 && (
            <button
              type="button"
              className={`cp-action-icon-btn ${showErrorsPopover ? 'active' : ''}`}
              style={{ width: 'auto', padding: '0 7px', gap: '4px', color: '#fca5a5', borderColor: 'rgba(248, 113, 113, 0.5)' }}
              onClick={() => {
                setShowErrorsPopover((prev) => !prev);
                setShowDownloadsPopover(false);
              }}
              title={`${consoleErrors.length} console error(s) + ${failedRequests.length} failed request(s) — click to inspect or send to agent`}
              aria-label="Browser Console and Network Errors"
            >
              <Icon name="alert" size={12} />
              <span style={{ fontFamily: 'var(--font-mono)', fontSize: '10px', fontWeight: 700 }}>{totalTabIssues}</span>
            </button>
          )}

          <button
            type="button"
            className={`cp-action-icon-btn ${pickElementMode ? 'active' : ''} ${pickFlash ? 'flash-ok' : ''}`}
            disabled={!daemonRunning || tabs.length === 0}
            onClick={() => setPickElementMode((prev) => !prev)}
            title={
              pickElementMode
                ? 'Pick Element ACTIVE — click any element on the browser viewport to send its CSS selector & DOM to the composer'
                : 'Pick Element (click any UI element on the canvas to attach its selector & DOM to chat)'
            }
            aria-label="Pick DOM Element for Agent"
          >
            <Icon name={pickFlash ? 'check' : 'crosshair'} size={13} />
          </button>

          <button
            type="button"
            className={`cp-action-icon-btn ${extFlash ? 'flash-ok' : ''}`}
            onClick={handleOpenExternalBrowser}
            title={`Open in External Browser — client device, separate cookies (${candidateUrl || 'about:blank'})`}
            aria-label="Open in External Browser"
          >
            <Icon name={extFlash ? 'check' : 'externalLink'} size={13} />
          </button>

          <button
            type="button"
            className={`cp-action-icon-btn ${shotFlash ? 'flash-ok' : ''}`}
            disabled={!daemonRunning}
            onClick={handleScreenshotToChat}
            title={`Add ${shotFullPage ? 'Full-Page' : 'Visible Pane'} Screenshot to Conversation (${
              activeSession || 'active node'
            }) · Shift+Click for Full-Page`}
            aria-label="Add Screenshot to Conversation"
          >
            <Icon name={shotFlash ? 'check' : 'cameraPlus'} size={13} />
          </button>

          <button
            type="button"
            className={`fav-chip ${shotFullPage ? 'active' : ''}`}
            style={{ height: '24px', padding: '0 6px', fontSize: '9px' }}
            disabled={!daemonRunning}
            onClick={() => setShotFullPage((prev) => !prev)}
            title="Toggle Screenshot Scope: Visible Split-Pane Viewport vs Full Scrolling Page"
          >
            {shotFullPage ? 'FULL' : 'PANE'}
          </button>

          <button
            type="button"
            className={`cp-action-icon-btn ${showDownloadsPopover ? 'active' : ''}`}
            onClick={() => {
              const next = !showDownloadsPopover;
              setShowDownloadsPopover(next);
              if (next) fetchDownloads();
            }}
            title={`Browser Downloads (${visibleDownloads.length})`}
            aria-label="Browser Downloads"
          >
            <Icon name="downloadSm" size={13} />
            {visibleDownloads.length > 0 && (
              <span className={`cp-dl-badge ${hasStreamingDl ? 'is-live' : ''}`}>
                {visibleDownloads.length}
              </span>
            )}
          </button>

          <span className="desktop-only" style={{ opacity: 0.22, margin: '0 1px' }}>|</span>

          <button
            type="button"
            className={`pane-full-upgrade-btn desktop-only ${!splitMode ? 'is-full' : ''}`}
            onClick={onToggleSplitMode}
            title={splitMode ? 'Upgrade Browser to Full View' : 'Return Browser to Split Screen'}
          >
            <Icon name={splitMode ? 'maximize' : 'split'} size={12} />
            <span>{splitMode ? 'FULL VIEW' : 'SPLIT VIEW'}</span>
          </button>
          <button
            type="button"
            className="ghost-btn"
            style={{ height: '26px', padding: '0 6px' }}
            onClick={onClose}
            title="Close Live Browser Viewport"
          >
            <Icon name="close" size={14} />
          </button>
        </div>
      </div>

      {showErrorsPopover && totalTabIssues > 0 && (
        <div className="browser-dl-popover" onClick={(e) => e.stopPropagation()}>
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: '8px',
              paddingBottom: '6px',
              borderBottom: '1px solid var(--border-hairline)',
            }}
          >
            <span style={{ fontFamily: 'var(--font-mono)', fontSize: '10px', fontWeight: 700, letterSpacing: '0.1em', color: '#fca5a5' }}>
              CONSOLE & NETWORK ISSUES ({totalTabIssues})
            </span>
            <div style={{ display: 'flex', gap: '5px' }}>
              <button type="button" className="subbar-util-btn active" onClick={handleAttachErrorsToComposer}>
                + SEND TO AGENT
              </button>
              <button
                type="button"
                className="fav-chip"
                onClick={handleClearTabTelemetry}
              >
                CLEAR
              </button>
            </div>
          </div>
          {consoleErrors.map((err, idx) => (
            <div key={`ce-${idx}`} className="dl-item-card">
              <span style={{ fontFamily: 'var(--font-mono)', fontSize: '10.5px', color: '#fca5a5', overflowWrap: 'anywhere' }}>
                [{err.source || 'error'}] {err.text}
              </span>
            </div>
          ))}
          {failedRequests.map((req, idx) => (
            <div key={`fr-${idx}`} className="dl-item-card">
              <span style={{ fontFamily: 'var(--font-mono)', fontSize: '10.5px', color: '#fcd34d', overflowWrap: 'anywhere' }}>
                {req.method || 'GET'} {req.status || req.errorText} · {req.url}
              </span>
            </div>
          ))}
        </div>
      )}

      {showDownloadsPopover && (
        <div className="browser-dl-popover" onClick={(e) => e.stopPropagation()}>
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              paddingBottom: '6px',
              borderBottom: '1px solid var(--border-hairline)',
            }}
          >
            <span
              style={{
                fontFamily: 'var(--font-mono)',
                fontSize: '10px',
                fontWeight: 700,
                letterSpacing: '0.12em',
                color: 'var(--accent)',
              }}
            >
              BROWSER DOWNLOADS // CDP ({visibleDownloads.length})
            </span>
            {visibleDownloads.some((d) => d.status === 'done') && (
              <button
                type="button"
                className="fav-chip"
                onClick={() =>
                  setDismissedDownloadIds((prev) => [
                    ...prev,
                    ...visibleDownloads.filter((d) => d.status === 'done').map((d) => d.id),
                  ])
                }
              >
                CLEAR DONE
              </button>
            )}
          </div>

          {visibleDownloads.length === 0 ? (
            <div style={{ fontFamily: 'var(--font-mono)', fontSize: '11px', color: 'var(--text-muted)', padding: '8px 2px' }}>
              No recent downloads in {browserSettings?.effective_download_dir || '~/Downloads/aim-browser'}.
            </div>
          ) : (
            visibleDownloads.map((d) => (
              <div key={d.id} className="dl-item-card">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px' }}>
                  <span
                    style={{
                      fontFamily: 'var(--font-mono)',
                      fontSize: '11px',
                      fontWeight: 600,
                      color: 'var(--text-primary)',
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                      whiteSpace: 'nowrap',
                    }}
                  >
                    {d.name}
                  </span>
                  <span className="mono-kbd" style={{ fontSize: '9px' }}>
                    {d.status === 'streaming' ? 'STREAMING' : d.size}
                  </span>
                </div>
                {d.status === 'streaming' ? (
                  <div style={{ fontFamily: 'var(--font-mono)', fontSize: '10px', color: '#93c5fd' }}>
                    {d.size} received · Streaming via CDP...
                  </div>
                ) : (
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      gap: '8px',
                      fontFamily: 'var(--font-mono)',
                      fontSize: '10px',
                      color: 'var(--text-muted)',
                    }}
                  >
                    <span>Completed {d.when}</span>
                    <div style={{ display: 'flex', gap: '4px' }}>
                      <button
                        type="button"
                        className="fav-chip"
                        onClick={() => {
                          onAttachToComposer?.({
                            id: d.id,
                            filename: d.name,
                            path: d.path,
                            dims: d.size,
                            url: 'cdp-download',
                          });
                          setShowDownloadsPopover(false);
                        }}
                        title="Attach file path into active agent composer"
                      >
                        + CHAT
                      </button>
                      <button
                        type="button"
                        className="fav-chip"
                        onClick={async () => {
                          try {
                            const tok = apiToken || localStorage.getItem('aim-token') || '';
                            const r = await fetch(`/api/browser/downloads/${encodeURIComponent(d.raw_name)}`, {
                              headers: tok ? { 'x-api-token': tok } : {},
                            });
                            if (!r.ok) return;
                            const blob = await r.blob();
                            const url = URL.createObjectURL(blob);
                            const a = document.createElement('a');
                            a.href = url;
                            a.download = d.name;
                            a.click();
                            URL.revokeObjectURL(url);
                          } catch {}
                        }}
                        title="Save downloaded file"
                      >
                        SAVE
                      </button>
                    </div>
                  </div>
                )}
              </div>
            ))
          )}

          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: '8px',
              paddingTop: '4px',
              borderTop: '1px solid var(--border-hairline)',
              flexWrap: 'wrap',
            }}
          >
            <span
              style={{
                fontFamily: 'var(--font-mono)',
                fontSize: '9.5px',
                color: 'var(--text-muted)',
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
                maxWidth: '210px',
              }}
              title={browserSettings?.effective_download_dir || '~/Downloads/aim-browser'}
            >
              DIR: {browserSettings?.effective_download_dir || '~/Downloads/aim-browser'}
            </span>
            <div style={{ display: 'flex', gap: '4px' }}>
              <button
                type="button"
                className="fav-chip"
                onClick={handleOpenDownloadSettingsModal}
                title="Change where Co-Pilot Chrome saves downloaded files"
              >
                CHANGE FOLDER
              </button>
              <button
                type="button"
                className="fav-chip"
                onClick={handleOpenChromeSettings}
                title="Open chrome://settings inside Co-Pilot Browser"
              >
                CHROME SETTINGS
              </button>
            </div>
          </div>
        </div>
      )}

      {showDownloadSettingsModal && (
        <div
          className="modal-backdrop"
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(2, 6, 12, 0.72)',
            zIndex: 1200,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            padding: '16px',
          }}
          onClick={() => setShowDownloadSettingsModal(false)}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Co-Pilot Download Folder Settings"
            style={{
              width: '100%',
              maxWidth: '480px',
              background: 'var(--bg-elevated, #0b1220)',
              border: '1px solid var(--border-accent, rgba(0, 255, 163, 0.35))',
              borderRadius: '10px',
              padding: '16px',
              display: 'flex',
              flexDirection: 'column',
              gap: '12px',
              boxShadow: '0 20px 50px rgba(0,0,0,0.6)',
            }}
            onClick={(e) => e.stopPropagation()}
          >
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <span style={{ fontFamily: 'var(--font-mono)', fontSize: '11.5px', fontWeight: 700, color: 'var(--accent)', letterSpacing: '0.08em' }}>
                CO-PILOT DOWNLOAD FOLDER
              </span>
              <button
                type="button"
                className="ghost-btn"
                style={{ height: '22px', padding: '0 6px' }}
                onClick={() => setShowDownloadSettingsModal(false)}
                aria-label="Close download folder modal"
              >
                ×
              </button>
            </div>

            <div style={{ fontFamily: 'var(--font-mono)', fontSize: '10.5px', color: 'var(--text-muted)', lineHeight: 1.45 }}>
              Co-Pilot Chrome routes all downloads directly to this server folder (applied immediately to open tabs).
              {browserSettings?.env_override && (
                <div style={{ marginTop: '4px', color: '#fbbf24' }}>
                  Note: AIM_BROWSER_DOWNLOAD_DIR environment variable is set and overrides saved settings.
                </div>
              )}
            </div>

            {resolveDownloadDirPresets(browserSettings).length > 0 && (
              <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
                {resolveDownloadDirPresets(browserSettings).map((preset) => (
                  <button
                    key={preset.id}
                    type="button"
                    className={`fav-chip ${downloadDirInput === preset.path ? 'active' : ''}`}
                    onClick={() => setDownloadDirInput(preset.path)}
                    title={preset.path}
                  >
                    {preset.label}
                  </button>
                ))}
              </div>
            )}

            <form
              onSubmit={(e) => {
                e.preventDefault();
                handleSaveDownloadDir(downloadDirInput);
              }}
              style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}
            >
              <input
                type="text"
                className="cp-url-input"
                value={downloadDirInput}
                onChange={(e) => setDownloadDirInput(e.target.value)}
                placeholder="~/Downloads or ~/Downloads/aim-browser"
                aria-label="Download folder path"
                autoFocus
              />
              {downloadSettingsError && (
                <div style={{ fontFamily: 'var(--font-mono)', fontSize: '10.5px', color: '#fca5a5' }}>
                  {downloadSettingsError}
                </div>
              )}
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px', flexWrap: 'wrap' }}>
                <button
                  type="button"
                  className="fav-chip"
                  onClick={handleOpenChromeSettings}
                  title="Open chrome://settings in a new Co-Pilot tab"
                >
                  OPEN chrome://settings
                </button>
                <div style={{ display: 'flex', gap: '6px' }}>
                  <button
                    type="button"
                    className="fav-chip"
                    disabled={savingDownloadSettings}
                    onClick={() => handleSaveDownloadDir('')}
                  >
                    RESET DEFAULT
                  </button>
                  <button
                    type="button"
                    className="fav-chip"
                    onClick={() => setShowDownloadSettingsModal(false)}
                  >
                    CANCEL
                  </button>
                  <button
                    type="submit"
                    className="subbar-util-btn active"
                    disabled={savingDownloadSettings}
                  >
                    {savingDownloadSettings ? 'SAVING...' : 'SAVE FOLDER'}
                  </button>
                </div>
              </div>
            </form>
          </div>
        </div>
      )}

      {sessionLacksLease && (
        <div
          style={{
            padding: '5px 12px',
            background: 'rgba(245, 158, 11, 0.1)',
            borderBottom: '1px solid rgba(245, 158, 11, 0.35)',
            fontFamily: 'var(--font-mono)',
            fontSize: '10px',
            color: '#fbbf24',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: '8px',
          }}
        >
          <span>{activeSession.toUpperCase()} HAS NO OPEN BROWSER LEASE · Showing shared fleet tabs</span>
          <button type="button" className="fav-chip" onClick={onClose}>
            TERMINAL ONLY
          </button>
        </div>
      )}

      {daemonRunning && (downloadNotice || statusMsg) && (
        <div
          style={{
            padding: '5px 12px',
            background:
              downloadNotice?.kind === 'error'
                ? 'rgba(239, 68, 68, 0.14)'
                : downloadNotice?.kind === 'completed'
                  ? 'rgba(0, 255, 163, 0.1)'
                  : 'rgba(56, 189, 248, 0.1)',
            borderBottom:
              downloadNotice?.kind === 'error'
                ? '1px solid rgba(239, 68, 68, 0.45)'
                : downloadNotice?.kind === 'completed'
                  ? '1px solid rgba(0, 255, 163, 0.35)'
                  : '1px solid rgba(56, 189, 248, 0.35)',
            fontFamily: 'var(--font-mono)',
            fontSize: '10.5px',
            color:
              downloadNotice?.kind === 'error'
                ? '#fca5a5'
                : downloadNotice?.kind === 'completed'
                  ? 'var(--accent)'
                  : '#93c5fd',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: '8px',
          }}
        >
          <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
            {downloadNotice?.message || statusMsg}
          </span>
          <div style={{ display: 'flex', alignItems: 'center', gap: '6px', flexShrink: 0 }}>
            {downloadNotice?.kind === 'completed' && (
              <button
                type="button"
                className="fav-chip"
                onClick={() => {
                  setShowDownloadsPopover(true);
                  fetchDownloads();
                }}
              >
                DOWNLOADS ({visibleDownloads.length})
              </button>
            )}
            <button
              type="button"
              className="ghost-btn"
              style={{ height: '20px', padding: '0 5px', fontSize: '11px' }}
              onClick={() => {
                setDownloadNotice(null);
                setStatusMsg('');
              }}
              aria-label="Dismiss browser notice"
            >
              ×
            </button>
          </div>
        </div>
      )}

      {/* Multi-Tab Co-Pilot Strip (Emerald Matrix Lucide Chrome — #260, #275) */}
      <div className="copilot-tabs-row">
        {tabs.map((t) => {
          const isSelected = t.id === activeTargetId;
          const tabHud = resolveHudForTarget(hudByTarget, null, t.id);
          const tabAgent = resolveTabAgentInfo(t, tabHud, fleet);
          const isWaitingHuman = Boolean(t.waitingForHuman);
          const chipStyle = tabAgent
            ? { '--agent-color': tabAgent.color.hex, '--agent-rgb': tabAgent.color.rgb }
            : undefined;
          const tabLabel = tabAgent
            ? `${tabAgent.agentKey}${tabAgent.sublabel ? ` // ${tabAgent.sublabel}` : ''}`
            : (t.title || 'Operator Tab').slice(0, 24);

          return (
            <div
              key={t.id}
              draggable
              onDragStart={(e) => {
                setDraggingTabId(t.id);
                if (e.dataTransfer) {
                  e.dataTransfer.effectAllowed = 'move';
                  e.dataTransfer.setData('text/aim-tab-id', t.id);
                }
              }}
              onDragOver={(e) => {
                e.preventDefault();
                if (dragOverTabId !== t.id) setDragOverTabId(t.id);
              }}
              onDragLeave={() => {
                if (dragOverTabId === t.id) setDragOverTabId('');
              }}
              onDrop={(e) => handleTabDrop(e, t.id)}
              onDragEnd={() => {
                setDraggingTabId('');
                setDragOverTabId('');
              }}
              className={`cp-tab ${isSelected ? 'active' : ''} ${t.pinned ? 'is-pinned' : ''} ${tabAgent ? 'agent-tab' : ''} ${
                isWaitingHuman ? 'waiting-human-tab' : ''
              } ${draggingTabId === t.id ? 'is-dragging' : ''} ${
                dragOverTabId === t.id && draggingTabId !== t.id ? 'is-drag-over' : ''
              }`}
              style={chipStyle}
              onMouseDown={preventMiddleClickAutoscroll}
              onAuxClick={(e) => {
                if (!t.pinned) handleTabAuxClose(e, (ev) => handleCloseTab(ev, t.id));
              }}
              onContextMenu={(e) => {
                e.preventDefault();
                e.stopPropagation();
                const pos = clampFloatingMenuPosition(
                  e.clientX,
                  e.clientY,
                  typeof window !== 'undefined' ? window.innerWidth : 1280,
                  typeof window !== 'undefined' ? window.innerHeight : 800,
                  232,
                  340
                );
                setContextMenu(null);
                setTabContextMenu({ tabId: t.id, left: pos.left, top: pos.top });
              }}
              onClick={() => handleSelectTab(t)}
              title={`${t.title || ''}\n${t.url || ''}\n${t.pinned ? '(Pinned — right-click to unpin)' : '(Drag to reorder · Right-click for options)'}${
                isWaitingHuman ? `\n✋ WAITING FOR HUMAN: ${t.waitingForHuman.reason}` : ''
              }${
                tabAgent
                  ? `\nAgent: ${tabAgent.agentKey} (${tabAgent.color.name})${
                      tabAgent.sublabel ? ` · Lease: ${tabAgent.sublabel}` : ''
                    }${tabAgent.isWorking ? ' — ACTIVE' : ''}`
                  : ''
              }`}
            >
              {t.pinned && (
                <span className="cp-tab-pin-mark" title="Pinned tab (protected from closing)">
                  <Icon name="pin" size={10} />
                </span>
              )}
              {isWaitingHuman ? (
                <span title="Waiting for Operator sign-in / 2FA">✋</span>
              ) : tabAgent ? (
                <span
                  className="project-pill-dot"
                  style={{
                    background: tabAgent.color.hex,
                    boxShadow: `0 0 8px ${tabAgent.color.hex}`,
                  }}
                />
              ) : (
                <Icon name="globe" size={12} />
              )}
              <span>{tabLabel}</span>
              {(() => {
                const spk = resolveTabSpeakerUi(t, tabLabel);
                return (
                  <button
                    type="button"
                    className={`cp-tab-audio ${spk.muted ? 'is-muted' : ''}`}
                    draggable={false}
                    onMouseDown={(e) => {
                      preventMiddleClickAutoscroll(e);
                      e.stopPropagation();
                    }}
                    onClick={(e) => handleToggleTabMute(e, t)}
                    aria-label={spk.ariaLabel}
                    aria-pressed={spk.muted}
                    title={spk.title}
                  >
                    <Icon name={spk.icon} size={12} />
                  </button>
                );
              })()}
              {!t.pinned && (
                <button
                  type="button"
                  className="cp-tab-close"
                  draggable={false}
                  onMouseDown={(e) => {
                    preventMiddleClickAutoscroll(e);
                    e.stopPropagation();
                  }}
                  onClick={(e) => handleCloseTab(e, t.id)}
                  aria-label={`Close ${tabLabel}`}
                  title="Close browser tab"
                >
                  <Icon name="close" size={13} />
                </button>
              )}
            </div>
          );
        })}
        <button
          type="button"
          className="fav-chip"
          style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}
          onClick={() => handleNewTab('')}
          disabled={!daemonRunning}
          title={`Open new browser tab (${resolveNewTabUrl(browserSettings, '')})`}
        >
          <Icon name="plus" size={11} />
          <span>TAB</span>
        </button>
        {tabs.length > 0 && (
          <button
            type="button"
            className="fav-chip"
            style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}
            onClick={handleCloseAllTabs}
            disabled={!daemonRunning}
            title="Close all open browser tabs"
          >
            <Icon name="close" size={11} />
            <span>CLOSE ALL</span>
          </button>
        )}
        {recentlyClosedTabs.length > 0 && (
          <button
            type="button"
            className="fav-chip"
            style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}
            onClick={handleReopenClosedTab}
            title={`Reopen recently closed tab (${recentlyClosedTabs[0].title || recentlyClosedTabs[0].url}) · Ctrl+Shift+T`}
          >
            <Icon name="history" size={11} />
            <span>REOPEN</span>
          </button>
        )}
      </div>

      {tabContextMenu && (() => {
        const menuTab = tabs.find((t) => t.id === tabContextMenu.tabId);
        if (!menuTab) return null;
        const otherMutable = getOtherMutableTabIds(tabs, menuTab.id);
        const otherClosable = getOtherClosableTabIds(tabs, menuTab.id);
        const rightClosable = getRightClosableTabIds(tabs, menuTab.id);
        const canBookmark = Boolean(menuTab.url && menuTab.url !== 'about:blank');
        return (
          <div
            role="menu"
            aria-label="Browser tab options"
            className="cp-tab-context-menu"
            style={{
              position: 'fixed',
              left: `${tabContextMenu.left}px`,
              top: `${tabContextMenu.top}px`,
              zIndex: 1300,
              minWidth: '220px',
              background: 'var(--bg-elevated, #0b1220)',
              border: '1px solid var(--border-accent, rgba(0, 255, 163, 0.35))',
              borderRadius: '10px',
              padding: '5px',
              display: 'flex',
              flexDirection: 'column',
              gap: '2px',
              boxShadow: '0 16px 40px rgba(0, 0, 0, 0.65)',
            }}
            onMouseDown={(e) => e.stopPropagation()}
            onContextMenu={(e) => e.preventDefault()}
          >
            <button
              type="button"
              role="menuitem"
              className="pop-item"
              style={{ height: '30px', padding: '0 9px', justifyContent: 'flex-start', gap: '8px' }}
              onClick={() => {
                setTabContextMenu(null);
                handleToggleTabMute(null, menuTab);
              }}
            >
              <Icon name={menuTab.muted ? 'volume' : 'volumeOff'} size={13} />
              <span>{menuTab.muted ? 'Unmute Tab' : 'Mute Tab'}</span>
            </button>
            <button
              type="button"
              role="menuitem"
              className="pop-item"
              disabled={otherMutable.length === 0}
              style={{ height: '30px', padding: '0 9px', justifyContent: 'flex-start', gap: '8px', opacity: otherMutable.length === 0 ? 0.45 : 1 }}
              onClick={() => {
                setTabContextMenu(null);
                handleMuteOtherTabs(menuTab);
              }}
            >
              <Icon name="volumeOff" size={13} />
              <span>Mute All Other Tabs</span>
            </button>

            <div style={{ height: '1px', background: 'var(--border-hairline)', margin: '2px 4px' }} />

            <button
              type="button"
              role="menuitem"
              className="pop-item"
              style={{ height: '30px', padding: '0 9px', justifyContent: 'flex-start', gap: '8px' }}
              onClick={() => {
                setTabContextMenu(null);
                handleToggleTabPin(menuTab);
              }}
            >
              <Icon name="pin" size={13} />
              <span>{menuTab.pinned ? 'Unpin Tab' : 'Pin Tab'}</span>
            </button>
            <button
              type="button"
              role="menuitem"
              className="pop-item"
              style={{ height: '30px', padding: '0 9px', justifyContent: 'flex-start', gap: '8px' }}
              onClick={() => {
                setTabContextMenu(null);
                handleReloadTab(menuTab);
              }}
            >
              <Icon name="refresh" size={13} />
              <span>Reload Tab</span>
            </button>
            <button
              type="button"
              role="menuitem"
              className="pop-item"
              style={{ height: '30px', padding: '0 9px', justifyContent: 'flex-start', gap: '8px' }}
              onClick={() => {
                setTabContextMenu(null);
                handleDuplicateTab(menuTab);
              }}
            >
              <Icon name="copyText" size={13} />
              <span>Duplicate Tab</span>
            </button>

            <div style={{ height: '1px', background: 'var(--border-hairline)', margin: '2px 4px' }} />

            <button
              type="button"
              role="menuitem"
              className="pop-item"
              style={{ height: '30px', padding: '0 9px', justifyContent: 'flex-start', gap: '8px' }}
              onClick={() => {
                setTabContextMenu(null);
                handleCopyTabUrl(menuTab);
              }}
            >
              <Icon name="link" size={13} />
              <span>Copy Tab URL</span>
            </button>
            <button
              type="button"
              role="menuitem"
              className="pop-item"
              disabled={!canBookmark}
              style={{ height: '30px', padding: '0 9px', justifyContent: 'flex-start', gap: '8px', opacity: canBookmark ? 1 : 0.45 }}
              onClick={() => {
                setTabContextMenu(null);
                handleBookmarkTab(menuTab);
              }}
            >
              <Icon name="star" size={13} />
              <span>Bookmark Tab</span>
            </button>

            <div style={{ height: '1px', background: 'var(--border-hairline)', margin: '2px 4px' }} />

            <button
              type="button"
              role="menuitem"
              className="pop-item"
              disabled={Boolean(menuTab.pinned)}
              style={{ height: '30px', padding: '0 9px', justifyContent: 'flex-start', gap: '8px', opacity: menuTab.pinned ? 0.45 : 1 }}
              onClick={() => {
                setTabContextMenu(null);
                handleCloseTab(null, menuTab.id);
              }}
            >
              <Icon name="close" size={13} />
              <span>{menuTab.pinned ? 'Close Tab (Unpin First)' : 'Close Tab'}</span>
            </button>
            <button
              type="button"
              role="menuitem"
              className="pop-item"
              disabled={otherClosable.length === 0}
              style={{ height: '30px', padding: '0 9px', justifyContent: 'flex-start', gap: '8px', opacity: otherClosable.length === 0 ? 0.45 : 1 }}
              onClick={() => {
                setTabContextMenu(null);
                handleCloseMultipleTabs(otherClosable);
              }}
            >
              <Icon name="close" size={13} />
              <span>Close Other Tabs</span>
            </button>
            <button
              type="button"
              role="menuitem"
              className="pop-item"
              disabled={rightClosable.length === 0}
              style={{ height: '30px', padding: '0 9px', justifyContent: 'flex-start', gap: '8px', opacity: rightClosable.length === 0 ? 0.45 : 1 }}
              onClick={() => {
                setTabContextMenu(null);
                handleCloseMultipleTabs(rightClosable);
              }}
            >
              <Icon name="close" size={13} />
              <span>Close Tabs to the Right</span>
            </button>
          </div>
        );
      })()}

      {/* 1-Click Human Login / 2FA Takeover & Resume Banner (#275, aim-browser#15) */}
      {(() => {
        const waitingTab =
          (activeTabObj?.waitingForHuman ? activeTabObj : null) ||
          tabs.find((t) => Boolean(t.waitingForHuman)) ||
          null;
        if (!waitingTab?.waitingForHuman) return null;
        const wHud = resolveHudForTarget(hudByTarget, null, waitingTab.id);
        const wAgent = resolveTabAgentInfo(waitingTab, wHud, fleet);
        const ownerName = (wAgent?.agentKey || waitingTab.actor || waitingTab.lease || 'agent').toUpperCase();
        const hasLinkedFleetSession = Boolean(
          (waitingTab.session && fleet.some((f) => f?.session_name === waitingTab.session)) ||
            (wAgent?.agentKey &&
              fleet.some((f) => f?.session_name?.toLowerCase() === wAgent.agentKey.toLowerCase()))
        );
        const isCurrentTab = waitingTab.id === activeTargetId;
        const takeoverActive = isCurrentTab && controlMode && showTextBar;

        return (
          <div className="browser-human-gate-banner" role="alert">
            <div style={{ display: 'flex', alignItems: 'center', gap: '7px', minWidth: 0, flex: '1 1 auto' }}>
              <span>✋</span>
              <span style={{ fontWeight: 700, letterSpacing: '0.05em' }}>
                {ownerName} NEEDS LOGIN / 2FA:
              </span>
              <span style={{ color: 'var(--text-primary)', overflowWrap: 'anywhere' }}>
                {waitingTab.waitingForHuman.reason}
              </span>
            </div>
            <div className="browser-human-gate-actions">
              <button
                type="button"
                className={`browser-takeover-cta ${takeoverActive ? 'active' : ''}`}
                onClick={() => handleTakeControlForTab(waitingTab)}
                title="Focus blocked tab, enable interactive pointer/keyboard Control ON, and open the 2FA injection bar"
              >
                <Icon name="gamepad" size={12} />
                <span>{takeoverActive ? 'IN CONTROL · 2FA READY' : 'TAKE CONTROL & 2FA'}</span>
              </button>
              {hasDisplay && (
                <button
                  type="button"
                  className="fav-chip"
                  disabled={switchingWindowMode}
                  onClick={() => handleStartCleanSignIn(waitingTab.url || '')}
                  title="Recommended for Passkeys, Google / SSO & 2FA: open stock desktop Chrome on this exact profile, authenticate cleanly, then click Save Cookies & Resume Co-Pilot"
                >
                  <Icon name="shield" size={11} />
                  <span>CLEAN DESKTOP LOGIN</span>
                </button>
              )}
              {hasLinkedFleetSession && onSendSessionCommand && (
                <button
                  type="button"
                  className={`fav-chip ${sendContinueOnResume ? 'active' : ''}`}
                  onClick={() => setSendContinueOnResume((prev) => !prev)}
                  title='Toggle automatically sending "continue" to the owning tmux session on Resume'
                >
                  {sendContinueOnResume ? 'AUTO-CONTINUE: ON' : 'AUTO-CONTINUE: OFF'}
                </button>
              )}
              <button
                type="button"
                className="browser-resume-cta"
                disabled={resumingLease}
                onClick={() => handleResumeAgentFromHold(waitingTab)}
                title="Clear waitingForHuman hold, restore Watch-Only mode, and resume the agent"
              >
                <Icon name="check" size={12} />
                <span>{resumingLease ? 'RESUMING...' : 'RESUME AGENT'}</span>
              </button>
            </div>
          </div>
        );
      })()}

      {/* Address & Navigation Bar */}
      <form className="cp-url-bar" onSubmit={handleNavigateSubmit}>
        <button
          type="button"
          className="fav-chip"
          disabled={!daemonRunning}
          onClick={() => sendWs({ type: 'back' })}
          title="Back"
        >
          ←
        </button>
        <button
          type="button"
          className="fav-chip"
          disabled={!daemonRunning}
          onClick={() => sendWs({ type: 'forward' })}
          title="Forward"
        >
          →
        </button>
        <button
          type="button"
          className="fav-chip"
          style={{ display: 'inline-flex', alignItems: 'center', justifyContent: 'center' }}
          disabled={!daemonRunning}
          onClick={() => sendWs({ type: 'reload' })}
          title="Reload page"
        >
          <Icon name="refresh" size={11} />
        </button>
        <input
          ref={urlInputRef}
          type="text"
          className="cp-url-input"
          placeholder="https://... or localhost:5173"
          value={addressInput}
          onFocus={() => {
            urlInputFocusedRef.current = true;
          }}
          onBlur={() => {
            urlInputFocusedRef.current = false;
          }}
          onChange={(e) => setAddressInput(e.target.value)}
        />
        <button
          type="button"
          className="fav-chip"
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            justifyContent: 'center',
            ...(matchedFavorite ? { color: '#eab308', borderColor: '#eab308' } : {}),
          }}
          disabled={!normCandidate}
          onClick={() => handleToggleFavorite('')}
          title={matchedFavorite ? 'Remove from Favorites' : 'Save URL to Favorites'}
        >
          <Icon name="star" size={12} />
        </button>
        <button type="submit" className="subbar-util-btn active">
          GO
        </button>
        {isFilePreviewUrl(activeTabObj?.url || addressInput) && (
          <>
            {onOpenFileInExplorer && (
              <button
                type="button"
                className="fav-chip"
                onClick={() => {
                  const p = extractLocalPathFromBrowserUrl(activeTabObj?.url || addressInput);
                  if (p) onOpenFileInExplorer(p);
                }}
                title="Open this file in the Files Explorer & Editor"
              >
                FILES
              </button>
            )}
            <button
              type="button"
              className="fav-chip"
              onClick={async () => {
                const p = extractLocalPathFromBrowserUrl(activeTabObj?.url || addressInput);
                if (!p) return;
                try {
                  await mintAndOpenInLocalBrowser(p);
                } catch (err) {
                  setStatusMsg(err.message);
                }
              }}
              title="Open this file in your local PC browser tab"
            >
              PC TAB
            </button>
          </>
        )}
      </form>

      {/* Compact Persistent Favorites Bar with Folders, Rename & Drag-and-Drop (#250, #329) */}
      <div
        className={`cp-fav-bar ${dragOverFavKey === 'ROOT_BAR' ? 'is-drag-over' : ''}`}
        onDragOver={(e) => {
          if (!draggingFavId) return;
          e.preventDefault();
          setDragOverFavKey('ROOT_BAR');
        }}
        onDragLeave={() => {
          if (dragOverFavKey === 'ROOT_BAR') setDragOverFavKey('');
        }}
        onDrop={handleDropFavoriteToRootBar}
      >
        <span
          style={{ color: '#eab308', display: 'inline-flex', alignItems: 'center', gap: '4px' }}
          title="Drop a folder bookmark here to move it back onto the main Favorites bar"
        >
          <Icon name="star" size={12} />
        </span>

        {rootFavorites.length === 0 && (
          <button
            type="button"
            className="fav-chip"
            disabled={!normCandidate}
            onClick={() => handleToggleFavorite('')}
            title="Bookmark the current URL for 1-click access on desktop & mobile"
          >
            + PIN CURRENT URL
          </button>
        )}

        {rootFavorites.map((item) => {
          const isFolder = item.type === 'folder';
          const folderCount = isFolder
            ? favorites.filter((x) => x.type !== 'folder' && x.folderId === item.id).length
            : 0;
          const isActiveChip = isFolder
            ? openFolderId === item.id
            : Boolean(normCandidate && normalizeComparableUrl(item.url) === normCandidate);

          return (
            <span
              key={item.id}
              draggable
              onDragStart={(e) => {
                e.stopPropagation();
                setDraggingFavId(item.id);
                if (e.dataTransfer) {
                  e.dataTransfer.effectAllowed = 'move';
                  e.dataTransfer.setData('text/aim-fav-id', item.id);
                }
              }}
              onDragOver={(e) => {
                e.preventDefault();
                e.stopPropagation();
                if (dragOverFavKey !== item.id) setDragOverFavKey(item.id);
              }}
              onDragLeave={(e) => {
                e.stopPropagation();
                if (dragOverFavKey === item.id) setDragOverFavKey('');
              }}
              onDrop={(e) => handleFavoriteDropOnItem(e, item)}
              onDragEnd={() => {
                setDraggingFavId('');
                setDragOverFavKey('');
              }}
              onContextMenu={(e) => startEditingFavItem(e, item)}
              className={`fav-chip ${isActiveChip ? 'active' : ''} ${
                draggingFavId === item.id ? 'is-dragging' : ''
              } ${dragOverFavKey === item.id && draggingFavId !== item.id ? 'is-drag-over' : ''}`}
              style={{ display: 'inline-flex', alignItems: 'center', gap: '5px' }}
              onClick={(e) => {
                if (isFolder) {
                  setOpenFolderId((prev) => (prev === item.id ? '' : item.id));
                } else {
                  setOpenFolderId('');
                  handleOpenFavorite(item, e.ctrlKey || e.metaKey);
                }
              }}
              onAuxClick={(e) => {
                if (!isFolder && e.button === 1) {
                  e.preventDefault();
                  handleOpenFavorite(item, true);
                }
              }}
              title={
                isFolder
                  ? `Folder: ${item.title} (${folderCount})\nClick to open · Drag bookmarks here to file into folder · Right-click or ✎ to rename`
                  : `${item.title}\n${item.url}\nClick to open · Drag to reorder or drop onto a folder · Right-click or ✎ to rename`
              }
            >
              {isFolder && <Icon name="folder" size={11} />}
              <span>{isFolder ? `${item.title} (${folderCount})` : item.title}</span>
              {isFolder && <Icon name={openFolderId === item.id ? 'chevronDown' : 'chevronRight'} size={10} />}
              <span
                style={{ opacity: 0.6 }}
                onClick={(e) => startEditingFavItem(e, item)}
                title={isFolder ? 'Rename folder' : 'Rename / edit favorite or move folder'}
              >
                ✎
              </span>
              <span
                style={{ opacity: 0.55 }}
                onClick={(e) => handleDeleteFavoriteChip(e, item.id)}
                title={isFolder ? 'Delete folder (keeps bookmarks on root bar)' : 'Remove favorite'}
              >
                ×
              </span>
            </span>
          );
        })}

        <button
          type="button"
          className={`fav-chip ${creatingFolder ? 'active' : ''}`}
          style={{ display: 'inline-flex', alignItems: 'center', gap: '4px', marginLeft: 'auto' }}
          onClick={() => {
            setCreatingFolder((prev) => !prev);
            setEditingFavItem(null);
          }}
          title="Create a new Favorites folder"
        >
          <Icon name="folderPlus" size={11} />
          <span>FOLDER</span>
        </button>
      </div>

      {/* Inline Create Folder Bar (#329) */}
      {creatingFolder && (
        <form
          onSubmit={handleCreateFavoriteFolder}
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: '6px',
            padding: '5px 12px',
            borderBottom: '1px solid var(--border-hairline)',
            background: 'var(--bg-subtle)',
          }}
        >
          <Icon name="folderPlus" size={13} />
          <input
            type="text"
            className="cp-url-input"
            placeholder="New folder name (e.g. Google Tools, Research, Leads)..."
            value={newFolderTitle}
            onChange={(e) => setNewFolderTitle(e.target.value)}
            autoFocus
          />
          <button type="submit" className="subbar-util-btn active">
            CREATE
          </button>
          <button
            type="button"
            className="fav-chip"
            onClick={() => {
              setCreatingFolder(false);
              setNewFolderTitle('');
            }}
          >
            CANCEL
          </button>
        </form>
      )}

      {/* Inline Rename / Move / Edit Favorite or Folder Bar (#329) */}
      {editingFavItem && (
        <form
          onSubmit={handleSaveEditedFavItem}
          style={{
            display: 'flex',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: '6px',
            padding: '6px 12px',
            borderBottom: '1px solid var(--border-hairline)',
            background: 'var(--bg-subtle)',
          }}
        >
          <Icon name="edit" size={12} />
          <input
            type="text"
            className="cp-url-input"
            style={{ flex: '1 1 140px' }}
            placeholder={editingFavItem.type === 'folder' ? 'Folder name' : 'Bookmark name'}
            value={editingFavItem.title}
            onChange={(e) => setEditingFavItem((prev) => ({ ...prev, title: e.target.value }))}
            autoFocus
          />
          {editingFavItem.type !== 'folder' && (
            <>
              <input
                type="text"
                className="cp-url-input"
                style={{ flex: '2 1 180px' }}
                placeholder="https://..."
                value={editingFavItem.url}
                onChange={(e) => setEditingFavItem((prev) => ({ ...prev, url: e.target.value }))}
              />
              <select
                className="cp-url-input"
                style={{ flex: '0 1 150px', cursor: 'pointer' }}
                value={editingFavItem.folderId || ''}
                onChange={(e) => setEditingFavItem((prev) => ({ ...prev, folderId: e.target.value }))}
                title="Choose folder or Root Bar"
              >
                <option value="">★ Root Bar</option>
                {favoriteFolders.map((fld) => (
                  <option key={fld.id} value={fld.id}>
                    📁 {fld.title}
                  </option>
                ))}
              </select>
            </>
          )}
          <button type="submit" className="subbar-util-btn active">
            SAVE
          </button>
          <button
            type="button"
            className="fav-chip"
            onClick={(e) => handleDeleteFavoriteChip(e, editingFavItem.id)}
          >
            DELETE
          </button>
          <button type="button" className="fav-chip" onClick={() => setEditingFavItem(null)}>
            CANCEL
          </button>
        </form>
      )}

      {/* Open Folder Contents Tray — Unclipped Outside .cp-fav-bar (#329) */}
      {activeOpenFolder && (
        <div className="cp-fav-folder-tray">
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px', flexWrap: 'wrap' }}>
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '6px', fontFamily: 'var(--font-mono)', fontSize: '10.5px', fontWeight: 700, color: 'var(--accent)' }}>
              <Icon name="folder" size={12} />
              <span>{activeOpenFolder.title.toUpperCase()}</span>
            </span>
            <div style={{ display: 'flex', alignItems: 'center', gap: '5px', flexWrap: 'wrap' }}>
              {openFolderBookmarks.length > 0 && (
                <button
                  type="button"
                  className="subbar-util-btn active"
                  onClick={() => handleOpenAllInFolder(openFolderBookmarks)}
                  title="Open every bookmark in this folder as browser tabs"
                >
                  OPEN ALL ({openFolderBookmarks.length})
                </button>
              )}
              <button
                type="button"
                className="fav-chip"
                disabled={!normCandidate}
                onClick={() => handleToggleFavorite(activeOpenFolder.id)}
                title="Save the current URL directly inside this folder"
              >
                + ADD CURRENT URL
              </button>
              <button
                type="button"
                className="fav-chip"
                onClick={(e) => startEditingFavItem(e, activeOpenFolder)}
              >
                RENAME
              </button>
              <button
                type="button"
                className="fav-chip"
                onClick={() => setOpenFolderId('')}
              >
                CLOSE
              </button>
            </div>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: '6px' }}>
            {openFolderBookmarks.length === 0 ? (
              <span style={{ fontFamily: 'var(--font-mono)', fontSize: '10.5px', color: 'var(--text-muted)' }}>
                Folder is empty — drag any bookmark onto "{activeOpenFolder.title}" or click + ADD CURRENT URL.
              </span>
            ) : (
              openFolderBookmarks.map((bm) => (
                <span
                  key={bm.id}
                  draggable
                  onDragStart={(e) => {
                    setDraggingFavId(bm.id);
                    if (e.dataTransfer) {
                      e.dataTransfer.effectAllowed = 'move';
                      e.dataTransfer.setData('text/aim-fav-id', bm.id);
                    }
                  }}
                  onDragOver={(e) => {
                    e.preventDefault();
                    if (dragOverFavKey !== bm.id) setDragOverFavKey(bm.id);
                  }}
                  onDragLeave={() => {
                    if (dragOverFavKey === bm.id) setDragOverFavKey('');
                  }}
                  onDrop={(e) => handleFavoriteDropOnItem(e, bm)}
                  onDragEnd={() => {
                    setDraggingFavId('');
                    setDragOverFavKey('');
                  }}
                  onContextMenu={(e) => startEditingFavItem(e, bm)}
                  className={`fav-chip ${
                    normCandidate && normalizeComparableUrl(bm.url) === normCandidate ? 'active' : ''
                  } ${draggingFavId === bm.id ? 'is-dragging' : ''} ${
                    dragOverFavKey === bm.id && draggingFavId !== bm.id ? 'is-drag-over' : ''
                  }`}
                  style={{ display: 'inline-flex', alignItems: 'center', gap: '5px' }}
                  onClick={(e) => handleOpenFavorite(bm, e.ctrlKey || e.metaKey)}
                  onAuxClick={(e) => {
                    if (e.button === 1) {
                      e.preventDefault();
                      handleOpenFavorite(bm, true);
                    }
                  }}
                  title={`${bm.title}\n${bm.url}\n(Drag to reorder, drop onto ★ Bar to unfile, or click ✎ to edit)`}
                >
                  <span>{bm.title}</span>
                  <span
                    style={{ opacity: 0.6 }}
                    onClick={(e) => startEditingFavItem(e, bm)}
                    title="Rename / edit URL / move folder"
                  >
                    ✎
                  </span>
                  <span
                    style={{ opacity: 0.55 }}
                    onClick={(e) => handleDeleteFavoriteChip(e, bm.id)}
                    title="Remove favorite"
                  >
                    ×
                  </span>
                </span>
              ))
            )}
          </div>
        </div>
      )}

      {/* Event-Driven JS alert/confirm/prompt Unblocker (#330 — Zero Permanent Clutter) */}
      {activeJsDialog && daemonRunning && (
        <div className="browser-human-gate-banner" role="alert">
          <div style={{ display: 'flex', alignItems: 'center', gap: '7px', minWidth: 0, flex: '1 1 240px' }}>
            <Icon name="alert" size={13} />
            <span style={{ fontWeight: 700, letterSpacing: '0.05em' }}>
              PAGE {(activeJsDialog.dialogType || 'ALERT').toUpperCase()}:
            </span>
            <span style={{ color: 'var(--text-primary)', overflowWrap: 'anywhere' }}>
              {activeJsDialog.message || '(empty dialog)'}
            </span>
          </div>
          <div className="browser-human-gate-actions">
            {activeJsDialog.dialogType === 'prompt' && (
              <input
                type="text"
                className="cp-url-input"
                style={{ width: '180px' }}
                value={dialogPromptInput}
                onChange={(e) => setDialogPromptInput(e.target.value)}
                placeholder="Prompt response..."
                autoFocus
              />
            )}
            <button
              type="button"
              className="browser-resume-cta"
              onClick={() => handleResolveJsDialog(true)}
            >
              <Icon name="check" size={12} />
              <span>OK / ACCEPT</span>
            </button>
            {activeJsDialog.dialogType !== 'alert' && (
              <button
                type="button"
                className="fav-chip"
                onClick={() => handleResolveJsDialog(false)}
              >
                CANCEL
              </button>
            )}
          </div>
        </div>
      )}

      {/* Event-Driven <input type="file"> Upload Intercept Bar (#330 — Zero Permanent Clutter) */}
      {pendingFileChooser && daemonRunning && (
        <div className="cp-fav-folder-tray" role="region" aria-label="Browser File Upload">
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px', flexWrap: 'wrap' }}>
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '6px', fontFamily: 'var(--font-mono)', fontSize: '10.5px', fontWeight: 700, color: 'var(--accent)' }}>
              <Icon name="upload" size={12} />
              <span>
                PAGE REQUESTED FILE UPLOAD ({pendingFileChooser.mode === 'selectMultiple' ? 'MULTIPLE' : 'SINGLE'})
              </span>
            </span>
            <div style={{ display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' }}>
              <label
                className="subbar-util-btn active"
                style={{ cursor: uploadingChooserFiles ? 'wait' : 'pointer', display: 'inline-flex', alignItems: 'center', gap: '5px' }}
              >
                <Icon name="upload" size={12} />
                <span>{uploadingChooserFiles ? 'UPLOADING...' : 'CHOOSE FROM DEVICE'}</span>
                <input
                  type="file"
                  multiple={pendingFileChooser.mode === 'selectMultiple'}
                  disabled={uploadingChooserFiles}
                  onChange={handleDeviceFilesChosen}
                  style={{ display: 'none' }}
                />
              </label>
              <button
                type="button"
                className="fav-chip"
                onClick={() => setPendingFileChooser(null)}
              >
                CANCEL
              </button>
            </div>
          </div>
          {downloads.filter((d) => d.status === 'done').length > 0 && (
            <div style={{ display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' }}>
              <span style={{ fontFamily: 'var(--font-mono)', fontSize: '10px', color: 'var(--text-muted)' }}>
                Or attach recent server download:
              </span>
              {downloads
                .filter((d) => d.status === 'done')
                .slice(0, 5)
                .map((d) => (
                  <button
                    key={d.id}
                    type="button"
                    className="fav-chip"
                    onClick={() => handleChooseExistingDownloadForUpload(d.path)}
                    title={`Attach ${d.name} (${d.size})`}
                  >
                    {d.name}
                  </button>
                ))}
            </div>
          )}
        </div>
      )}

      {/* Direct Text / 2FA Injection Bar */}
      {showTextBar && daemonRunning && (
        <form
          onSubmit={handleSendQuickText}
          style={{
            display: 'flex',
            gap: '6px',
            padding: '6px 12px',
            borderBottom: '1px solid var(--border-hairline)',
            background: 'var(--bg-subtle)',
          }}
        >
          <input
            type="text"
            className="cp-url-input"
            placeholder="Type or paste 2FA code / password into focused browser input..."
            value={quickText}
            onChange={(e) => setQuickText(e.target.value)}
          />
          <button type="submit" className="subbar-util-btn active">
            SEND TEXT
          </button>
          <button
            type="button"
            className="fav-chip"
            onClick={() => {
              sendWs({
                type: 'key',
                eventType: 'keyDown',
                key: 'Enter',
                code: 'Enter',
                text: '\r',
                windowsVirtualKeyCode: 13,
              });
              sendWs({
                type: 'key',
                eventType: 'keyUp',
                key: 'Enter',
                code: 'Enter',
                windowsVirtualKeyCode: 13,
              });
            }}
          >
            ENTER ⏎
          </button>
        </form>
      )}

      {/* Live CDP Screencast Viewport + Agent Lease Strip & Cursor HUD */}
      <div
        className={`cp-viewport-frame ${
          activeAgentInfo ? `has-agent ${activeAgentInfo.isWorking ? 'is-working' : ''}` : ''
        }`}
        style={
          activeAgentInfo
            ? {
                '--agent-color': activeAgentInfo.color.hex,
                '--agent-rgb': activeAgentInfo.color.rgb,
              }
            : undefined
        }
        ref={stageRef}
      >
        {activeAgentInfo && (
          <div className="agent-hud-corner">
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
              <span className="project-pill-dot" style={{ background: activeAgentInfo.color.hex }} />
              <span>LEASED TAB // {activeAgentInfo.agentKey.toUpperCase()}</span>
            </span>
            <span style={{ color: activeAgentInfo.color.hex }}>
              {activeAgentInfo.hudAction
                ? activeAgentInfo.hudAction.toUpperCase()
                : activeAgentInfo.isWorking
                  ? 'WORKING'
                  : 'IDLE · LEASE HELD'}
            </span>
          </div>
        )}

        {!daemonRunning ? (
          <div className="browser-offline-placeholder" style={{ margin: 'auto', textAlign: 'center', padding: '24px', maxWidth: '520px' }}>
            {cleanSignIn?.active ? (
              <>
                <p style={{ margin: '0 0 8px 0', color: 'var(--accent)', fontSize: '12px', fontWeight: 700, fontFamily: 'var(--font-mono)' }}>
                  CLEAN HOST SIGN-IN WINDOW OPEN (PID {cleanSignIn.pid})
                </p>
                <p style={{ margin: '0 0 14px 0', color: 'var(--text-secondary)', fontSize: '11.5px', fontFamily: 'var(--font-mono)', lineHeight: 1.5 }}>
                  Stock Chrome is open on your host desktop without CDP flags ({cleanSignIn.url || 'accounts.google.com'}). Complete Passkey, Google / SSO login, or 2FA there, then click Save Cookies &amp; Resume Co-Pilot (or simply close that Chrome window).
                </p>
                <div style={{ display: 'flex', gap: '8px', justifyContent: 'center', flexWrap: 'wrap' }}>
                  <button
                    type="button"
                    className="neon-cta-btn"
                    disabled={switchingWindowMode}
                    onClick={() => handleResumeCleanSignIn('headless')}
                  >
                    <Icon name="check" size={14} />
                    <span>{switchingWindowMode ? 'RESUMING...' : 'SAVE COOKIES & RESUME CO-PILOT'}</span>
                  </button>
                  <button
                    type="button"
                    className="subbar-util-btn"
                    disabled={switchingWindowMode}
                    onClick={() => handleResumeCleanSignIn('headed')}
                  >
                    <Icon name="monitor" size={13} />
                    <span>RESUME WITH HOST POPOUT</span>
                  </button>
                </div>
              </>
            ) : (
              <>
                <p style={{ margin: '0 0 12px 0', color: 'var(--text-secondary)', fontSize: '12.5px', fontFamily: 'var(--font-mono)' }}>
                  {statusMsg || 'Headless CDP browser daemon is idle on :9222 (0% RAM/CPU).'}
                </p>
                <div style={{ display: 'flex', gap: '8px', justifyContent: 'center', flexWrap: 'wrap' }}>
                  <button
                    type="button"
                    className="neon-cta-btn"
                    disabled={startingDaemon || switchingWindowMode}
                    onClick={handleStartBrowser}
                  >
                    <Icon name="globe" size={14} />
                    <span>{startingDaemon ? 'LAUNCHING CHROME...' : 'LAUNCH CO-PILOT BROWSER'}</span>
                  </button>
                  {hasDisplay && (
                    <button
                      type="button"
                      className="subbar-util-btn"
                      disabled={startingDaemon || switchingWindowMode}
                      onClick={() => handleStartCleanSignIn()}
                      title="Recommended for Passkeys, Google / SSO & 2FA: open stock desktop Chrome first, authenticate cleanly, then click Save Cookies & Resume Co-Pilot"
                    >
                      <Icon name="shield" size={13} />
                      <span>CLEAN DESKTOP LOGIN</span>
                    </button>
                  )}
                </div>
              </>
            )}
          </div>
        ) : tabs.length === 0 ? (
          <div className="browser-offline-placeholder" style={{ margin: 'auto', textAlign: 'center', padding: '24px' }}>
            <p style={{ margin: '0 0 12px 0', color: 'var(--text-secondary)', fontSize: '12.5px', fontFamily: 'var(--font-mono)' }}>
              No tabs open on :9222. Open a new tab, pick a favorite, or click QUIT to shut down Chrome completely.
            </p>
            <div style={{ display: 'flex', gap: '8px', justifyContent: 'center', flexWrap: 'wrap' }}>
              <button
                type="button"
                className="neon-cta-btn"
                onClick={() => handleNewTab('https://www.google.com')}
              >
                <Icon name="plus" size={14} />
                <span>NEW TAB</span>
              </button>
              <button
                type="button"
                className="subbar-util-btn"
                disabled={stoppingDaemon}
                onClick={handleStopBrowser}
              >
                <Icon name="power" size={13} />
                <span>QUIT BROWSER (:9222)</span>
              </button>
            </div>
          </div>
        ) : (
          <div ref={canvasStageWrapRef} className="browser-canvas-wrap" style={{ flex: 1, minHeight: 0, position: 'relative' }}>
            <canvas
              ref={canvasRef}
              tabIndex={0}
              className={`browser-screencast-canvas ${controlMode || pickElementMode ? 'interactive' : ''}`}
              onContextMenu={handleCanvasContextMenu}
              onMouseDown={(e) => handlePointerMouse('mousePressed', e)}
              onMouseUp={(e) => handlePointerMouse('mouseReleased', e)}
              onMouseMove={(e) => handlePointerMouse('mouseMoved', e)}
              onWheel={handleCanvasWheel}
              onTouchStart={(e) => {
                if (controlMode && e.touches?.length === 1) {
                  touchLastYRef.current = e.touches[0].clientY;
                }
              }}
              onTouchMove={(e) => {
                if (!controlMode || !daemonRunning || e.touches?.length !== 1 || touchLastYRef.current === null) return;
                const curY = e.touches[0].clientY;
                const dy = touchLastYRef.current - curY;
                if (Math.abs(dy) >= 6) {
                  touchLastYRef.current = curY;
                  const { x, y } = mapCanvasCoords(e.touches[0].clientX, curY);
                  sendWs({ type: 'wheel', x, y, deltaX: 0, deltaY: Math.round(dy * 1.4) });
                }
              }}
              onTouchEnd={() => {
                touchLastYRef.current = null;
              }}
              onKeyDown={handleCanvasKeyDown}
              onPaste={handleCanvasPaste}
            />

            {contextMenu && (() => {
              const fileContextPath = extractLocalPathFromBrowserUrl(
                contextMenu.linkHref || activeTabObj?.url || addressInput
              );
              return (
              <div
                role="menu"
                data-testid="browser-context-menu"
                onMouseDown={(e) => e.stopPropagation()}
                onContextMenu={(e) => e.preventDefault()}
                style={{
                  position: 'absolute',
                  left: `${contextMenu.left}px`,
                  top: `${contextMenu.top}px`,
                  zIndex: 60,
                  width: '220px',
                  padding: '5px',
                  borderRadius: '10px',
                  background: 'rgba(10, 15, 20, 0.96)',
                  border: '1px solid rgba(0, 255, 163, 0.3)',
                  boxShadow: '0 14px 32px rgba(0, 0, 0, 0.72)',
                  backdropFilter: 'blur(12px)',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '2px',
                  fontFamily: 'var(--font-mono)',
                  fontSize: '11.5px',
                }}
              >
                <button
                  type="button"
                  role="menuitem"
                  className="pop-item"
                  style={{ height: '30px', padding: '0 8px' }}
                  onClick={handleContextPasteAction}
                >
                  <span>Paste</span>
                  <span style={{ color: 'var(--text-muted)', fontSize: '10px' }}>Ctrl+V</span>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  className="pop-item"
                  style={{ height: '30px', padding: '0 8px' }}
                  onClick={() => {
                    setContextMenu(null);
                    sendWs({ type: 'copy_selection' });
                    canvasRef.current?.focus({ preventScroll: true });
                  }}
                >
                  <span>Copy Selection</span>
                  <span style={{ color: 'var(--text-muted)', fontSize: '10px' }}>Ctrl+C</span>
                </button>
                {contextMenu.linkHref && (
                  <>
                    <div style={{ height: '1px', background: 'var(--border-hairline)', margin: '2px 4px' }} />
                    <button
                      type="button"
                      role="menuitem"
                      className="pop-item"
                      style={{ height: '30px', padding: '0 8px' }}
                      onClick={() => {
                        const url = contextMenu.linkHref;
                        setContextMenu(null);
                        handleNewTab(url);
                      }}
                    >
                      <span>Open Link in New Tab</span>
                    </button>
                    <button
                      type="button"
                      role="menuitem"
                      className="pop-item"
                      style={{ height: '30px', padding: '0 8px' }}
                      onClick={() => {
                        const url = contextMenu.linkHref;
                        setContextMenu(null);
                        navigator.clipboard?.writeText?.(url).catch(() => {});
                        setStatusMsg('Copied link URL to clipboard.');
                        setTimeout(() => setStatusMsg(''), 1800);
                        canvasRef.current?.focus({ preventScroll: true });
                      }}
                    >
                      <span>Copy Link Address</span>
                    </button>
                  </>
                )}
                {contextMenu.imageSrc && (
                  <button
                    type="button"
                    role="menuitem"
                    className="pop-item"
                    style={{ height: '30px', padding: '0 8px' }}
                    onClick={() => {
                      const url = contextMenu.imageSrc;
                      setContextMenu(null);
                      handleNewTab(url);
                    }}
                  >
                    <span>Open Image in New Tab</span>
                  </button>
                )}
                {fileContextPath && (
                  <>
                    <div style={{ height: '1px', background: 'var(--border-hairline)', margin: '2px 4px' }} />
                    {onOpenFileInExplorer && (
                      <button
                        type="button"
                        role="menuitem"
                        className="pop-item"
                        style={{ height: '30px', padding: '0 8px' }}
                        onClick={() => {
                          setContextMenu(null);
                          onOpenFileInExplorer(fileContextPath);
                        }}
                      >
                        <span>Open in Files Editor</span>
                      </button>
                    )}
                    <button
                      type="button"
                      role="menuitem"
                      className="pop-item"
                      style={{ height: '30px', padding: '0 8px' }}
                      onClick={async () => {
                        setContextMenu(null);
                        try {
                          await mintAndOpenInLocalBrowser(fileContextPath);
                        } catch (err) {
                          setStatusMsg(err.message);
                        }
                      }}
                    >
                      <span>Open in Local PC Browser</span>
                    </button>
                    <button
                      type="button"
                      role="menuitem"
                      className="pop-item"
                      style={{ height: '30px', padding: '0 8px' }}
                      onClick={async () => {
                        setContextMenu(null);
                        try {
                          const info = await revealFileOnHostPc(fileContextPath);
                          const best = info.windows_path || info.linux_path || fileContextPath;
                          navigator.clipboard?.writeText?.(best).catch(() => {});
                          setStatusMsg(info.revealed ? `Revealed on PC & copied ${best}` : `Path: ${best}`);
                          setTimeout(() => setStatusMsg(''), 2400);
                        } catch (err) {
                          setStatusMsg(err.message);
                        }
                      }}
                    >
                      <span>Reveal in File Explorer (Reveal on PC)</span>
                    </button>
                    <button
                      type="button"
                      role="menuitem"
                      className="pop-item"
                      style={{ height: '30px', padding: '0 8px' }}
                      onClick={() => {
                        setContextMenu(null);
                        navigator.clipboard?.writeText?.(fileContextPath).catch(() => {});
                        setStatusMsg(`Copied path: ${fileContextPath}`);
                        setTimeout(() => setStatusMsg(''), 1800);
                      }}
                    >
                      <span>Copy File Path</span>
                    </button>
                    <button
                      type="button"
                      role="menuitem"
                      className="pop-item"
                      style={{ height: '30px', padding: '0 8px' }}
                      onClick={async () => {
                        setContextMenu(null);
                        try {
                          await downloadWorkspacePath(fileContextPath);
                        } catch (err) {
                          setStatusMsg(err.message);
                        }
                      }}
                    >
                      <span>Download File</span>
                    </button>
                  </>
                )}
                <div style={{ height: '1px', background: 'var(--border-hairline)', margin: '2px 4px' }} />
                <div style={{ display: 'flex', gap: '4px', padding: '1px 2px' }}>
                  <button
                    type="button"
                    role="menuitem"
                    className="pop-item"
                    style={{ flex: 1, height: '28px', justifyContent: 'center', padding: '0 4px' }}
                    onClick={() => {
                      setContextMenu(null);
                      sendWs({ type: 'back' });
                    }}
                  >
                    <span>Back</span>
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    className="pop-item"
                    style={{ flex: 1, height: '28px', justifyContent: 'center', padding: '0 4px' }}
                    onClick={() => {
                      setContextMenu(null);
                      sendWs({ type: 'forward' });
                    }}
                  >
                    <span>Fwd</span>
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    className="pop-item"
                    style={{ flex: 1, height: '28px', justifyContent: 'center', padding: '0 4px' }}
                    onClick={() => {
                      setContextMenu(null);
                      sendWs({ type: 'reload' });
                    }}
                  >
                    <span>Reload</span>
                  </button>
                </div>
                <button
                  type="button"
                  role="menuitem"
                  className="pop-item"
                  style={{ height: '28px', padding: '0 8px', color: 'var(--text-muted)' }}
                  onClick={handleContextPassRightClick}
                  title="Send raw right-click to the page (or hold Shift+Right-Click)"
                >
                  <span>Pass Right-Click to Page</span>
                  <span style={{ fontSize: '9.5px' }}>Shift+R</span>
                </button>
              </div>
              );
            })()}

            {blankTabState && activeTabObj && (
              <div
                className="browser-blank-tab-overlay"
                style={{
                  position: 'absolute',
                  inset: 0,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  padding: '20px',
                  pointerEvents: 'none',
                  background: 'rgba(5, 5, 5, 0.72)',
                }}
              >
                <div
                  style={{
                    pointerEvents: 'auto',
                    maxWidth: '460px',
                    padding: '16px 18px',
                    borderRadius: '10px',
                    border: '1px solid var(--border-accent, rgba(0, 255, 163, 0.35))',
                    background: 'rgba(10, 14, 18, 0.94)',
                    boxShadow: '0 12px 32px rgba(0, 0, 0, 0.55)',
                    textAlign: 'center',
                    fontFamily: 'var(--font-mono)',
                  }}
                >
                  <div
                    style={{
                      fontSize: '11.5px',
                      fontWeight: 700,
                      letterSpacing: '0.08em',
                      color: blankTabState.isLeased ? '#fbbf24' : 'var(--accent)',
                      marginBottom: '6px',
                    }}
                  >
                    {blankTabState.title}
                  </div>
                  <div
                    style={{
                      fontSize: '11px',
                      lineHeight: 1.5,
                      color: 'var(--text-secondary)',
                      marginBottom: '12px',
                    }}
                  >
                    {blankTabState.detail}
                  </div>
                  <div style={{ display: 'flex', gap: '8px', justifyContent: 'center', flexWrap: 'wrap' }}>
                    {blankTabState.isLeased ? (
                      <button
                        type="button"
                        className="neon-cta-btn"
                        onClick={(e) => handleCloseTab(e, activeTabObj.id)}
                      >
                        <Icon name="close" size={13} />
                        <span>RELEASE & CLOSE TAB</span>
                      </button>
                    ) : (
                      <button
                        type="button"
                        className="subbar-util-btn active"
                        onClick={() => urlInputRef.current?.focus()}
                      >
                        <Icon name="globe" size={13} />
                        <span>FOCUS ADDRESS BAR</span>
                      </button>
                    )}
                    {allTabsBlank && (
                      <button
                        type="button"
                        className="subbar-util-btn"
                        disabled={stoppingDaemon}
                        onClick={handleStopBrowser}
                      >
                        <Icon name="power" size={13} />
                        <span>QUIT BROWSER (:9222)</span>
                      </button>
                    )}
                  </div>
                </div>
              </div>
            )}

            {hudLeftPct !== null && hudTopPct !== null && (
              <div
                className="browser-agent-hud-cursor"
                style={{
                  left: `${hudLeftPct}%`,
                  top: `${hudTopPct}%`,
                  '--agent-color': hudColor?.hex || '#38bdf8',
                  '--agent-rgb': hudColor?.rgb || '56, 189, 248',
                }}
              >
                <span className="browser-agent-hud-dot" />
                <span className="browser-agent-hud-pill">
                  {(hudOverlay.session || hudOverlay.actor || 'agent').toUpperCase()} // {hudOverlay.action}
                  {hudOverlay.label ? ` "${hudOverlay.label}"` : ''}
                </span>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
