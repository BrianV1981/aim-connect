import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Terminal } from '@xterm/xterm';
import { AnsiUp } from 'ansi_up';
import { FitAddon } from '@xterm/addon-fit';
import { SearchAddon } from '@xterm/addon-search';
import '@xterm/xterm/css/xterm.css';
import './App.css';
import Keyboard from './Keyboard';
import Icon from './components/Icons';
import SettingsModal from './components/SettingsModal';
import MacroLibraryModal from './components/MacroLibraryModal';
import AuthScreen from './components/AuthScreen';
import DeleteSessionModal from './components/DeleteSessionModal';
import FleetSidebar from './components/FleetSidebar';
import { formatUnreadDocumentTitle, reconcileUnreadSessions } from './fleetFilterUtils';
import { isJoshuaVesselItem } from './vesselModeUtils';
import {
  applyMacroImport,
  createApiFetchInterceptor,
  createWsConnectionCoordinator,
  loadMacroLibraryFromStorage,
  safeJsonParse,
  shouldRouteVirtualKeyToEditor,
} from './clientSecurityUtils';
import {
  AUTOSCROLL_STORAGE_KEY,
  RAW_TERM_EXIT_SUPPRESS_MS,
  loadAgentStageMode,
  loadSessionAutoScroll,
  saveAgentStageMode,
  saveSessionAutoScroll,
  shouldShowRawTermHopBottom,
} from './sessionScrollUtils';
import CommandPalette from './components/CommandPalette';
import TokenGrabberModal from './components/TokenGrabberModal';
import FileExplorer from './components/FileExplorer';
import BrowserPane from './components/BrowserPane';
import ForensicsModal from './components/ForensicsModal';
import HistoryVault from './components/HistoryVault';
import SpawnSessionModal from './components/SpawnSessionModal';
import ResurrectSaveModal from './components/ResurrectSaveModal';
import SelectiveRestoreModal from './components/SelectiveRestoreModal';
import {
  buildSpawnSessionPayload,
  describeResurrectRestoreResult,
  describeResurrectSaveResult,
  resurrectGate,
  shouldShowSafeBootRecoveryCard,
} from './tmuxWorkspaceUtils';
import {
  AUTO_RELOAD_BUILD_STORAGE_KEY,
  evaluateBuildFreshness,
  extractDomBuildId,
  normalizeBuildId,
  performHardAppRefresh,
} from './appRefreshUtils';
import {
  loadLocalServers,
  mergeServerDirectory,
  removeLocalServer,
  sanitizeClientServerUrl,
  upsertLocalServer,
} from './serverSwitcherUtils';
import ScrollbackOverlay from './components/ScrollbackOverlay';
import LiveTranscriptStage from './components/LiveTranscriptStage';
import TmuxServerStage from './components/TmuxServerStage';
import ShotMarkupModal from './components/ShotMarkupModal';
import { sanitizeAnsiScrollback, stripAnsiAndTrimLines } from './scrollbackSelection';
import { normalizeWindowsPathsInText } from './shotMarkupUtils';
import {
  dedupeStagedAttachment,
  parseDraggedAimFile,
} from './fileContextUtils';
import { E2EESocketWrapper } from './e2ee';
import { getAgentColor } from './agentColors';
import { useMatrixScramble, useStandaloneButtonScrambles } from './scramble';
import {
  SESSION_LAYOUT_MODE_KEY,
  loadSessionLayoutMap,
  normalizeLayoutMode,
  renameSessionLayout,
  resolveSessionLayoutOnSwitch,
  saveSessionLayoutMap,
  upsertSessionLayout,
} from './sessionLayoutUtils';
import {
  appendDictatedTextToComposer,
  buildComposerDisplayValue,
  classifyVoiceCommand,
  formatDictationTranscript,
} from './voiceDictationUtils';
import {
  completeSlashCommand,
  filterSlashCommands,
  isSessionResetSlashCommand,
} from './slashCommandUtils';
import {
  classifyComposerKeyAction,
  computeResizedComposerHeight,
  isSessionInterruptible,
  loadComposerCustomHeight,
  resolveComposerActionsLayout,
  resolveComposerTextareaLayout,
  resolveSessionInterruptSequence,
  saveComposerCustomHeight,
  shouldHandleChatViewEscape,
} from './composerUtils';
import { computeMobileViewportState, isTextInputElement } from './mobileViewportUtils';
import {
  applyVirtualKeyToComposer,
  loadKeyboardAutoHide,
  shouldAutoHideKeyboardOnPointerDown,
} from './keyboardUtils';
import {
  THEME_META_COLORS,
  normalizeUiTheme,
  resolveXtermPalette,
} from './themeCatalog';
import { createFleetRefreshController } from './fleetRefreshUtils';

function App() {
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [pin, setPin] = useState('');
  const [password, setPassword] = useState('');
  const [passphrase, setPassphrase] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [authError, setAuthError] = useState('');
  const [e2eeSecret, setE2eeSecretState] = useState(() => localStorage.getItem('aim-e2ee-secret') || '');
  const e2eeSecretRef = useRef(e2eeSecret);
  e2eeSecretRef.current = e2eeSecret;

  const setE2eeSecret = (val) => {
    const nextVal = val || '';
    e2eeSecretRef.current = nextVal;
    setE2eeSecretState(nextVal);
    localStorage.setItem('aim-e2ee-secret', nextVal);
  };

  // Emerald Matrix V4 Theme & Operator Reply Preferences (#256, #426)
  const [theme, setThemeState] = useState(() =>
    normalizeUiTheme(localStorage.getItem('aim-ui-theme'))
  );
  const setTheme = useCallback((nextTheme) => {
    const valid = normalizeUiTheme(nextTheme);
    setThemeState(valid);
    localStorage.setItem('aim-ui-theme', valid);
  }, []);

  const [operatorStyle, setOperatorStyleState] = useState(
    () => localStorage.getItem('aim-operator-style') || 'cyan'
  );
  const setOperatorStyle = useCallback((val) => {
    setOperatorStyleState(val);
    localStorage.setItem('aim-operator-style', val);
  }, []);

  const [operatorSide, setOperatorSideState] = useState(
    () => localStorage.getItem('aim-operator-side') || 'right'
  );
  const setOperatorSide = useCallback((val) => {
    setOperatorSideState(val);
    localStorage.setItem('aim-operator-side', val);
  }, []);

  const [deferredInstallPrompt, setDeferredInstallPrompt] = useState(null);

  useEffect(() => {
    if (typeof navigator !== 'undefined' && 'serviceWorker' in navigator) {
      navigator.serviceWorker.register('/sw.js').catch(() => {});
    }
    const handleBeforeInstall = (e) => {
      e.preventDefault();
      setDeferredInstallPrompt(e);
    };
    window.addEventListener('beforeinstallprompt', handleBeforeInstall);
    return () => window.removeEventListener('beforeinstallprompt', handleBeforeInstall);
  }, []);

  const triggerInstallApp = useCallback(async () => {
    if (!deferredInstallPrompt) return false;
    try {
      deferredInstallPrompt.prompt();
      await deferredInstallPrompt.userChoice;
    } catch {}
    setDeferredInstallPrompt(null);
    return true;
  }, [deferredInstallPrompt]);

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
    const meta = document.getElementById('meta-theme-color');
    if (meta) {
      meta.setAttribute('content', THEME_META_COLORS[theme] || '#050505');
    }
  }, [theme]);

  const brandAimScramble = useMatrixScramble('AIM');
  const brandConnScramble = useMatrixScramble('CONNECT');
  const termTabScramble = useMatrixScramble('TERMINAL');
  const browserTabScramble = useMatrixScramble('BROWSER');
  const filesTabScramble = useMatrixScramble('FILES');
  const historyTabScramble = useMatrixScramble('HISTORY');
  const homeSloganScramble = useMatrixScramble("Don't rent a seat.");
  useStandaloneButtonScrambles(true);

  const [sessions, setSessions] = useState([]);
  const [fleet, setFleet] = useState([]);
  const [unreadSessions, setUnreadSessions] = useState([]);
  // #320: RECENT fleet filter — sessions the Operator opened, shared across devices via the server.
  const [recentSessions, setRecentSessions] = useState([]);
  const [recentSessionsLimit, setRecentSessionsLimit] = useState(8);
  const [waitingSessions, setWaitingSessions] = useState([]);
  const [alertChime, setAlertChime] = useState(() => {
    const val = localStorage.getItem('aim-alert-chime');
    return val !== null ? Boolean(safeJsonParse(val, true)) : true;
  });
  const alertChimeRef = useRef(alertChime);
  useEffect(() => {
    alertChimeRef.current = alertChime;
  }, [alertChime]);

  const playAlertChime = (kind = 'waiting') => {
    if (!alertChimeRef.current) return;
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return;
      const ctx = new AudioCtx();
      const now = ctx.currentTime;
      const notes = kind === 'waiting' ? [587.33, 880.0] : [523.25, 659.25];
      notes.forEach((freq, idx) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = 'sine';
        osc.frequency.setValueAtTime(freq, now + idx * 0.12);
        gain.gain.setValueAtTime(0.0001, now + idx * 0.12);
        gain.gain.exponentialRampToValueAtTime(0.14, now + idx * 0.12 + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.0001, now + idx * 0.12 + 0.22);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(now + idx * 0.12);
        osc.stop(now + idx * 0.12 + 0.24);
      });
      setTimeout(() => {
        try {
          ctx.close();
        } catch {}
      }, 650);
    } catch {
      // Ignore audio context autoplay restrictions
    }
  };

  const [showFleetSidebar, setShowFleetSidebar] = useState(() => {
    const saved = localStorage.getItem('aim-show-fleet');
    if (saved !== null) {
      const fallback = typeof window !== 'undefined' ? window.innerWidth >= 900 : true;
      return Boolean(safeJsonParse(saved, fallback));
    }
    return typeof window !== 'undefined' ? window.innerWidth >= 900 : true;
  });
  const prevStatusRef = useRef({});
  const lastChimedDigestRef = useRef({});
  const [activeSession, setActiveSession] = useState('');
  const activeSessionRef = useRef('');
  useEffect(() => {
    activeSessionRef.current = activeSession;
  }, [activeSession]);
  const [sessionToDelete, setSessionToDelete] = useState('');
  const [isDeleteSessionModalOpen, setIsDeleteSessionModalOpen] = useState(false);
  const [showCommandPalette, setShowCommandPalette] = useState(false);
  const [showTokenGrabber, setShowTokenGrabber] = useState(false);
  const [showForensics, setShowForensics] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [historyCounts, setHistoryCounts] = useState({});
  const [isSpawnModalOpen, setIsSpawnModalOpen] = useState(false);
  const [spawnModalTab, setSpawnModalTab] = useState('custom');
  const [tmuxBootSettings, setTmuxBootSettings] = useState({
    default_agent: 'agy',
    auto_resume_c: true,
    skip_permissions: false,
    auto_restore_on_boot: false,
    empty_save_guardrail: true,
    show_sidebar_resurrect_bar: true,
    search_paths: [],
  });
  const [resurrectConfirmState, setResurrectConfirmState] = useState(null);
  const [resurrectBusy, setResurrectBusy] = useState(false);
  const [resurrectStatus, setResurrectStatus] = useState(null);
  const [isSelectiveRestoreOpen, setIsSelectiveRestoreOpen] = useState(false);
  const bootBuildIdRef = useRef(
    extractDomBuildId(typeof document !== 'undefined' ? document : null)
  );
  const [currentBuildId, setCurrentBuildId] = useState(() => bootBuildIdRef.current);
  const [latestBuildId, setLatestBuildId] = useState(() => bootBuildIdRef.current);
  const [appUpdateAvailable, setAppUpdateAvailable] = useState(false);
  const [nodeInfo, setNodeInfo] = useState(null);
  // #411/#412: Reflect unread session count in browser tab title (declared after nodeInfo to avoid TDZ crash).
  useEffect(() => {
    if (typeof document === 'undefined') return;
    const base = (nodeInfo?.app_name || '').trim() || 'AIM-CONNECT';
    document.title = formatUnreadDocumentTitle(base, unreadSessions.length);
  }, [unreadSessions.length, nodeInfo]);
  const [localServers, setLocalServers] = useState(() =>
    loadLocalServers(typeof window !== 'undefined' ? window.localStorage : null)
  );

  const serverDirectory = useMemo(
    () =>
      mergeServerDirectory({
        currentOrigin: typeof window !== 'undefined' ? window.location.origin : '',
        nodeInfo,
        localServers,
      }),
    [nodeInfo, localServers]
  );

  const handleAddLocalServer = useCallback((entry) => {
    const res = upsertLocalServer(
      typeof window !== 'undefined' ? window.localStorage : null,
      entry
    );
    if (res.ok) {
      setLocalServers(res.servers);
    }
    return res;
  }, []);

  const handleRemoveLocalServer = useCallback((targetUrl) => {
    const next = removeLocalServer(
      typeof window !== 'undefined' ? window.localStorage : null,
      targetUrl
    );
    setLocalServers(next);
  }, []);

  const handleSwitchServer = useCallback(async (targetUrl, opts = {}) => {
    const cleanUrl = sanitizeClientServerUrl(targetUrl);
    if (!cleanUrl) return;
    if (opts.logoutFirst && apiTokenRef.current) {
      const tokenToRevoke = apiTokenRef.current;
      apiTokenRef.current = null;
      localStorage.removeItem('aim-token');
      try {
        await window.fetch('/api/logout', {
          method: 'POST',
          keepalive: true,
          headers: {
            'Content-Type': 'application/json',
            'x-api-token': tokenToRevoke,
          },
        });
      } catch {}
    }
    window.location.assign(cleanUrl);
  }, []);

  const reconcileServerBuildId = useCallback((rawServerBuildId, context = 'poll') => {
    const srv = normalizeBuildId(rawServerBuildId);
    if (!srv) return false;
    if (!bootBuildIdRef.current) {
      bootBuildIdRef.current = srv;
      setCurrentBuildId(srv);
      setLatestBuildId(srv);
      return false;
    }
    let lastReloaded = '';
    try {
      lastReloaded = sessionStorage.getItem(AUTO_RELOAD_BUILD_STORAGE_KEY) || '';
    } catch {}
    const verdict = evaluateBuildFreshness({
      bootBuildId: bootBuildIdRef.current,
      serverBuildId: srv,
      context,
      lastAutoReloadBuildId: lastReloaded,
    });
    setLatestBuildId(srv);
    setAppUpdateAvailable(verdict.updateAvailable);
    if (verdict.shouldAutoReload) {
      performHardAppRefresh({ targetBuildId: srv });
      return true;
    }
    return false;
  }, []);

  const handleHardRefreshApp = useCallback(() => {
    performHardAppRefresh({ targetBuildId: latestBuildId || currentBuildId || '' });
  }, [latestBuildId, currentBuildId]);
  const [workspaceToast, setWorkspaceToast] = useState('');
  const workspaceToastTimerRef = useRef(null);
  const showWorkspaceToast = useCallback((msg) => {
    setWorkspaceToast(msg || '');
    if (workspaceToastTimerRef.current) {
      clearTimeout(workspaceToastTimerRef.current);
    }
    if (msg) {
      workspaceToastTimerRef.current = setTimeout(() => {
        setWorkspaceToast('');
      }, 3600);
    }
  }, []);
  const [scrollFocusSearch, setScrollFocusSearch] = useState(false);
  const [showFiles, setShowFiles] = useState(false);
  const [requestedExplorerFile, setRequestedExplorerFile] = useState(null);
  const [requestedBrowserTarget, setRequestedBrowserTarget] = useState(null);
  const [chatDragOver, setChatDragOver] = useState(false);
  const [showBrowser, setShowBrowser] = useState(false);
  const [preferredBrowserTargetId, setPreferredBrowserTargetId] = useState('');
  const [sessionLayoutMode, setSessionLayoutMode] = useState(() =>
    normalizeLayoutMode(
      typeof localStorage !== 'undefined' ? localStorage.getItem(SESSION_LAYOUT_MODE_KEY) : 'per-session'
    )
  );
  const sessionLayoutModeRef = useRef(sessionLayoutMode);
  sessionLayoutModeRef.current = sessionLayoutMode;
  const sessionLayoutMapRef = useRef(loadSessionLayoutMap());
  const persistSessionLayout = useCallback((sessionName, patch) => {
    const key = typeof sessionName === 'string' ? sessionName.trim() : '';
    if (!key) return;
    const nextMap = upsertSessionLayout(sessionLayoutMapRef.current, key, patch);
    sessionLayoutMapRef.current = saveSessionLayoutMap(nextMap);
  }, []);
  const handleFilesStateChange = useCallback(
    (sessionName, snapshot) => {
      persistSessionLayout(sessionName, { files: snapshot });
    },
    [persistSessionLayout]
  );
  const handleBrowserTargetChange = useCallback(
    (targetId, sessionName) => {
      const nextTargetId = targetId || '';
      setPreferredBrowserTargetId(nextTargetId);
      persistSessionLayout(sessionName || activeSessionRef.current, {
        browserTargetId: nextTargetId,
      });
    },
    [persistSessionLayout]
  );
  const [agentStageMode, setAgentStageModeState] = useState(() =>
    loadAgentStageMode(typeof window !== 'undefined' ? window.localStorage : null)
  );
  const agentStageModeRef = useRef(agentStageMode);
  agentStageModeRef.current = agentStageMode;
  const setAgentStageMode = useCallback(
    (mode, opts = {}) => {
      const next = mode === 'pty' ? 'pty' : 'chat';
      const shouldPersistGlobal =
        Boolean(opts?.persistGlobal) ||
        sessionLayoutModeRef.current === 'global' ||
        !activeSessionRef.current;
      if (shouldPersistGlobal) {
        saveAgentStageMode(
          typeof window !== 'undefined' ? window.localStorage : null,
          next
        );
      }
      if (sessionLayoutModeRef.current === 'per-session' && activeSessionRef.current) {
        persistSessionLayout(activeSessionRef.current, { stageMode: next });
      }
      agentStageModeRef.current = next;
      setAgentStageModeState(next);
    },
    [persistSessionLayout]
  );
  const [tmuxStageMode, setTmuxStageMode] = useState('grid'); // grid | pty
  const [optimisticChatBySession, setOptimisticChatBySession] = useState({});
  const pendingSessionBottomScrollRef = useRef(false);

  const reconcileOptimisticChat = useCallback((sessionKey, serverTurns = [], opts = {}) => {
    if (!sessionKey) return;
    setOptimisticChatBySession((prev) => {
      const list = prev[sessionKey];
      if (!Array.isArray(list) || list.length === 0) return prev;
      if (opts?.rewound) {
        const next = { ...prev };
        delete next[sessionKey];
        return next;
      }
      const serverPrompts = new Set(
        (Array.isArray(serverTurns) ? serverTurns : [])
          .map((t) => (t?.user || '').trim())
          .filter(Boolean)
      );
      const now = Date.now();
      const filtered = list.filter((m) => {
        const txt = (m?.text || '').trim();
        if (txt && serverPrompts.has(txt)) return false;
        if (m?.createdAt && now - m.createdAt > 15000) return false;
        return true;
      });
      if (filtered.length === list.length) return prev;
      return { ...prev, [sessionKey]: filtered };
    });
  }, []);
  const [pasteFlash, setPasteFlash] = useState(false);
  const [fileSelectMode, setFileSelectMode] = useState(false);
  const [isWidescreen, setIsWidescreen] = useState(() =>
    typeof window !== 'undefined' ? window.innerWidth > 900 : true
  );
  const [splitMode, setSplitMode] = useState(() =>
    typeof window !== 'undefined' ? window.innerWidth > 900 : true
  );
  useEffect(() => {
    if (typeof window === 'undefined') return undefined;
    const onViewportResize = () => setIsWidescreen(window.innerWidth > 900);
    window.addEventListener('resize', onViewportResize);
    return () => window.removeEventListener('resize', onViewportResize);
  }, []);
  const effectiveSplitMode = splitMode && isWidescreen;
  const [splitWidthPct, setSplitWidthPct] = useState(() => {
    if (typeof window === 'undefined') return 48;
    const saved = Number(localStorage.getItem('aim-split-pane-pct'));
    return Number.isFinite(saved) && saved >= 20 && saved <= 80 ? saved : 48;
  });
  const [isDraggingSplit, setIsDraggingSplit] = useState(false);
  const cockpitBodyRef = useRef(null);
  const terminalColumnRef = useRef(null);
  const splitFitRafRef = useRef(null);
  const [showKeyboard, setShowKeyboard] = useState(false);
  const kbTabScramble = useMatrixScramble(showKeyboard ? 'KB ON' : 'KB OFF');
  const [isNativeScrollMode, setIsNativeScrollMode] = useState(false);
  const [isSelectMode, setIsSelectMode] = useState(false);
  const [isListening, setIsListening] = useState(false);
  const [voiceInterimText, setVoiceInterimText] = useState('');
  const recognitionRef = useRef(null);
  const [voiceAutoRead, setVoiceAutoRead] = useState(() =>
    Boolean(safeJsonParse(localStorage.getItem('aim-voice-autoread'), false))
  );
  const voiceAutoReadRef = useRef(voiceAutoRead);
  useEffect(() => {
    voiceAutoReadRef.current = voiceAutoRead;
  }, [voiceAutoRead]);
  const [ttsVoice, setTtsVoice] = useState(
    () => localStorage.getItem('aim-voice-tts-voice') || 'piper:en_GB-alan-medium'
  );
  const ttsVoiceRef = useRef(ttsVoice);
  useEffect(() => {
    ttsVoiceRef.current = ttsVoice;
  }, [ttsVoice]);
  const [isSpeaking, setIsSpeaking] = useState(false);
  const ttsAudioRef = useRef(null);
  const ttsAudioCtxRef = useRef(null);
  const ttsBufferSourceRef = useRef(null);
  const ttsAbortRef = useRef(null);
  const lastSpokenSummaryRef = useRef({});
  const [voiceContinuous, setVoiceContinuous] = useState(() =>
    Boolean(safeJsonParse(localStorage.getItem('aim-voice-continuous'), true))
  );
  const [voiceAutoEnter, setVoiceAutoEnter] = useState(() =>
    Boolean(safeJsonParse(localStorage.getItem('aim-voice-enter'), true))
  );
  const [voiceAutoExecute, setVoiceAutoExecute] = useState(() =>
    Boolean(safeJsonParse(localStorage.getItem('aim-voice-execute'), true))
  );
  const [voiceAutoCapitalize, setVoiceAutoCapitalize] = useState(() =>
    Boolean(safeJsonParse(localStorage.getItem('aim-voice-autocap'), true))
  );
  const [voiceSlashes, setVoiceSlashes] = useState(() =>
    Boolean(safeJsonParse(localStorage.getItem('aim-voice-slashes'), false))
  );
  const [voiceAutoSend, setVoiceAutoSend] = useState(() =>
    Boolean(safeJsonParse(localStorage.getItem('aim-voice-send'), true))
  );
  const voiceContinuousRef = useRef(voiceContinuous);
  const voiceAutoEnterRef = useRef(voiceAutoEnter);
  const voiceAutoExecuteRef = useRef(voiceAutoExecute);
  const voiceAutoCapitalizeRef = useRef(voiceAutoCapitalize);
  const voiceSlashesRef = useRef(voiceSlashes);
  const voiceAutoSendRef = useRef(voiceAutoSend);
  voiceContinuousRef.current = voiceContinuous;
  voiceAutoEnterRef.current = voiceAutoEnter;
  voiceAutoExecuteRef.current = voiceAutoExecute;
  voiceAutoCapitalizeRef.current = voiceAutoCapitalize;
  voiceSlashesRef.current = voiceSlashes;
  voiceAutoSendRef.current = voiceAutoSend;

  const stopSpeaking = () => {
    if (ttsAbortRef.current) {
      try {
        ttsAbortRef.current.abort();
      } catch {}
      ttsAbortRef.current = null;
    }
    if (ttsBufferSourceRef.current) {
      try {
        ttsBufferSourceRef.current.stop(0);
      } catch {}
      ttsBufferSourceRef.current = null;
    }
    if (ttsAudioRef.current) {
      try {
        ttsAudioRef.current.pause();
        if (ttsAudioRef.current.dataset?.blobUrl) {
          URL.revokeObjectURL(ttsAudioRef.current.dataset.blobUrl);
        }
      } catch {}
      ttsAudioRef.current = null;
    }
    if (typeof window !== 'undefined' && window.speechSynthesis) {
      try {
        window.speechSynthesis.cancel();
      } catch {}
    }
    setIsSpeaking(false);
  };

  const speakBrowserFallback = (cleaned) => {
    if (typeof window === 'undefined' || !window.speechSynthesis) {
      setIsSpeaking(false);
      return false;
    }
    try {
      window.speechSynthesis.cancel();
      const utterance = new window.SpeechSynthesisUtterance(cleaned);
      utterance.lang = 'en-US';
      utterance.rate = 1.04;
      const voices = window.speechSynthesis.getVoices?.() || [];
      const preferred = voices.find(
        (v) => /natural|google us english|siri|samantha/i.test(v.name) && /^en/i.test(v.lang)
      );
      if (preferred) utterance.voice = preferred;
      utterance.onstart = () => setIsSpeaking(true);
      utterance.onend = () => setIsSpeaking(false);
      utterance.onerror = () => setIsSpeaking(false);
      setIsSpeaking(true);
      window.speechSynthesis.speak(utterance);
      return true;
    } catch {
      setIsSpeaking(false);
      return false;
    }
  };

  const speakSummaryText = async (text, overrideVoice = '') => {
    const cleaned = (text || '').trim();
    if (!cleaned || typeof window === 'undefined') {
      return false;
    }
    stopSpeaking();
    const chosenVoice = overrideVoice || ttsVoiceRef.current || 'piper:en_GB-alan-medium';
    if (chosenVoice.startsWith('browser:')) {
      return speakBrowserFallback(cleaned);
    }

    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (AudioCtx) {
      if (!ttsAudioCtxRef.current || ttsAudioCtxRef.current.state === 'closed') {
        ttsAudioCtxRef.current = new AudioCtx();
      }
      if (ttsAudioCtxRef.current.state === 'suspended') {
        try {
          ttsAudioCtxRef.current.resume();
        } catch {}
      }
    }

    const controller = new AbortController();
    ttsAbortRef.current = controller;
    setIsSpeaking(true);
    try {
      const res = await fetch('/api/tts', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: cleaned, voice: chosenVoice }),
        signal: controller.signal,
      });
      if (!res.ok) {
        throw new Error(`TTS HTTP ${res.status}`);
      }
      const arrayBuf = await res.arrayBuffer();
      if (controller.signal.aborted) return false;

      if (ttsAudioCtxRef.current) {
        if (ttsAudioCtxRef.current.state === 'suspended') {
          await ttsAudioCtxRef.current.resume();
        }
        const decoded = await ttsAudioCtxRef.current.decodeAudioData(arrayBuf.slice(0));
        if (controller.signal.aborted) return false;
        const source = ttsAudioCtxRef.current.createBufferSource();
        source.buffer = decoded;
        source.connect(ttsAudioCtxRef.current.destination);
        ttsBufferSourceRef.current = source;
        source.onended = () => {
          if (ttsBufferSourceRef.current === source) {
            ttsBufferSourceRef.current = null;
            setIsSpeaking(false);
          }
        };
        source.start(0);
        return true;
      }

      const contentType = res.headers.get('content-type') || 'audio/wav';
      const blob = new Blob([arrayBuf], { type: contentType });
      const blobUrl = URL.createObjectURL(blob);
      const audio = new Audio(blobUrl);
      audio.dataset.blobUrl = blobUrl;
      ttsAudioRef.current = audio;
      const cleanup = () => {
        if (ttsAudioRef.current === audio) {
          ttsAudioRef.current = null;
          setIsSpeaking(false);
        }
        try {
          URL.revokeObjectURL(blobUrl);
        } catch {}
      };
      audio.onended = cleanup;
      audio.onerror = cleanup;
      await audio.play();
      return true;
    } catch (err) {
      if (err?.name === 'AbortError') {
        setIsSpeaking(false);
        return false;
      }
      console.error('Neural TTS playback error:', err);
      return speakBrowserFallback(cleaned);
    }
  };

  const handleSpeakSummary = async () => {
    if (
      isSpeaking ||
      ttsBufferSourceRef.current ||
      ttsAudioRef.current ||
      (typeof window !== 'undefined' && window.speechSynthesis?.speaking)
    ) {
      stopSpeaking();
      return;
    }
    const targetSession = activeSessionRef.current || activeSession;
    if (!targetSession) return;

    let summaryText = '';
    try {
      const res = await fetch(`/api/scrollback/${encodeURIComponent(targetSession)}?lines=200`);
      const data = await res.json();
      if (data && data.spoken_summary) {
        summaryText = data.spoken_summary;
      }
    } catch {
      // Fallback to cached fleet telemetry
    }
    if (!summaryText) {
      const fleetItem = fleet.find((f) => f.session_name === targetSession);
      summaryText = fleetItem?.spoken_summary || fleetItem?.preview || '';
    }
    if (summaryText) {
      lastSpokenSummaryRef.current[targetSession] = summaryText;
      await speakSummaryText(summaryText);
    }
  };

  const [scrollbackContent, setScrollbackContent] = useState('');
  const [rawScrollback, setRawScrollback] = useState('');
  const isNativeScrollModeRef = useRef(false);

  useEffect(() => {
    isNativeScrollModeRef.current = isNativeScrollMode;
  }, [isNativeScrollMode]);

  const closeNativeScrollMode = useCallback(() => {
    setIsNativeScrollMode(false);
    setScrollFocusSearch(false);
    setScrollbackContent('');
    setRawScrollback('');
  }, []);

  const toggleScrollbackSelectMode = useCallback(() => {
    setIsSelectMode((prev) => !prev);
  }, []);

  const enterNativeScrollMode = useCallback(async (opts = {}) => {
    const targetSession = activeSessionRef.current || activeSession;
    if (!targetSession) return;
    const wantSearch = Boolean(opts && opts.focusSearch);
    setScrollFocusSearch(wantSearch);
    setShowHistory(false);

    // Blur xterm and clear stale selection so hidden textarea never hijacks Ctrl+C or selection (#227)
    if (term.current) {
      try {
        term.current.clearSelection?.();
      } catch {}
      try {
        term.current.blur();
      } catch {}
      try {
        term.current.textarea?.blur();
      } catch {}
    }
    const hiddenTextarea = terminalRef.current?.querySelector('textarea');
    if (hiddenTextarea) {
      try {
        hiddenTextarea.blur();
      } catch {}
    }
    try {
      window.getSelection?.()?.removeAllRanges?.();
    } catch {}

    setIsNativeScrollMode(true);
    setScrollbackContent('Loading scrollback...');
    try {
      const res = await fetch(`/api/scrollback/${encodeURIComponent(targetSession)}`);
      const data = await res.json();
      if (data.scrollback !== undefined) {
        const cleanedAnsi = sanitizeAnsiScrollback(data.scrollback);
        const ansi_up = new AnsiUp();
        const html = ansi_up.ansi_to_html(cleanedAnsi);
        setScrollbackContent(html);
        setRawScrollback(stripAnsiAndTrimLines(data.scrollback));
      } else {
        setScrollbackContent('Error loading scrollback.');
        setRawScrollback('Error loading scrollback.');
      }
    } catch (err) {
      console.error('Scrollback fetch failed', err);
      setScrollbackContent('Error loading scrollback.');
      setRawScrollback('Error loading scrollback.');
    }
  }, [activeSession]);

  const defaultLibrary = [
    { id: 'pre-ctrlc', label: '^C', cmd: '\x03', isPinned: true },
    { id: 'pre-esc', label: 'Esc', cmd: '\x1b', isPinned: true },
    { id: 'pre-tab', label: 'Tab', cmd: '\x09', isPinned: true },
    { id: 'pre-bksp', label: 'Bksp', cmd: '\x7f', isPinned: true, voiceTrigger: 'backspace' },
    { id: 'pre-delword', label: 'Del Word', cmd: '\x17', isPinned: true, voiceTrigger: 'delete word' },
    { id: 'pre-pgup', label: 'PgUp', cmd: '\x1b[5~', isPinned: true },
    { id: 'pre-pgdn', label: 'PgDn', cmd: '\x1b[6~', isPinned: true },
    { id: 'pre-up', label: '↑', cmd: '\x1b[A', isPinned: true },
    { id: 'pre-down', label: '↓', cmd: '\x1b[B', isPinned: true },
    { id: 'pre-left', label: '←', cmd: '\x1b[D', isPinned: true },
    { id: 'pre-right', label: '→', cmd: '\x1b[C', isPinned: true },
    { id: 'pre-dropdown', label: 'Drop Down', cmd: '\\\r', isPinned: true, voiceTrigger: 'drop down' },
    { id: 'pre-submit', label: 'Submit', cmd: '\r', isPinned: true, voiceTrigger: 'submit' },
    { id: '1', label: 'Clear', cmd: '\x0c', isPinned: true },
    { id: '2', label: 'top', cmd: 'top\r', isPinned: true },
    { id: '3', label: 'ls', cmd: 'ls -la\r', isPinned: true },
    { id: '4', label: 'Mini Mode', cmd: 'opencode --mini\r', isPinned: false },
    { id: 'pre-mode', label: 'Copy Mode', cmd: '\x02[', isPinned: true },
  ];

  const [macroLibrary, setMacroLibrary] = useState(() =>
    loadMacroLibraryFromStorage(typeof window !== 'undefined' ? window.localStorage : null, defaultLibrary)
  );

  const macroLibraryRef = useRef(macroLibrary);
  useEffect(() => {
    macroLibraryRef.current = macroLibrary;
  }, [macroLibrary]);

  const [showMacroLibrary, setShowMacroLibrary] = useState(false);
  const [macroReturnToVoice, setMacroReturnToVoice] = useState(false);
  const [showBoltPopover, setShowBoltPopover] = useState(false);
  useEffect(() => {
    if (!showBoltPopover) return undefined;
    const handleOutsideOrEsc = (ev) => {
      if (ev.type === 'keydown' && ev.key === 'Escape') {
        setShowBoltPopover(false);
      } else if (ev.type === 'pointerdown') {
        if (
          !ev.target?.closest?.('.quick-actions-popover') &&
          !ev.target?.closest?.('.ld-bolt-btn')
        ) {
          setShowBoltPopover(false);
        }
      }
    };
    window.addEventListener('keydown', handleOutsideOrEsc);
    window.addEventListener('pointerdown', handleOutsideOrEsc);
    return () => {
      window.removeEventListener('keydown', handleOutsideOrEsc);
      window.removeEventListener('pointerdown', handleOutsideOrEsc);
    };
  }, [showBoltPopover]);
  const [showKeybar, setShowKeybar] = useState(
    () => localStorage.getItem('aim-show-keybar') === 'true'
  );
  const [composerText, setComposerText] = useState('');
  const composerTextRef = useRef(composerText);
  composerTextRef.current = composerText;
  const submitComposerPromptRef = useRef(null);
  const composerInputRef = useRef(null);
  const [composerCustomHeight, setComposerCustomHeight] = useState(() =>
    loadComposerCustomHeight(typeof window !== 'undefined' ? window.localStorage : null)
  );
  const [composerActionsLayout, setComposerActionsLayout] = useState(() =>
    resolveComposerActionsLayout(
      loadComposerCustomHeight(typeof window !== 'undefined' ? window.localStorage : null),
      'row'
    )
  );
  const [isResizingComposer, setIsResizingComposer] = useState(false);
  const composerDragCleanupRef = useRef(null);
  const [slashCommands, setSlashCommands] = useState([]);
  const slashCommandsCacheRef = useRef({});
  const [slashActiveIdx, setSlashActiveIdx] = useState(0);
  const [slashDismissed, setSlashDismissed] = useState(false);
  const [chatResetBySession, setChatResetBySession] = useState({});
  const liveTurnsMetaRef = useRef({});
  const [stagedAttachments, setStagedAttachments] = useState({});
  const stagedAttachmentsRef = useRef(stagedAttachments);
  stagedAttachmentsRef.current = stagedAttachments;
  const [editingShot, setEditingShot] = useState(null);
  const [showSettings, setShowSettings] = useState(false);
  const [settingsInitialTab, setSettingsInitialTab] = useState('appearance');

  const [keyboardMode, setKeyboardMode] = useState(() => localStorage.getItem('aim-kb-mode') || 'standard');
  const [autoCaps, setAutoCaps] = useState(() => {
    const val = localStorage.getItem('aim-kb-autocaps');
    return val !== null ? Boolean(safeJsonParse(val, true)) : true;
  });

  const [termFontSize, setTermFontSize] = useState(() =>
    parseInt(localStorage.getItem('aim-term-fontsize') || '14', 10)
  );
  const [termTheme, setTermTheme] = useState(() => localStorage.getItem('aim-term-theme') || 'match');
  const [filesTreeSide, setFilesTreeSide] = useState(() =>
    localStorage.getItem('aim-files-tree-side') === 'right' ? 'right' : 'left'
  );
  const [filesHideDotfiles, setFilesHideDotfiles] = useState(() =>
    Boolean(safeJsonParse(localStorage.getItem('aim-files-hide-dotfiles'), true))
  );
  const [docsSingleTabMode, setDocsSingleTabMode] = useState(
    () => localStorage.getItem('aim-docs-single-tab') === 'true'
  );
  // Gold-standard stick-to-bottom ON by default ('aim-session-autoscroll', #277 / #334)
  const [sessionAutoScroll, setSessionAutoScroll] = useState(() =>
    loadSessionAutoScroll(typeof window !== 'undefined' ? window.localStorage : null)
  );
  const [xtermScrolledUp, setXtermScrolledUp] = useState(false);
  const [rawTermCopyModeOptimistic, setRawTermCopyModeOptimistic] = useState(false);
  const rawTermWheelUpAtRef = useRef(0);
  const rawTermExitedAtRef = useRef(0);
  const [editorFontSize, setEditorFontSize] = useState(() =>
    parseInt(localStorage.getItem('aim-editor-fontsize') || '13', 10)
  );
  const [editorWordWrap, setEditorWordWrap] = useState(() =>
    Boolean(safeJsonParse(localStorage.getItem('aim-editor-wordwrap'), true))
  );
  const [keyboardFeedback, setKeyboardFeedback] = useState(
    () => localStorage.getItem('aim-kb-feedback') || 'audio'
  );
  const [keyboardAutoHide, setKeyboardAutoHide] = useState(() =>
    loadKeyboardAutoHide(typeof window !== 'undefined' ? window.localStorage : null)
  );
  const keyboardAutoHideRef = useRef(keyboardAutoHide);
  keyboardAutoHideRef.current = keyboardAutoHide;
  const terminalRef = useRef(null);
  const term = useRef(null);
  const ws = useRef(null);
  const fitIntervalRef = useRef(null);
  const wsCoordinatorRef = useRef(null);
  if (!wsCoordinatorRef.current) {
    wsCoordinatorRef.current = createWsConnectionCoordinator();
  }
  const fitAddon = useRef(null);
  const authRef = useRef(false);
  const pinRef = useRef('');
  const passwordRef = useRef('');
  const harnessRef = useRef('admin');
  const apiTokenRef = useRef(localStorage.getItem('aim-token') || null);
  const [apiToken, setApiToken] = useState(() => localStorage.getItem('aim-token') || '');
  const clientIdRef = useRef(
    (() => {
      try {
        let cid = sessionStorage.getItem('aim-tab-client-id');
        if (!cid) {
          cid =
            window.crypto && window.crypto.randomUUID
              ? window.crypto.randomUUID()
              : `tab-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
          sessionStorage.setItem('aim-tab-client-id', cid);
        }
        return cid;
      } catch {
        return `tab-${Date.now().toString(36)}`;
      }
    })()
  );
  const reconnectAttempts = useRef(0);
  const [connState, setConnState] = useState('disconnected');
  const editorRef = useRef(null);
  const searchAddon = useRef(null);
  const [showSearch, setShowSearch] = useState(false);
  const [searchTerm, setSearchTerm] = useState('');

  useEffect(() => {
    if (apiTokenRef.current && !isAuthenticated) {
      setIsAuthenticated(true);
      const urlParams = new URLSearchParams(window.location.search);
      const harnessFromUrl = urlParams.get('harness') || 'admin';
      authenticate(null, null, harnessFromUrl);
    }
  }, []);

  useEffect(() => {
    let fitTimeout;
    let focusSyncTimers = [];
    let lastWidth = window.innerWidth;
    let baselineHeight = window.visualViewport ? window.visualViewport.height : window.innerHeight;

    const clearFocusTimers = () => {
      focusSyncTimers.forEach((id) => clearTimeout(id));
      focusSyncTimers = [];
    };

    const syncViewport = () => {
      const activeIsInput = isTextInputElement(document.activeElement);
      const curW = window.innerWidth;
      const curVvH = window.visualViewport ? window.visualViewport.height : window.innerHeight;
      if (Math.abs(curW - lastWidth) > 20 || !activeIsInput) {
        baselineHeight = Math.max(curW !== lastWidth ? curVvH : baselineHeight, curVvH, window.innerHeight);
        lastWidth = curW;
      }

      const vpState = computeMobileViewportState({
        innerWidth: curW,
        innerHeight: window.innerHeight,
        baselineHeight,
        visualViewport: window.visualViewport,
        activeElementIsInput: activeIsInput,
      });

      const rootStyle = document.documentElement.style;
      rootStyle.setProperty('--vh', `${vpState.vhPx}px`);
      rootStyle.setProperty('--vv-height', `${vpState.vvHeight}px`);
      rootStyle.setProperty('--vv-top', `${vpState.vvTop}px`);
      rootStyle.setProperty('--vv-left', `${vpState.vvLeft}px`);
      document.documentElement.dataset.kbOpen = vpState.keyboardOpen ? 'true' : 'false';
      document.body.style.height = `${vpState.vvHeight}px`;

      if (window.scrollY !== 0 || window.scrollX !== 0) {
        window.scrollTo(0, 0);
      }

      clearTimeout(fitTimeout);
      fitTimeout = setTimeout(() => {
        if (fitAddon.current) {
          try {
            fitAddon.current.fit();
          } catch {}
        }
      }, 120);
    };

    const handleOrientation = () => {
      baselineHeight = window.visualViewport ? window.visualViewport.height : window.innerHeight;
      setTimeout(syncViewport, 120);
      setTimeout(syncViewport, 350);
    };

    const handleWindowScroll = () => {
      if (window.scrollY !== 0 || window.scrollX !== 0) {
        window.scrollTo(0, 0);
      }
      syncViewport();
    };

    const handleFocusShift = () => {
      clearFocusTimers();
      syncViewport();
      focusSyncTimers.push(setTimeout(syncViewport, 80));
      focusSyncTimers.push(setTimeout(syncViewport, 260));
    };

    syncViewport();
    window.addEventListener('resize', syncViewport);
    window.addEventListener('orientationchange', handleOrientation);
    window.addEventListener('scroll', handleWindowScroll);
    document.addEventListener('focusin', handleFocusShift);
    document.addEventListener('focusout', handleFocusShift);
    if (window.visualViewport) {
      window.visualViewport.addEventListener('resize', syncViewport);
      window.visualViewport.addEventListener('scroll', syncViewport);
    }
    return () => {
      clearTimeout(fitTimeout);
      clearFocusTimers();
      window.removeEventListener('resize', syncViewport);
      window.removeEventListener('orientationchange', handleOrientation);
      window.removeEventListener('scroll', handleWindowScroll);
      document.removeEventListener('focusin', handleFocusShift);
      document.removeEventListener('focusout', handleFocusShift);
      if (window.visualViewport) {
        window.visualViewport.removeEventListener('resize', syncViewport);
        window.visualViewport.removeEventListener('scroll', syncViewport);
      }
      document.body.style.height = '';
      delete document.documentElement.dataset.kbOpen;
    };
  }, []);

  const expireSession = useCallback((reason = 'Session expired — please sign in again') => {
    authRef.current = false;
    apiTokenRef.current = null;
    setApiToken('');
    e2eeSecretRef.current = '';
    localStorage.removeItem('aim-token');
    localStorage.removeItem('aim-e2ee-secret');
    sessionStorage.removeItem('aim-e2ee-secret');
    setE2eeSecretState('');
    if (fitIntervalRef.current) {
      clearInterval(fitIntervalRef.current);
      fitIntervalRef.current = null;
    }
    if (recognitionRef.current) {
      try {
        recognitionRef.current.onend = null;
        recognitionRef.current.stop();
      } catch {}
      recognitionRef.current = null;
    }
    setIsListening(false);
    setVoiceInterimText('');
    if (ttsAbortRef.current) {
      try {
        ttsAbortRef.current.abort();
      } catch {}
      ttsAbortRef.current = null;
    }
    if (ttsAudioRef.current) {
      try {
        ttsAudioRef.current.pause();
      } catch {}
      ttsAudioRef.current = null;
    }
    if (ttsAudioCtxRef.current) {
      try {
        ttsAudioCtxRef.current.close();
      } catch {}
      ttsAudioCtxRef.current = null;
    }
    setIsSpeaking(false);
    wsCoordinatorRef.current?.disposeAll();
    if (ws.current) {
      try {
        if (typeof ws.current._dispose === 'function') {
          ws.current._dispose();
        } else {
          ws.current.close();
        }
      } catch {}
      ws.current = null;
    }
    setConnState('disconnected');
    setIsAuthenticated(false);
    setPin('');
    if (reason) {
      setAuthError(reason);
    }
  }, []);

  // Override fetch to include token strictly for same-origin /api/ routes & expire session on HTTP 401 (#247, #351)
  useEffect(() => {
    const originalFetch = window.fetch.bind(window);
    window.fetch = createApiFetchInterceptor({
      originalFetch,
      getOrigin: () => window.location.origin,
      getToken: () => apiTokenRef.current,
      onSessionExpired: expireSession,
    });
    return () => {
      window.fetch = originalFetch;
    };
  }, [expireSession]);

  useEffect(() => {
    authRef.current = isAuthenticated;
  }, [isAuthenticated]);

  useEffect(() => {
    pinRef.current = pin;
  }, [pin]);

  useEffect(() => {
    passwordRef.current = password;
  }, [password]);

  // Fetch server macros
  useEffect(() => {
    if (!isAuthenticated) return;
    const fetchServerMacros = async () => {
      try {
        const res = await fetch('/api/macros');
        const data = await res.json();
        if (Array.isArray(data)) {
          setMacroLibrary((prev) => {
            const localMacros = prev.filter((m) => !m.isServer);
            const serverMacros = data.map((m) => ({ ...m, isServer: true }));
            const merged = [...localMacros];
            serverMacros.forEach((sm) => {
              const idx = merged.findIndex((lm) => lm.id === sm.id);
              if (idx >= 0) merged[idx] = sm;
              else merged.push(sm);
            });
            localStorage.setItem('aim-macro-library', JSON.stringify(merged));
            return merged;
          });
        }
      } catch (err) {
        console.error('Failed to fetch server macros', err);
      }
    };
    fetchServerMacros();
  }, [isAuthenticated]);

  const fetchSessionsNowRef = useRef(null);
  const fleetRefreshCtrlRef = useRef(null);

  const scheduleFastFleetRefresh = useCallback(() => {
    fleetRefreshCtrlRef.current?.scheduleFast();
  }, []);

  const applyRecentSessionsPayload = useCallback((data) => {
    if (Array.isArray(data?.sessions)) setRecentSessions(data.sessions);
    if (Number.isFinite(Number(data?.limit)) && Number(data.limit) > 0) setRecentSessionsLimit(Number(data.limit));
  }, []);

  const recordRecentSession = useCallback(
    async (name) => {
      if (!name) return;
      setRecentSessions((prev) => [name, ...prev.filter((s) => s !== name)].slice(0, recentSessionsLimit));
      try {
        const res = await fetch('/api/recent-sessions', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ session: name }),
        });
        if (res.ok) applyRecentSessionsPayload(await res.json());
      } catch {
        /* offline: keep the optimistic local order */
      }
    },
    [recentSessionsLimit, applyRecentSessionsPayload]
  );

  const updateRecentSessionsLimit = useCallback(
    async (limit) => {
      setRecentSessionsLimit(limit);
      try {
        const res = await fetch('/api/recent-sessions/settings', {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ limit }),
        });
        if (res.ok) applyRecentSessionsPayload(await res.json());
      } catch {
        /* ignore; next fetch re-syncs */
      }
    },
    [applyRecentSessionsPayload]
  );

  // Pull the shared RECENT list on login and whenever the Fleet panel opens (picks up other devices).
  useEffect(() => {
    if (!isAuthenticated) return;
    let cancelled = false;
    fetch('/api/recent-sessions')
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (!cancelled && data) applyRecentSessionsPayload(data);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [isAuthenticated, showFleetSidebar, applyRecentSessionsPayload]);

  // Fetch tmux sessions + fleet telemetry (#209)
  useEffect(() => {
    if (!isAuthenticated) return;
    const fetchSessions = async (forceFresh = false) => {
      try {
        const res = await fetch(forceFresh === true ? '/api/sessions?fresh=1' : '/api/sessions');
        const data = await res.json();
        reconcileServerBuildId(data.build_id || res.headers?.get?.('x-aim-build'), 'poll');
        if (Array.isArray(data.sessions)) {
          setSessions((prev) =>
            JSON.stringify(prev) === JSON.stringify(data.sessions) ? prev : data.sessions
          );
        }
        if (Array.isArray(data.fleet)) {
          setFleet(data.fleet);
          const newlyCompleted = [];
          let triggeredWaiting = false;
          const currWaiting = [];
          data.fleet.forEach((item) => {
            const sName = item.session_name;
            const prevSt = prevStatusRef.current[sName];
            const currDigest = item.turn_digest || item.spoken_summary || '';
            if (prevSt === undefined || sName === activeSession) {
              lastChimedDigestRef.current[sName] = currDigest;
            }
            if (item.status === 'WAITING') {
              currWaiting.push(sName);
              if (prevSt && prevSt !== 'WAITING') {
                triggeredWaiting = true;
              }
            }
            if (prevSt === 'THINKING' && item.status === 'IDLE' && sName !== activeSession) {
              if (!currDigest || lastChimedDigestRef.current[sName] !== currDigest) {
                newlyCompleted.push(sName);
                lastChimedDigestRef.current[sName] = currDigest;
              }
            }
            const currSummary = item.spoken_summary || '';
            const prevSummary = lastSpokenSummaryRef.current[sName];
            if (prevSummary === undefined) {
              lastSpokenSummaryRef.current[sName] = currSummary;
            } else if (item.status !== 'THINKING' && currSummary) {
              const turnFinished =
                prevSt === 'THINKING' && (item.status === 'IDLE' || item.status === 'WAITING');
              if (currSummary !== prevSummary || turnFinished) {
                lastSpokenSummaryRef.current[sName] = currSummary;
                if (sName === activeSession && voiceAutoReadRef.current) {
                  speakSummaryText(currSummary);
                }
              }
            }
            prevStatusRef.current[sName] = item.status;
          });
          setWaitingSessions(currWaiting);
          if (triggeredWaiting) {
            playAlertChime('waiting');
          } else if (newlyCompleted.length > 0) {
            playAlertChime('done');
          }
          setUnreadSessions((prev) =>
            reconcileUnreadSessions(
              prev,
              Array.isArray(data.sessions) ? data.sessions : [],
              data.fleet,
              newlyCompleted,
              activeSession
            )
          );
        }
      } catch (err) {
        console.error(err);
      }
    };
    const refreshCtrl = createFleetRefreshController({
      fetchFn: fetchSessions,
    });
    fleetRefreshCtrlRef.current = refreshCtrl;
    fetchSessionsNowRef.current = (forceFresh = false) => refreshCtrl.run(forceFresh === true);
    refreshCtrl.run(false);
    const interval = setInterval(() => refreshCtrl.run(false), 5000);
    return () => {
      clearInterval(interval);
      refreshCtrl.dispose();
      if (fleetRefreshCtrlRef.current === refreshCtrl) {
        fleetRefreshCtrlRef.current = null;
      }
      fetchSessionsNowRef.current = null;
    };
  }, [isAuthenticated, activeSession]);

  const toggleFleetSidebar = () => {
    setShowFleetSidebar((prev) => {
      const next = !prev;
      localStorage.setItem('aim-show-fleet', JSON.stringify(next));
      setTimeout(() => {
        if (fitAddon.current) {
          try {
            fitAddon.current.fit();
          } catch {}
        }
      }, 80);
      return next;
    });
  };

  const scheduleTerminalRefit = useCallback(() => {
    if (splitFitRafRef.current) return;
    splitFitRafRef.current = window.requestAnimationFrame(() => {
      splitFitRafRef.current = null;
      if (fitAddon.current) {
        try {
          fitAddon.current.fit();
        } catch {}
      }
    });
  }, []);

  const handleSplitDividerPointerDown = useCallback(
    (e) => {
      if (e.button !== undefined && e.button !== 0) return;
      const bodyEl = cockpitBodyRef.current;
      if (!bodyEl) return;
      e.preventDefault();
      setIsDraggingSplit(true);

      let latestPct = splitWidthPct;

      const updateFromClientX = (clientX) => {
        const bodyRect = bodyEl.getBoundingClientRect();
        if (bodyRect.width < 600) return;
        const termLeft = terminalColumnRef.current
          ? terminalColumnRef.current.getBoundingClientRect().left
          : bodyRect.left;
        const minBrowserPx = 320;
        const minTerminalPx = 260;
        const availablePx = Math.max(minBrowserPx + minTerminalPx, bodyRect.right - termLeft);
        const maxBrowserPx = Math.max(minBrowserPx, availablePx - minTerminalPx);
        const clampedBrowserPx = Math.max(
          minBrowserPx,
          Math.min(maxBrowserPx, bodyRect.right - clientX)
        );
        const nextPct = Number(((clampedBrowserPx / bodyRect.width) * 100).toFixed(2));
        latestPct = nextPct;
        setSplitWidthPct(nextPct);
        scheduleTerminalRefit();
      };

      const onPointerMove = (ev) => {
        updateFromClientX(ev.clientX);
      };

      const finishDrag = () => {
        window.removeEventListener('pointermove', onPointerMove);
        window.removeEventListener('pointerup', finishDrag);
        window.removeEventListener('pointercancel', finishDrag);
        setIsDraggingSplit(false);
        try {
          localStorage.setItem('aim-split-pane-pct', String(latestPct));
        } catch {}
        setTimeout(() => {
          try {
            fitAddon.current?.fit();
          } catch {}
        }, 60);
      };

      window.addEventListener('pointermove', onPointerMove);
      window.addEventListener('pointerup', finishDrag);
      window.addEventListener('pointercancel', finishDrag);
    },
    [scheduleTerminalRefit, splitWidthPct]
  );

  const handleSplitDividerDoubleClick = useCallback(() => {
    setSplitWidthPct(48);
    try {
      localStorage.setItem('aim-split-pane-pct', '48');
    } catch {}
    setTimeout(() => {
      try {
        fitAddon.current?.fit();
      } catch {}
    }, 60);
  }, []);

  useEffect(() => {
    fetch('/api/node-info')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (d) {
          setNodeInfo(d);
          if (d.build_id) reconcileServerBuildId(d.build_id, 'poll');
        }
      })
      .catch(() => {});
  }, [reconcileServerBuildId]);

  useEffect(() => {
    if (!isAuthenticated) return;
    fetch('/api/sessions/history')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (d && d.counts_by_project) setHistoryCounts(d.counts_by_project);
      })
      .catch(() => {});
    fetch('/api/tmux/settings')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (d && d.settings) setTmuxBootSettings(d.settings);
        if (d && d.resurrect) setResurrectStatus(d.resurrect);
      })
      .catch(() => {});
  }, [isAuthenticated]);

  const createSession = () => {
    setSpawnModalTab('custom');
    setIsSpawnModalOpen(true);
  };

  const openRepoLauncher = () => {
    setSpawnModalTab('repo');
    setIsSpawnModalOpen(true);
  };

  const confirmCreateSession = async (nameOrPayload) => {
    const payload = buildSpawnSessionPayload(nameOrPayload);
    const targetName = payload.name;
    const createRes = await fetch('/api/sessions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const createData = await createRes.json();
    if (!createRes.ok || createData.error) {
      throw new Error(createData.detail || createData.error || 'Failed to spawn session');
    }
    const res = await fetch('/api/sessions');
    const data = await res.json();
    const sorted = [...(data.sessions || [])].sort((a, b) => a.localeCompare(b));
    setSessions(sorted);
    if (Array.isArray(data.fleet)) setFleet(data.fleet);
    setShowHistory(false);
    activeSessionRef.current = targetName;
    setActiveSession(targetName);
    if (ws.current && ws.current.readyState === WebSocket.OPEN) {
      ws.current.send(JSON.stringify({ type: 'switch_session', session: targetName }));
    } else if (apiTokenRef.current) {
      authenticate(null, null);
    }
    if (createData.launched) {
      showWorkspaceToast(`Spawned ${targetName} · ${createData.launched}`);
    }
  };

  const refreshFleetSessions = useCallback(async () => {
    try {
      const res = await fetch('/api/sessions');
      if (!res.ok) return;
      const data = await res.json();
      const sorted = [...(data.sessions || [])].sort((a, b) => a.localeCompare(b));
      setSessions(sorted);
      if (Array.isArray(data.fleet)) setFleet(data.fleet);
    } catch {}
  }, []);

  const saveTmuxWorkspace = async (force = false) => {
    setResurrectBusy(true);
    try {
      const res = await fetch('/api/tmux/resurrect/save', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ force: Boolean(force) }),
      });
      const data = await res.json();
      if (!res.ok) {
        if (res.status === 404) setResurrectStatus({ installed: false, install_hint: data.detail });
        showWorkspaceToast(data.detail || 'tmux-resurrect save failed');
        return;
      }
      if (data.status === 'confirm_required') {
        setResurrectConfirmState({
          warningMessage: data.warning_message,
          activeCount: data.active_session_count ?? 0,
          savedCount: data.saved_session_count ?? 0,
        });
        return;
      }
      setResurrectConfirmState(null);
      showWorkspaceToast(describeResurrectSaveResult(data).message);
    } catch {
      showWorkspaceToast('Failed to save tmux workspace state');
    } finally {
      setResurrectBusy(false);
    }
  };

  const restoreTmuxWorkspace = async () => {
    setResurrectBusy(true);
    try {
      const res = await fetch('/api/tmux/resurrect/restore', { method: 'POST' });
      const data = await res.json();
      if (!res.ok) {
        if (res.status === 404) setResurrectStatus({ installed: false, install_hint: data.detail });
        showWorkspaceToast(data.detail || 'tmux-resurrect restore failed');
        return;
      }
      setIsSelectiveRestoreOpen(false);
      showWorkspaceToast(describeResurrectRestoreResult(data));
      setTimeout(refreshFleetSessions, 2500);
      setTimeout(refreshFleetSessions, 5800);
    } catch {
      showWorkspaceToast('Failed to restore tmux workspace state');
    } finally {
      setResurrectBusy(false);
    }
  };

  const restoreSelectedTmuxSessions = async (selectedSessions) => {
    if (!Array.isArray(selectedSessions) || selectedSessions.length === 0) return;
    setResurrectBusy(true);
    try {
      const res = await fetch('/api/tmux/resurrect/restore-selected', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ sessions: selectedSessions }),
      });
      const data = await res.json();
      if (!res.ok) {
        showWorkspaceToast(data.detail || 'Selective session restore failed');
        return;
      }
      setIsSelectiveRestoreOpen(false);
      showWorkspaceToast(describeResurrectRestoreResult(data));
      setTimeout(refreshFleetSessions, 2500);
      setTimeout(refreshFleetSessions, 5800);
    } catch {
      showWorkspaceToast('Failed to restore selected sessions');
    } finally {
      setResurrectBusy(false);
    }
  };

  const fastResumeSession = async (targetSession) => {
    const target = typeof targetSession === 'string' && targetSession ? targetSession : activeSession;
    if (!target) return;
    try {
      const res = await fetch(`/api/sessions/${encodeURIComponent(target)}/fast-resume`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({}),
      });
      const data = await res.json();
      if (!res.ok) {
        showWorkspaceToast(data.detail || 'Fast resume (-c) failed');
        return;
      }
      showWorkspaceToast(`Resumed ${data.command} in ${target} (${data.mode})`);
      setTimeout(refreshFleetSessions, 600);
    } catch {
      showWorkspaceToast('Fast resume (-c) request failed');
    }
  };

  const killSession = async (targetName) => {
    const target = typeof targetName === 'string' && targetName ? targetName : activeSession;
    if (!target) return;
    setSessionToDelete(target);
    setIsDeleteSessionModalOpen(true);
  };

  const confirmKillSession = async (sessionToKill) => {
    setIsDeleteSessionModalOpen(false);
    setSessionToDelete('');
    if (!sessionToKill) return;
    try {
      const res = await fetch('/api/sessions');
      const data = await res.json();
      const otherSessions = (data.sessions || []).filter((s) => s !== sessionToKill);

      if (sessionToKill === activeSession) {
        if (otherSessions.length > 0) {
          const nextSession = otherSessions[0];
          if (ws.current && ws.current.readyState === WebSocket.OPEN) {
            ws.current.send(JSON.stringify({ type: 'switch_session', session: nextSession }));
          }
          setActiveSession(nextSession);
        } else {
          setActiveSession('');
        }
      }

      setTimeout(async () => {
        await fetch(`/api/sessions/${encodeURIComponent(sessionToKill)}?delete_workspace=false`, {
          method: 'DELETE',
        });
        const finalRes = await fetch('/api/sessions');
        const finalData = await finalRes.json();
        setSessions(finalData.sessions || []);
        if (Array.isArray(finalData.fleet)) setFleet(finalData.fleet);
      }, 100);
    } catch (e) {
      console.error(e);
    }
  };

  const renameSession = async (oldName, newName) => {
    const src = typeof oldName === 'string' ? oldName.trim() : '';
    const dst = typeof newName === 'string' ? newName.trim() : '';
    if (!src || !dst) {
      return { ok: false, error: 'Session name cannot be empty.' };
    }
    if (src === dst) {
      return { ok: true };
    }
    try {
      const res = await fetch(`/api/sessions/${encodeURIComponent(src)}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ new_name: dst }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        return { ok: false, error: data.detail || data.error || `Rename failed (${res.status})` };
      }

      // Migrate per-session layout, digests, badges, and lists seamlessly without dropping the WS
      sessionLayoutMapRef.current = saveSessionLayoutMap(
        renameSessionLayout(sessionLayoutMapRef.current, src, dst)
      );
      if (Object.prototype.hasOwnProperty.call(lastChimedDigestRef.current, src)) {
        lastChimedDigestRef.current[dst] = lastChimedDigestRef.current[src];
        delete lastChimedDigestRef.current[src];
      }
      setUnreadSessions((prev) => prev.map((s) => (s === src ? dst : s)));
      setRecentSessions((prev) => {
        const mapped = prev.map((s) => (s === src ? dst : s));
        return [...new Set(mapped)];
      });
      setHistoryCounts((prev) => {
        if (!Object.prototype.hasOwnProperty.call(prev, src)) return prev;
        const next = { ...prev, [dst]: prev[src] };
        delete next[src];
        return next;
      });
      setSessions((prev) => prev.map((s) => (s === src ? dst : s)));
      setFleet((prev) =>
        prev.map((item) => (item && item.session_name === src ? { ...item, session_name: dst } : item))
      );

      if (activeSessionRef.current === src || activeSession === src) {
        activeSessionRef.current = dst;
        setActiveSession(dst);
        if (ws.current && ws.current.readyState === WebSocket.OPEN) {
          ws.current.send(JSON.stringify({ type: 'switch_session', session: dst }));
        }
      }

      showWorkspaceToast(`Renamed ${src} → ${dst}`);
      setTimeout(() => {
        refreshFleetSessions();
      }, 150);
      return { ok: true, data };
    } catch {
      return { ok: false, error: 'Network error renaming session.' };
    }
  };

  const toggleSessionAutoMemory = async (sessionName, target = 'toggle') => {
    const cleanName = typeof sessionName === 'string' ? sessionName.trim() : '';
    if (!cleanName) {
      return { ok: false, error: 'Session name cannot be empty.' };
    }
    try {
      const res = await fetch(`/api/sessions/${encodeURIComponent(cleanName)}/mode`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ target }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || data?.ok === false) {
        const msg =
          data?.detail || data?.error || `Mode switch failed (${res.status})`;
        showWorkspaceToast(msg);
        return { ok: false, error: msg };
      }

      const nextAuto = Boolean(data.auto_memory || data.mode === 'vessel');
      const nextOsMode = data.os_mode || (nextAuto ? 'joshua-vessel' : 'joshua');
      setFleet((prev) =>
        prev.map((item) =>
          item && item.session_name === cleanName
            ? {
                ...item,
                os_mode: nextOsMode,
                controlled_memory: nextAuto,
                vessel_meta: nextAuto ? data.vessel_meta || item.vessel_meta : null,
              }
            : item
        )
      );

      showWorkspaceToast(
        nextAuto
          ? `${cleanName}: Auto Memory Mode ON (self-managing Baton-Relay & Wiki)`
          : `${cleanName}: Developer GitOps Mode ON`
      );
      setTimeout(() => {
        refreshFleetSessions(true);
      }, 80);
      return { ok: true, data };
    } catch {
      const msg = 'Network error switching workspace memory mode.';
      showWorkspaceToast(msg);
      return { ok: false, error: msg };
    }
  };

  const applyWorkspacePaneState = useCallback((pane, nextSplit) => {
    setShowFiles(pane === 'files');
    setShowBrowser(pane === 'browser');
    if (typeof nextSplit === 'boolean') {
      setSplitMode(nextSplit);
    }
  }, []);

  const switchToSession = (newSession) => {
    if (!newSession) {
      setActiveSession('');
      applyWorkspacePaneState('terminal', undefined);
      setPreferredBrowserTargetId('');
      setShowHistory(false);
      setFileSelectMode(false);
      setRequestedExplorerFile(null);
      closeNativeScrollMode();
      if (typeof window !== 'undefined' && window.innerWidth < 768) {
        setShowFleetSidebar(false);
      }
      return;
    }
    const prevSession = activeSessionRef.current;
    if (newSession !== prevSession) {
      closeNativeScrollMode();
      setShowHistory(false);
      setRequestedExplorerFile(null);
    }
    setActiveSession(newSession);
    setUnreadSessions((prev) => prev.filter((s) => s !== newSession));
    recordRecentSession(newSession);
    const matchedFleet = fleet.find((f) => f.session_name === newSession);
    if (matchedFleet) {
      lastChimedDigestRef.current[newSession] =
        matchedFleet.turn_digest || matchedFleet.spoken_summary || '';
      const isRawTarget =
        matchedFleet.vessel === 'service' ||
        (matchedFleet.vessel === 'shell' && !matchedFleet.tokens_used);
      if (isRawTarget) {
        setTmuxStageMode((matchedFleet.window_count || matchedFleet.pane_count || 1) > 1 ? 'grid' : 'pty');
      }
    }
    const desktopSplit = typeof window !== 'undefined' ? window.innerWidth > 900 : true;
    const currentPane = showBrowser ? 'browser' : showFiles ? 'files' : 'terminal';
    const resolved = resolveSessionLayoutOnSwitch({
      layoutMode: sessionLayoutModeRef.current,
      layoutMap: sessionLayoutMapRef.current,
      targetSession: newSession,
      currentPane,
      currentSplitMode: splitMode,
      defaultSplit: desktopSplit,
      currentStageMode: agentStageModeRef.current,
      defaultStageMode: loadAgentStageMode(
        typeof window !== 'undefined' ? window.localStorage : null
      ),
      matchedFleet,
    });
    applyWorkspacePaneState(resolved.pane, resolved.splitMode);
    agentStageModeRef.current = resolved.stageMode;
    setAgentStageModeState(resolved.stageMode);
    setPreferredBrowserTargetId(resolved.browserTargetId);
    pendingSessionBottomScrollRef.current = true;
    rawTermWheelUpAtRef.current = 0;
    rawTermExitedAtRef.current = 0;
    setRawTermCopyModeOptimistic(false);
    if (term.current) {
      try {
        term.current.scrollToBottom?.();
      } catch {}
    }
    if (ws.current && ws.current.readyState === WebSocket.OPEN) {
      ws.current.send(JSON.stringify({ type: 'switch_session', session: newSession }));
      if (fitAddon.current) {
        setTimeout(() => {
          try {
            fitAddon.current?.fit();
            term.current?.scrollToBottom?.();
          } catch {}
          const dims = fitAddon.current.proposeDimensions();
          if (dims && ws.current && ws.current.readyState === WebSocket.OPEN) {
            ws.current.send(JSON.stringify({ type: 'resize', cols: dims.cols, rows: dims.rows }));
          }
        }, 100);
      }
    } else if (apiTokenRef.current && newSession) {
      activeSessionRef.current = newSession;
      authenticate(null, null);
    }
  };

  const exitRawTermCopyMode = useCallback(async (sessionName = activeSessionRef.current) => {
    rawTermExitedAtRef.current = Date.now();
    rawTermWheelUpAtRef.current = 0;
    setRawTermCopyModeOptimistic(false);
    setXtermScrolledUp(false);
    try {
      term.current?.scrollToBottom?.();
    } catch {}
    if (!sessionName) return;
    try {
      await fetch(`/api/sessions/${encodeURIComponent(sessionName)}/exit-copy-mode`, {
        method: 'POST',
      });
    } catch {
      // Non-fatal; fast fleet refresh reconciles state
    }
    scheduleFastFleetRefresh();
  }, [scheduleFastFleetRefresh]);

  useEffect(() => {
    const matched = fleet.find((f) => f.session_name === activeSession);
    const serverInCopy = Boolean(matched?.in_copy_mode);
    const now = Date.now();
    if (serverInCopy) {
      if (now - rawTermExitedAtRef.current >= RAW_TERM_EXIT_SUPPRESS_MS) {
        setRawTermCopyModeOptimistic((prev) => (prev ? prev : true));
      }
    } else if (now - rawTermWheelUpAtRef.current >= RAW_TERM_EXIT_SUPPRESS_MS) {
      setRawTermCopyModeOptimistic((prev) => (prev ? false : prev));
    }
  }, [fleet, activeSession]);

  const sendSessionCommand = async (sessionName, command, vessel = '') => {
    const matched = fleet.find((f) => f.session_name === sessionName);
    const effVessel = vessel || matched?.vessel || '';
    const res = await fetch(`/api/sessions/${encodeURIComponent(sessionName)}/command`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ command, vessel: effVessel }),
    });
    if (!res.ok) {
      throw new Error(`Command injection failed: ${res.status}`);
    }
    return res.json();
  };

  const handlePinInput = (digit) => {
    if (pin.length < 6) {
      setPin((prev) => prev + digit);
      setAuthError('');
    }
  };

  const handleBackspace = () => {
    setPin((prev) => prev.slice(0, -1));
    setAuthError('');
  };

  const handlePasteClick = async () => {
    try {
      const pastedText = await navigator.clipboard.readText();
      const digits = pastedText.replace(/\D/g, '').slice(0, 6);
      if (digits.length > 0) {
        setPin(digits);
        setAuthError('');
      }
    } catch (err) {
      console.error('Failed to read clipboard:', err);
    }
  };

  useEffect(() => {
    if (pin.length === 6) {
      authenticate(pin, password, 'admin');
    }
  }, [pin, password]);

  useEffect(() => {
    if (isAuthenticated) return;
    const handlePaste = (e) => {
      e.preventDefault();
      const pastedText = e.clipboardData.getData('text');
      const digits = pastedText.replace(/\D/g, '').slice(0, 6);
      if (digits.length > 0) {
        setPin(digits);
        setAuthError('');
      }
    };
    window.addEventListener('paste', handlePaste);
    return () => window.removeEventListener('paste', handlePaste);
  }, [isAuthenticated]);

  const handleLogout = async () => {
    const tokenToRevoke = apiTokenRef.current;
    expireSession('');
    if (tokenToRevoke) {
      try {
        await window.fetch('/api/logout', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'x-api-token': tokenToRevoke,
          },
        });
      } catch (e) {
        console.error('Logout failed', e);
      }
    }
  };

  const handleWebAuthnLogin = (token, passedE2eeSecret, serverBuildId = '') => {
    apiTokenRef.current = token;
    setApiToken(token || '');
    localStorage.setItem('aim-token', token);
    if (passedE2eeSecret !== undefined) {
      setE2eeSecret(passedE2eeSecret);
    }
    setAuthError('');
    if (reconcileServerBuildId(serverBuildId, 'auth')) {
      return;
    }
    authenticate(null, null, 'admin', passedE2eeSecret);
  };

  const authenticate = async (token, pass, harness = 'admin', explicitE2eeSecret = undefined) => {
    if (token !== null && (!pass || !passphrase)) {
      setAuthError(!passphrase ? 'Please enter Name first' : 'Please enter Admin Password first');
      setPin('');
      return;
    }

    harnessRef.current = harness;
    wsCoordinatorRef.current?.clearScheduledReconnect();

    if (token && pass) {
      try {
        const res = await window.fetch('/api/auth', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ token, password: pass, passphrase }),
        });
        if (!res.ok) {
          setAuthError('Invalid or expired PIN');
          setPin('');
          return;
        }
        const data = await res.json();
        apiTokenRef.current = data.api_token;
        setApiToken(data.api_token || '');
        localStorage.setItem('aim-token', data.api_token);
        if (reconcileServerBuildId(data.build_id || res.headers?.get?.('x-aim-build'), 'auth')) {
          return;
        }
      } catch {
        setAuthError('Connection failed');
        setPin('');
        return;
      }
    }

    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${protocol}//${window.location.host}/ws`;

    wsCoordinatorRef.current?.disposeAll();
    ws.current = null;

    const rawSocket = new WebSocket(wsUrl);
    rawSocket.binaryType = 'arraybuffer';

    const effectiveE2eeSecret =
      explicitE2eeSecret !== undefined ? explicitE2eeSecret : e2eeSecretRef.current;
    const socket = new E2EESocketWrapper(rawSocket, effectiveE2eeSecret);
    socket.init();

    let pingInterval;
    let disposed = false;
    let authRequestedSession = '';
    let lastServerMessageAt = Date.now();

    const handleVisibilityChange = () => {
      if (disposed || document.visibilityState !== 'visible') return;
      lastServerMessageAt = Date.now();
      if (socket.readyState === WebSocket.OPEN) {
        socket.send(JSON.stringify({ type: 'ping', ts: Date.now() }));
      }
    };
    document.addEventListener('visibilitychange', handleVisibilityChange);

    socket._dispose = () => {
      disposed = true;
      if (pingInterval) clearInterval(pingInterval);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
      wsCoordinatorRef.current?.releaseSocket(socket);
      socket.close();
    };

    wsCoordinatorRef.current?.beginHandshake(socket);

    socket.onopen = () => {
      authRequestedSession = activeSessionRef.current || '';
      lastServerMessageAt = Date.now();
      socket.send(
        JSON.stringify({
          type: 'auth',
          token: apiTokenRef.current,
          harness: harnessRef.current,
          session: authRequestedSession || undefined,
          client_id: clientIdRef.current,
        })
      );
    };

    socket.onmessage = (event) => {
      lastServerMessageAt = Date.now();
      if (typeof event.data === 'string') {
        try {
          const msg = JSON.parse(event.data);
          if (msg.type === 'pong') {
            return;
          }
          if (msg.type === 'auth_success') {
            wsCoordinatorRef.current?.promoteActive(socket);
            ws.current = socket;
            authRef.current = true;
            reconnectAttempts.current = 0;
            setConnState('connected');
            setIsAuthenticated(true);
            if (activeSessionRef.current && activeSessionRef.current !== authRequestedSession) {
              socket.send(
                JSON.stringify({
                  type: 'switch_session',
                  session: activeSessionRef.current,
                })
              );
            }
            if (fitAddon.current) {
              const dims = fitAddon.current.proposeDimensions();
              if (dims && socket.readyState === WebSocket.OPEN) {
                socket.send(JSON.stringify({ type: 'resize', cols: dims.cols, rows: dims.rows }));
              }
            }

            pingInterval = setInterval(() => {
              if (socket.readyState === WebSocket.OPEN) {
                if (
                  document.visibilityState === 'visible' &&
                  Date.now() - lastServerMessageAt > 35000
                ) {
                  socket.close();
                  return;
                }
                socket.send(JSON.stringify({ type: 'ping', ts: Date.now() }));
              }
            }, 10000);
            return;
          } else if (msg.type === 'auth_failed') {
            setAuthError('Invalid or expired PIN');
            setPin('');
            socket.close();
            return;
          } else if (msg.type === 'session_missing') {
            if (term.current) {
              term.current.writeln('\x1b[33m[!] ' + (msg.message || 'Session is not running.') + '\x1b[0m');
            }
            activeSessionRef.current = '';
            setActiveSession('');
            setConnState('disconnected');
            refreshFleetSessions();
            return;
          } else if (msg.type === 'error') {
            if (authRef.current && term.current) {
              term.current.writeln('\x1b[31m[!] ' + (msg.message || 'Error') + '\x1b[0m');
            }
            return;
          }
        } catch {
          if (authRef.current && term.current) {
            term.current.write(event.data, () => {
              if (pendingSessionBottomScrollRef.current) {
                pendingSessionBottomScrollRef.current = false;
                try {
                  term.current?.scrollToBottom?.();
                } catch {}
              }
            });
          }
        }
      }

      if (event.data instanceof ArrayBuffer) {
        if (term.current) {
          term.current.write(new Uint8Array(event.data), () => {
            if (pendingSessionBottomScrollRef.current) {
              pendingSessionBottomScrollRef.current = false;
              try {
                term.current?.scrollToBottom?.();
              } catch {}
            }
          });
        }
      }
    };

    socket.onclose = (event) => {
      if (pingInterval) clearInterval(pingInterval);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
      wsCoordinatorRef.current?.releaseSocket(socket);
      if (ws.current === socket) {
        ws.current = null;
      }
      if (disposed) return;
      if (event.code === 1008) {
        if (term.current)
          term.current.writeln('\x1b[31m\n[Session expired. Please log in again.]\x1b[0m');
        expireSession('Session expired — please sign in again');
        return;
      }
      if (event.code === 4004) {
        setConnState('disconnected');
        return;
      }

      if (authRef.current) {
        const MAX_RECONNECT = 5;
        const BASE_DELAY = 1000;
        reconnectAttempts.current++;

        if (reconnectAttempts.current > MAX_RECONNECT) {
          if (term.current)
            term.current.writeln(
              '\x1b[31m\n[Connection lost. Max retries exceeded. Returning to login.]\x1b[0m'
            );
          setConnState('disconnected');
          wsCoordinatorRef.current?.scheduleReconnect(() => handleLogout(), 2000);
          return;
        }

        const delay = BASE_DELAY * Math.pow(2, reconnectAttempts.current - 1);
        setConnState('reconnecting');
        if (term.current)
          term.current.writeln(
            `\x1b[33m\n[Reconnecting... attempt ${reconnectAttempts.current}/${MAX_RECONNECT} (${
              delay / 1000
            }s)]\x1b[0m`
          );
        wsCoordinatorRef.current?.scheduleReconnect(() => authenticate(null, null), delay);
      } else {
        setConnState('disconnected');
        setAuthError('Connection failed');
        setPin('');
      }
    };
  };

  const syncMacrosToServer = async (library) => {
    const serverMacros = library.filter((m) => m.isServer).map(({ isServer, ...rest }) => rest);
    try {
      await fetch('/api/macros', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ macros: serverMacros }),
      });
    } catch (e) {
      console.error('Failed to sync macros to server', e);
    }
  };

  const toggleMacroPin = (id) => {
    const updated = macroLibrary.map((m) => (m.id === id ? { ...m, isPinned: !m.isPinned } : m));
    setMacroLibrary(updated);
    localStorage.setItem('aim-macro-library', JSON.stringify(updated));
    if (updated.find((m) => m.id === id)?.isServer) syncMacrosToServer(updated);
  };

  const saveMacro = (editingId, label, cmd, voiceTrigger, isServer) => {
    if (!label || !cmd) return;
    let updated;
    if (editingId) {
      updated = macroLibrary.map((m) =>
        m.id === editingId ? { ...m, label, cmd, voiceTrigger, isServer } : m
      );
    } else {
      updated = [
        ...macroLibrary,
        { id: Date.now().toString(), label, cmd, voiceTrigger, isPinned: true, isServer },
      ];
    }
    setMacroLibrary(updated);
    localStorage.setItem('aim-macro-library', JSON.stringify(updated));
    syncMacrosToServer(updated);
  };

  const deleteMacro = (id) => {
    if (!window.confirm('Delete this macro permanently?')) return;
    const isServer = macroLibrary.find((m) => m.id === id)?.isServer;
    const updated = macroLibrary.filter((m) => m.id !== id);
    setMacroLibrary(updated);
    localStorage.setItem('aim-macro-library', JSON.stringify(updated));
    if (isServer) syncMacrosToServer(updated);
  };

  const importMacros = (importedMacros, mode) => {
    const res = applyMacroImport(macroLibrary, importedMacros, mode);
    if (!res.mutated) return;
    setMacroLibrary(res.macros);
    localStorage.setItem('aim-macro-library', JSON.stringify(res.macros));
    syncMacrosToServer(res.macros);
  };

  const syncTerminalFitAndResize = useCallback(() => {
    if (!fitAddon.current || !terminalRef.current) return;
    try {
      fitAddon.current.fit();
      const dims = fitAddon.current.proposeDimensions();
      if (
        dims &&
        dims.cols > 0 &&
        dims.rows > 0 &&
        ws.current &&
        ws.current.readyState === WebSocket.OPEN
      ) {
        ws.current.send(JSON.stringify({ type: 'resize', cols: dims.cols, rows: dims.rows }));
      }
    } catch {}
  }, []);

  // Sync xterm.js font size and theme across UI schemes + Terminal Palette overrides (#256, #272)
  useEffect(() => {
    if (term.current) {
      term.current.options.fontSize = termFontSize;
      term.current.options.theme = resolveXtermPalette(theme, termTheme);
      setTimeout(() => syncTerminalFitAndResize(), 50);
    }
  }, [termFontSize, termTheme, theme, syncTerminalFitAndResize]);

  // Initialize terminal once authenticated
  useEffect(() => {
    if (!isAuthenticated) return;

    term.current = new Terminal({
      cursorBlink: true,
      theme: resolveXtermPalette(theme, termTheme),
      fontFamily: '"JetBrains Mono", "Fira Code", monospace',
      fontSize: termFontSize,
    });

    fitAddon.current = new FitAddon();
    term.current.loadAddon(fitAddon.current);
    searchAddon.current = new SearchAddon();
    term.current.loadAddon(searchAddon.current);

    if (terminalRef.current) {
      term.current.open(terminalRef.current);

      let fitAttempts = 0;
      if (fitIntervalRef.current) {
        clearInterval(fitIntervalRef.current);
      }
      fitIntervalRef.current = setInterval(() => {
        if (fitAddon.current && terminalRef.current) {
          fitAddon.current.fit();
          const dims = fitAddon.current.proposeDimensions();
          if (dims && ws.current && ws.current.readyState === WebSocket.OPEN) {
            ws.current.send(JSON.stringify({ type: 'resize', cols: dims.cols, rows: dims.rows }));
          }
        }
        fitAttempts++;
        if (fitAttempts >= 10) {
          clearInterval(fitIntervalRef.current);
          fitIntervalRef.current = null;
        }
      }, 150);

      if (typeof document !== 'undefined' && document.fonts?.ready) {
        document.fonts.ready
          .then(() => {
            syncTerminalFitAndResize();
          })
          .catch(() => {});
      }

      const textarea = terminalRef.current.querySelector('textarea');
      if (textarea) {
        textarea.setAttribute('autocorrect', 'off');
        textarea.setAttribute('autocapitalize', 'off');
        textarea.setAttribute('autocomplete', 'off');
        textarea.setAttribute('spellcheck', 'false');
      }
    }

    term.current.writeln('');
    term.current.writeln('\x1b[1;36m      :::::::::::  ::::::::   ::::::::  :::    ::: :::    :::     :::     \x1b[0m');
    term.current.writeln('\x1b[1;36m          :+:     :+:    :+: :+:    :+: :+:    :+: :+:    :+:   :+: :+:   \x1b[0m');
    term.current.writeln('\x1b[1;36m          +:+     +:+    +:+ +:+        +:+    +:+ +:+    +:+  +:+   +:+  \x1b[0m');
    term.current.writeln('\x1b[1;36m          +#+     +#+    +:+ +#++:++#++ +#++:++#++ +#+    +:+ +#++:++#++: \x1b[0m');
    term.current.writeln('\x1b[1;36m          +#+     +#+    +#+        +#+ +#+    +#+ +#+    +#+ +#+     +#+ \x1b[0m');
    term.current.writeln('\x1b[1;36m      #+# #+#     #+#    #+# #+#    #+# #+#    #+# #+#    #+# #+#     #+# \x1b[0m');
    term.current.writeln('\x1b[1;36m       #####       ########   ########  ###    ###  ########  ###     ### \x1b[0m');
    term.current.writeln('');
    term.current.writeln('\x1b[1;32m    A.I.M. SOVEREIGN NODE - EMERALD MATRIX INTERFACE\x1b[0m');
    term.current.writeln('\x1b[90m    ================================================\x1b[0m');
    term.current.writeln('\x1b[32m    [+] Connection Established\x1b[0m');
    if (e2eeSecret) {
      term.current.writeln('\x1b[32m    [+] E2EE Handshake Verified (PBKDF2 AES-256-GCM)\x1b[0m');
    } else {
      term.current.writeln('\x1b[90m    [i] Transport: TLS / WSS (Optional E2EE Off)\x1b[0m');
    }
    term.current.writeln('\x1b[32m    [+] Primary Node Initialized\x1b[0m');
    term.current.writeln('');
    term.current.writeln('\x1b[37m    Welcome, Operator. The Sovereign AI is ready.\x1b[0m');
    term.current.writeln('');

    const syncXtermScrollState = () => {
      const buf = term.current?.buffer?.active;
      const up = Boolean(buf && buf.baseY > 0 && buf.viewportY < buf.baseY);
      setXtermScrolledUp((prev) => (prev === up ? prev : up));
    };
    const scrollDisp = term.current.onScroll?.(syncXtermScrollState);
    const writeDisp = term.current.onWriteParsed?.(syncXtermScrollState);

    term.current.onData((data) => {
      if (data === 'q' || data === '\x1b') {
        rawTermExitedAtRef.current = Date.now();
        setRawTermCopyModeOptimistic(false);
      }
      if (ws.current && ws.current.readyState === WebSocket.OPEN) {
        if (data.startsWith('\x1b[200~') && data.endsWith('\x1b[201~')) {
          const inner = data.slice(6, -6).replace(/\r\n/g, '\n').replace(/\r/g, '\n').replace(/\n+$/, '');
          if (inner) {
            ws.current.send(
              JSON.stringify({
                type: 'paste',
                payload: inner,
                session: activeSessionRef.current,
              })
            );
          }
          return;
        }
        if (data.length > 1 && (data.includes('\n') || data.includes('\r')) && !data.startsWith('\x1b')) {
          const cleaned = data.replace(/\r\n/g, '\n').replace(/\r/g, '\n').replace(/\n+$/, '');
          if (cleaned) {
            ws.current.send(
              JSON.stringify({
                type: 'paste',
                payload: cleaned,
                session: activeSessionRef.current,
              })
            );
          }
          return;
        }
        ws.current.send(JSON.stringify({ type: 'input', payload: data }));
      }
    });

    term.current.attachCustomKeyEventHandler((ev) => {
      if ((ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === 'k') {
        if (ev.type === 'keydown') {
          ev.preventDefault();
          setShowCommandPalette((prev) => !prev);
        }
        return false;
      }
      if ((ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === 'f' && activeSessionRef.current) {
        if (ev.type === 'keydown') {
          ev.preventDefault();
          enterNativeScrollMode({ focusSearch: true });
        }
        return false;
      }
      if (isNativeScrollModeRef.current) return false;
      return true;
    });

    const handleGlobalKeyDown = (ev) => {
      if ((ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === 'k') {
        ev.preventDefault();
        setShowCommandPalette((prev) => !prev);
      } else if (
        (ev.metaKey || ev.ctrlKey) &&
        ev.key.toLowerCase() === 'f' &&
        activeSessionRef.current &&
        !document.querySelector('.modal-overlay')
      ) {
        ev.preventDefault();
        enterNativeScrollMode({ focusSearch: true });
      }
    };
    window.addEventListener('keydown', handleGlobalKeyDown);

    let lastSentCols = 0;
    let lastSentRows = 0;
    const resizeObserver = new ResizeObserver(() => {
      if (fitAddon.current) {
        fitAddon.current.fit();
        const dims = fitAddon.current.proposeDimensions();
        if (
          dims &&
          (dims.cols !== lastSentCols || dims.rows !== lastSentRows) &&
          ws.current &&
          ws.current.readyState === WebSocket.OPEN
        ) {
          lastSentCols = dims.cols;
          lastSentRows = dims.rows;
          ws.current.send(JSON.stringify({ type: 'resize', cols: dims.cols, rows: dims.rows }));
        }
      }
    });

    if (terminalRef.current) {
      resizeObserver.observe(terminalRef.current);
    }

    const TOUCH_SCROLL_THROTTLE_MS = 32;
    let lastTouchY = 0;
    let pendingTouchDeltaY = 0;
    let lastTouchWheelFlushTs = 0;
    let touchFlushTimer = null;

    const flushTouchWheel = () => {
      touchFlushTimer = null;
      if (!terminalRef.current || Math.abs(pendingTouchDeltaY) <= 5) return;
      const wheelEvent = new WheelEvent('wheel', {
        deltaY: pendingTouchDeltaY * 2,
        bubbles: true,
        cancelable: true,
      });
      pendingTouchDeltaY = 0;
      lastTouchWheelFlushTs = Date.now();
      const target = terminalRef.current.querySelector('.xterm-screen') || terminalRef.current;
      target.dispatchEvent(wheelEvent);
    };

    const handleTouchStart = (e) => {
      if (e.touches.length === 1) {
        lastTouchY = e.touches[0].clientY;
        pendingTouchDeltaY = 0;
      }
    };

    const handleTouchMove = (e) => {
      if (e.touches.length === 1) {
        if (isNativeScrollModeRef.current) return;
        e.preventDefault();
        const currentY = e.touches[0].clientY;
        const deltaY = lastTouchY - currentY;
        lastTouchY = currentY;
        pendingTouchDeltaY += deltaY;

        if (Math.abs(pendingTouchDeltaY) > 5) {
          const elapsed = Date.now() - lastTouchWheelFlushTs;
          if (elapsed >= TOUCH_SCROLL_THROTTLE_MS) {
            if (touchFlushTimer) {
              clearTimeout(touchFlushTimer);
              touchFlushTimer = null;
            }
            flushTouchWheel();
          } else if (!touchFlushTimer) {
            touchFlushTimer = setTimeout(flushTouchWheel, TOUCH_SCROLL_THROTTLE_MS - elapsed);
          }
        }
      }
    };

    const handleWheelCapture = (e) => {
      if (isNativeScrollModeRef.current) return;
      if (e.deltaY < -4 && activeSessionRef.current) {
        const now = Date.now();
        const wasRecent = now - rawTermWheelUpAtRef.current < 1500;
        rawTermWheelUpAtRef.current = now;
        rawTermExitedAtRef.current = 0;
        setRawTermCopyModeOptimistic(true);
        if (!wasRecent) {
          scheduleFastFleetRefresh();
        }
      }
    };

    const termEl = terminalRef.current;
    if (termEl) {
      termEl.addEventListener('wheel', handleWheelCapture, { capture: true, passive: true });
      termEl.addEventListener('touchstart', handleTouchStart, { passive: false });
      termEl.addEventListener('touchmove', handleTouchMove, { passive: false });
    }

    return () => {
      if (fitIntervalRef.current) {
        clearInterval(fitIntervalRef.current);
        fitIntervalRef.current = null;
      }
      if (touchFlushTimer) clearTimeout(touchFlushTimer);
      resizeObserver.disconnect();
      window.removeEventListener('keydown', handleGlobalKeyDown);
      if (termEl) {
        termEl.removeEventListener('wheel', handleWheelCapture, { capture: true });
        termEl.removeEventListener('touchstart', handleTouchStart);
        termEl.removeEventListener('touchmove', handleTouchMove);
      }
      if (term.current) term.current.dispose();
      scrollDisp?.dispose?.();
      writeDisp?.dispose?.();
    };
  }, [isAuthenticated]);

  useEffect(() => {
    if (term.current) {
      if (term.current.textarea) {
        term.current.textarea.readOnly = showKeyboard;
        if (showKeyboard) {
          term.current.textarea.blur();
        }
      }
      if (showKeyboard) {
        const textarea = terminalRef.current?.querySelector('textarea');
        if (textarea) textarea.blur();
        composerInputRef.current?.blur?.();
      }

      setTimeout(() => {
        if (fitAddon.current) {
          fitAddon.current.fit();
          const dims = fitAddon.current.proposeDimensions();
          if (dims && ws.current && ws.current.readyState === WebSocket.OPEN) {
            ws.current.send(JSON.stringify({ type: 'resize', cols: dims.cols, rows: dims.rows }));
          }
        }
      }, 50);
    }
  }, [showKeyboard]);

  useEffect(() => {
    if (!showKeyboard || !keyboardAutoHide) return;
    const handleOutsideKbTap = (ev) => {
      if (
        shouldAutoHideKeyboardOnPointerDown(ev.target, {
          showKeyboard: true,
          keyboardAutoHide: true,
          agentStageMode: agentStageModeRef.current,
        })
      ) {
        setShowKeyboard(false);
      }
    };
    window.addEventListener('pointerdown', handleOutsideKbTap, true);
    return () => {
      window.removeEventListener('pointerdown', handleOutsideKbTap, true);
    };
  }, [showKeyboard, keyboardAutoHide]);

  useEffect(() => {
    if (!showKeyboard || !keyboardAutoHide) return;
    if (
      showSettings ||
      showCommandPalette ||
      showMacroLibrary ||
      showForensics ||
      showTokenGrabber ||
      isSpawnModalOpen ||
      isDeleteSessionModalOpen ||
      Boolean(resurrectConfirmState) ||
      isSelectiveRestoreOpen ||
      editingShot
    ) {
      setShowKeyboard(false);
    }
  }, [
    showKeyboard,
    keyboardAutoHide,
    showSettings,
    showCommandPalette,
    showMacroLibrary,
    showForensics,
    showTokenGrabber,
    isSpawnModalOpen,
    isDeleteSessionModalOpen,
    resurrectConfirmState,
    isSelectiveRestoreOpen,
    editingShot,
  ]);

  useEffect(() => {
    if (activeSession && fitAddon.current && ws.current && ws.current.readyState === WebSocket.OPEN) {
      setTimeout(() => {
        fitAddon.current.fit();
        const dims = fitAddon.current.proposeDimensions();
        if (dims) {
          ws.current.send(JSON.stringify({ type: 'resize', cols: dims.cols, rows: dims.rows }));
        }
      }, 100);
    }
  }, [activeSession]);

  const activeFleetItemForSlash = fleet.find(
    (f) => f && f.session_name === activeSession
  );
  const activeFleetVessel = activeFleetItemForSlash?.vessel || '';
  const activeFleetOsMode = activeFleetItemForSlash?.os_mode || '';

  useEffect(() => {
    setSlashDismissed(false);
    setSlashActiveIdx(0);
    if (!isAuthenticated || !activeSession) {
      setSlashCommands([]);
      return undefined;
    }
    const cacheKey = `${activeSession}:${activeFleetVessel}:${activeFleetOsMode}`;
    if (slashCommandsCacheRef.current[cacheKey]) {
      setSlashCommands(slashCommandsCacheRef.current[cacheKey]);
    }
    let cancelled = false;
    (async () => {
      try {
        const qs = activeFleetVessel ? `?vessel=${encodeURIComponent(activeFleetVessel)}` : '';
        const res = await fetch(
          `/api/sessions/${encodeURIComponent(activeSession)}/slash-commands${qs}`
        );
        if (!res.ok || cancelled) return;
        const data = await res.json();
        const cmds = Array.isArray(data?.commands) ? data.commands : [];
        slashCommandsCacheRef.current[cacheKey] = cmds;
        if (!cancelled) {
          setSlashCommands(cmds);
        }
      } catch {
        // Keep cached slash commands on transient failure
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [isAuthenticated, activeSession, activeFleetVessel, activeFleetOsMode]);

  const slashDropdownItems = useMemo(
    () =>
      agentStageMode === 'chat' && !slashDismissed
        ? filterSlashCommands(slashCommands, composerText)
        : [],
    [agentStageMode, slashDismissed, slashCommands, composerText]
  );

  useEffect(() => {
    if (slashActiveIdx >= slashDropdownItems.length) {
      setSlashActiveIdx(0);
    }
  }, [slashActiveIdx, slashDropdownItems.length]);

  const applySlashCommandChoice = useCallback((item) => {
    const filled = completeSlashCommand(item);
    if (!filled) return;
    composerTextRef.current = filled;
    setComposerText(filled);
    setVoiceInterimText('');
    setSlashActiveIdx(0);
    setSlashDismissed(false);
    setTimeout(() => {
      composerInputRef.current?.focus?.();
    }, 0);
  }, []);

  const handleComposerKeyDown = (e) => {
    const activeFleet = fleet.find((f) => f.session_name === activeSession);
    const pendingOpt = (optimisticChatBySession[activeSession] || []).length;
    const canInterrupt =
      agentStageMode === 'chat' &&
      isSessionInterruptible({ status: activeFleet?.status, pendingOptimisticCount: pendingOpt });
    const action = classifyComposerKeyAction(e, {
      slashMenuOpen: slashDropdownItems.length > 0,
      canInterrupt,
    });
    if (action === 'slash_next') {
      e.preventDefault();
      setSlashActiveIdx((prev) => (prev + 1) % slashDropdownItems.length);
    } else if (action === 'slash_prev') {
      e.preventDefault();
      setSlashActiveIdx(
        (prev) => (prev - 1 + slashDropdownItems.length) % slashDropdownItems.length
      );
    } else if (action === 'slash_select') {
      e.preventDefault();
      const chosen = slashDropdownItems[slashActiveIdx] || slashDropdownItems[0];
      if (chosen) applySlashCommandChoice(chosen);
    } else if (action === 'slash_dismiss') {
      e.preventDefault();
      setSlashDismissed(true);
    } else if (action === 'interrupt') {
      e.preventDefault();
      interruptActiveSession();
    } else if (action === 'submit') {
      e.preventDefault();
      submitComposerPrompt();
    }
  };

  useLayoutEffect(() => {
    const el = composerInputRef.current;
    if (!el) return;
    if (composerCustomHeight !== null) {
      const layout = resolveComposerTextareaLayout({
        scrollHeight: el.scrollHeight,
        customHeight: composerCustomHeight,
      });
      el.style.height = `${layout.heightPx}px`;
      el.style.overflowY = layout.overflowY;
      setComposerActionsLayout((prev) => resolveComposerActionsLayout(layout.heightPx, prev));
      return;
    }
    el.style.height = '0px';
    const measured = el.scrollHeight;
    const layout = resolveComposerTextareaLayout({
      scrollHeight: measured,
      customHeight: null,
    });
    el.style.height = `${layout.heightPx}px`;
    el.style.overflowY = layout.overflowY;
    setComposerActionsLayout((prev) => resolveComposerActionsLayout(layout.heightPx, prev));
  }, [
    composerText,
    voiceInterimText,
    composerCustomHeight,
    isListening,
    agentStageMode,
    isAuthenticated,
    activeSession,
    showHistory,
    isNativeScrollMode,
  ]);

  useEffect(() => {
    return () => {
      composerDragCleanupRef.current?.();
      composerDragCleanupRef.current = null;
    };
  }, []);

  const handleComposerResizePointerDown = (e) => {
    if (e.button !== undefined && e.button !== 0) return;
    e.preventDefault();
    const el = composerInputRef.current;
    if (!el) return;
    composerDragCleanupRef.current?.();

    const startHeight = el.getBoundingClientRect().height || el.offsetHeight || 28;
    const startY = e.clientY;
    let latestHeight = startHeight;
    setIsResizingComposer(true);

    const handleMove = (moveEvent) => {
      latestHeight = computeResizedComposerHeight(startHeight, startY, moveEvent.clientY);
      setComposerCustomHeight(latestHeight);
    };

    const finishDrag = () => {
      window.removeEventListener('pointermove', handleMove);
      window.removeEventListener('pointerup', finishDrag);
      window.removeEventListener('pointercancel', finishDrag);
      composerDragCleanupRef.current = null;
      setIsResizingComposer(false);
      saveComposerCustomHeight(
        typeof window !== 'undefined' ? window.localStorage : null,
        latestHeight
      );
    };

    window.addEventListener('pointermove', handleMove);
    window.addEventListener('pointerup', finishDrag);
    window.addEventListener('pointercancel', finishDrag);
    composerDragCleanupRef.current = finishDrag;
  };

  const handleComposerResizeReset = (e) => {
    e.preventDefault();
    setComposerCustomHeight(null);
    saveComposerCustomHeight(typeof window !== 'undefined' ? window.localStorage : null, null);
  };

  const shouldBeListeningRef = useRef(false);
  const lastVoiceEndedWithSpace = useRef(false);
  const lastVoiceEndedSentence = useRef(true);

  const startDictation = () => {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      alert('Voice dictation is not supported by your browser.');
      return;
    }

    if (isListening) {
      shouldBeListeningRef.current = false;
      if (recognitionRef.current) {
        recognitionRef.current.stop();
      }
      setVoiceInterimText('');
      setIsListening(false);
      return;
    }

    shouldBeListeningRef.current = true;
    lastVoiceEndedWithSpace.current = false;
    lastVoiceEndedSentence.current = true;
    setVoiceInterimText('');
    const recognition = new SpeechRecognition();
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.lang = 'en-US';

    recognition.onstart = () => setIsListening(true);

    recognition.onresult = (event) => {
      const interimParts = [];
      const startIdx = typeof event.resultIndex === 'number' ? event.resultIndex : event.results.length - 1;

      for (let i = startIdx; i < event.results.length; i++) {
        const res = event.results[i];
        const transcript = res?.[0]?.transcript || '';
        if (!res?.isFinal) {
          if (transcript.trim()) interimParts.push(transcript.trim());
          continue;
        }

        const cmd = classifyVoiceCommand(transcript, {
          macroLibrary: macroLibraryRef.current,
          voiceAutoEnter: voiceAutoEnterRef.current,
          voiceAutoSend: voiceAutoSendRef.current,
          voiceAutoExecute: voiceAutoExecuteRef.current,
        });
        const inChatMode = agentStageModeRef.current === 'chat';

        if (cmd.kind === 'macro' && cmd.macro) {
          if (ws.current && ws.current.readyState === WebSocket.OPEN) {
            ws.current.send(JSON.stringify({ type: 'input', payload: cmd.macro.cmd }));
          }
          lastVoiceEndedWithSpace.current = false;
          lastVoiceEndedSentence.current = true;
        } else if (cmd.kind === 'submit') {
          if (inChatMode) {
            const target = activeSessionRef.current;
            const hasDraft = Boolean(composerTextRef.current.trim()) || Boolean((stagedAttachmentsRef.current?.[target] || []).length);
            if (hasDraft && submitComposerPromptRef.current) {
              submitComposerPromptRef.current();
            } else if (ws.current && ws.current.readyState === WebSocket.OPEN) {
              ws.current.send(JSON.stringify({ type: 'input', payload: '\r' }));
            }
          } else if (ws.current && ws.current.readyState === WebSocket.OPEN) {
            ws.current.send(JSON.stringify({ type: 'input', payload: '\r' }));
          }
          lastVoiceEndedWithSpace.current = false;
          lastVoiceEndedSentence.current = true;
        } else if (cmd.kind === 'dictation') {
          const formatted = formatDictationTranscript(transcript, {
            voiceAutoCapitalize: voiceAutoCapitalizeRef.current,
            voiceSlashes: voiceSlashesRef.current,
            lastEndedWithSpace: lastVoiceEndedWithSpace.current,
            lastEndedSentence: lastVoiceEndedSentence.current,
          });
          if (!formatted.text) continue;
          if (inChatMode) {
            setComposerText((prev) => {
              const next = appendDictatedTextToComposer(prev, formatted);
              composerTextRef.current = next;
              return next;
            });
          } else if (ws.current && ws.current.readyState === WebSocket.OPEN) {
            ws.current.send(JSON.stringify({ type: 'input', payload: formatted.ptyPayload }));
          }
          lastVoiceEndedWithSpace.current = formatted.endedWithSpace;
          lastVoiceEndedSentence.current = formatted.endedSentence;
        }
      }

      setVoiceInterimText(interimParts.join(' ').trim());
    };

    recognition.onerror = (event) => {
      console.error('Speech recognition error', event.error);
      const hard = ['not-allowed', 'network', 'service-not-allowed', 'audio-capture', 'language-not-supported'];
      if (hard.includes(event.error)) {
        shouldBeListeningRef.current = false;
        setVoiceInterimText('');
        setIsListening(false);
        const msg =
          {
            'not-allowed': 'Microphone permission denied. Allow mic for this site and try again.',
            network:
              'Voice recognition failed (network/service). Brave often cannot use Web Speech — try Chrome or Edge.',
            'service-not-allowed': 'This browser blocks speech recognition. Try Chrome or Edge.',
            'audio-capture': 'Could not capture microphone audio.',
            'language-not-supported': 'Speech language not supported in this browser.',
          }[event.error] || `Voice error: ${event.error}`;
        alert(msg);
      }
    };

    recognition.onend = () => {
      setVoiceInterimText('');
      if (!voiceContinuousRef.current) {
        shouldBeListeningRef.current = false;
        setIsListening(false);
        return;
      }

      if (shouldBeListeningRef.current) {
        try {
          recognition.start();
        } catch {
          setIsListening(false);
        }
      } else {
        setIsListening(false);
      }
    };

    recognitionRef.current = recognition;
    recognition.start();
  };

  const sendCommand = (cmd) => {
    if (ws.current && ws.current.readyState === WebSocket.OPEN) {
      ws.current.send(JSON.stringify({ type: 'input', payload: cmd }));
      lastVoiceEndedWithSpace.current = false;
      return true;
    }
    return false;
  };

  const [interruptFlash, setInterruptFlash] = useState(false);

  const interruptActiveSession = useCallback(async () => {
    const target = activeSessionRef.current || activeSession;
    if (!target) return;
    const matched = fleet.find((f) => f.session_name === target);
    const seq = resolveSessionInterruptSequence({
      vessel: matched?.vessel || '',
      status: matched?.status || 'THINKING',
    });
    const sentViaWs = sendCommand(seq);
    if (!sentViaWs) {
      try {
        await fetch(`/api/sessions/${encodeURIComponent(target)}/interrupt`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            vessel: matched?.vessel || '',
            status: matched?.status || 'THINKING',
          }),
        });
      } catch {}
    }
    setInterruptFlash(true);
    setTimeout(() => setInterruptFlash(false), 900);
    scheduleFastFleetRefresh();
  }, [activeSession, fleet, scheduleFastFleetRefresh]);

  useEffect(() => {
    if (!isAuthenticated || !activeSession) return undefined;
    const handleChatEscape = (ev) => {
      if (ev.key !== 'Escape' || ev.defaultPrevented || ev.ctrlKey || ev.metaKey || ev.altKey) {
        return;
      }
      const matched = fleet.find((f) => f.session_name === activeSession);
      const isRawTmux =
        matched &&
        (matched.vessel === 'service' || (matched.vessel === 'shell' && !matched.tokens_used));
      const inLiveChat =
        !isRawTmux && agentStageMode === 'chat' && !showHistory && !isNativeScrollMode;
      const pendingOpt = (optimisticChatBySession[activeSession] || []).length;
      const canInterrupt = isSessionInterruptible({
        status: matched?.status,
        pendingOptimisticCount: pendingOpt,
      });
      const hasOpenModal = Boolean(
        showCommandPalette ||
          showSettings ||
          showForensics ||
          showTokenGrabber ||
          showMacroLibrary ||
          isSpawnModalOpen ||
          isDeleteSessionModalOpen ||
          Boolean(resurrectConfirmState) ||
          isSelectiveRestoreOpen ||
          showBoltPopover ||
          editingShot ||
          document.querySelector('.modal-overlay, .modal-backdrop, [role="dialog"]')
      );
      const tgt = ev.target;
      const targetInOtherPane = Boolean(
        tgt?.closest?.('.browser-copilot-pane, .file-explorer-pane, .fleet-sidebar')
      );
      const tag = String(tgt?.tagName || '').toUpperCase();
      const targetIsOtherTextInput = Boolean(
        tgt &&
          tgt !== composerInputRef.current &&
          (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || tgt.isContentEditable)
      );
      if (
        shouldHandleChatViewEscape({
          isAuthenticated,
          showLiveChat: inLiveChat,
          hasOpenModal,
          slashMenuOpen: slashDropdownItems.length > 0,
          canInterrupt,
          targetInOtherPane,
          targetIsOtherTextInput,
        })
      ) {
        ev.preventDefault();
        interruptActiveSession();
      }
    };
    window.addEventListener('keydown', handleChatEscape);
    return () => window.removeEventListener('keydown', handleChatEscape);
  }, [
    isAuthenticated,
    activeSession,
    fleet,
    agentStageMode,
    showHistory,
    isNativeScrollMode,
    optimisticChatBySession,
    showCommandPalette,
    showSettings,
    showForensics,
    showTokenGrabber,
    showMacroLibrary,
    isSpawnModalOpen,
    isDeleteSessionModalOpen,
    resurrectConfirmState,
    isSelectiveRestoreOpen,
    showBoltPopover,
    editingShot,
    slashDropdownItems.length,
    interruptActiveSession,
  ]);

  const pasteToTerminal = (rawText, opts = {}) => {
    if (!rawText) return;
    const cleaned = rawText.replace(/\r\n/g, '\n').replace(/\r/g, '\n').replace(/\n+$/, '');
    if (!cleaned) return;
    if (ws.current && ws.current.readyState === WebSocket.OPEN) {
      ws.current.send(
        JSON.stringify({
          type: 'paste',
          payload: cleaned,
          session: activeSessionRef.current || activeSession,
          submit: Boolean(opts.submit),
        })
      );
      lastVoiceEndedWithSpace.current = false;
    }
  };

  const attachToActiveComposer = useCallback((attachment, explicitSession = '') => {
    if (!attachment) return;
    const target = explicitSession || activeSessionRef.current || activeSession || 'default';
    setStagedAttachments((prev) => ({
      ...prev,
      [target]: dedupeStagedAttachment(prev[target], attachment),
    }));
  }, [activeSession]);

  const removeStagedAttachment = useCallback((sessionKey, attId) => {
    setStagedAttachments((prev) => ({
      ...prev,
      [sessionKey]: (prev[sessionKey] || []).filter((item) => item.id !== attId),
    }));
  }, []);

  const updateStagedAttachment = useCallback((sessionKey, updatedAtt) => {
    if (!sessionKey || !updatedAtt?.id) return;
    setStagedAttachments((prev) => ({
      ...prev,
      [sessionKey]: (prev[sessionKey] || []).map((item) =>
        item.id === updatedAtt.id ? updatedAtt : item
      ),
    }));
  }, []);

  const downloadShotFile = useCallback(async (att) => {
    if (!att?.path) return;
    try {
      const res = await fetch(`/api/file/download?path=${encodeURIComponent(att.path)}`);
      if (!res.ok) return;
      const blob = await res.blob();
      const tempUrl = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = tempUrl;
      a.download = att.filename || att.path.split('/').pop() || 'screenshot.png';
      a.rel = 'noopener';
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      setTimeout(() => {
        try {
          URL.revokeObjectURL(tempUrl);
        } catch {}
      }, 4000);
    } catch (err) {
      console.error('Screenshot download failed', err);
    }
  }, []);

  const handleComposerPaste = async (ev) => {
    const items = ev.clipboardData?.items;
    if (!items) return;
    const imgItem = Array.from(items).find((it) => it.type && it.type.startsWith('image/'));
    if (!imgItem) return;
    const file = imgItem.getAsFile();
    if (!file) return;
    ev.preventDefault();
    const originSession = activeSessionRef.current || activeSession || 'default';
    try {
      const bitmapUrl = URL.createObjectURL(file);
      const img = new Image();
      img.onload = async () => {
        try {
          const canvas = document.createElement('canvas');
          canvas.width = img.naturalWidth || img.width || 800;
          canvas.height = img.naturalHeight || img.height || 600;
          const ctx = canvas.getContext('2d');
          if (ctx) ctx.drawImage(img, 0, 0);
          const pngDataUrl = canvas.toDataURL('image/png');
          const res = await fetch('/api/browser/screenshot/save', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ image_base64: pngDataUrl, label: 'clipboard' }),
          });
          const data = await res.json();
          if (res.ok && data?.path) {
            attachToActiveComposer(
              {
                id: `${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
                filename: data.filename,
                path: data.path,
                dims: data.dims,
                url: 'clipboard',
              },
              originSession
            );
          }
        } finally {
          URL.revokeObjectURL(bitmapUrl);
        }
      };
      img.onerror = () => URL.revokeObjectURL(bitmapUrl);
      img.src = bitmapUrl;
    } catch (err) {
      console.error('Clipboard image paste failed', err);
    }
  };

  const submitComposerPrompt = useCallback(() => {
    const target = activeSessionRef.current || activeSession;
    if (!target) return;
    const attachments = stagedAttachmentsRef.current?.[target] || [];
    const attRefs = attachments.map((a) => `@${a.path}`).join(' ');
    const cleanText = normalizeWindowsPathsInText(composerTextRef.current.trim());
    const combined = [cleanText, attRefs].filter(Boolean).join(' ');
    if (!combined) return;
    const isResetCmd = attachments.length === 0 && isSessionResetSlashCommand(cleanText);
    pasteToTerminal(combined, { submit: true });
    if (isResetCmd) {
      const curMeta = liveTurnsMetaRef.current[target] || { source: '', sig: '0:0:0' };
      setChatResetBySession((prev) => ({
        ...prev,
        [target]: { prevSource: curMeta.source, prevSig: curMeta.sig, resetAt: Date.now() },
      }));
      setOptimisticChatBySession((prev) => {
        if (!prev[target]?.length) return prev;
        const next = { ...prev };
        delete next[target];
        return next;
      });
    } else {
      setOptimisticChatBySession((prev) => ({
        ...prev,
        [target]: [
          ...(prev[target] || []).slice(-4),
          { id: `opt-${Date.now()}`, text: cleanText, attachments, createdAt: Date.now() },
        ],
      }));
    }
    composerTextRef.current = '';
    setComposerText('');
    setVoiceInterimText('');
    setSlashDismissed(false);
    setSlashActiveIdx(0);
    lastVoiceEndedWithSpace.current = false;
    lastVoiceEndedSentence.current = true;
    if (attachments.length > 0) {
      setStagedAttachments((prev) => ({ ...prev, [target]: [] }));
    }
    if (keyboardAutoHideRef.current) {
      setShowKeyboard(false);
    }
  }, [activeSession]);
  submitComposerPromptRef.current = submitComposerPrompt;

  const handleComposerSubmit = (e) => {
    e.preventDefault();
    submitComposerPrompt();
  };

  const openSettingsModal = (tab = 'appearance') => {
    setSettingsInitialTab(tab);
    setShowSettings(true);
  };

  const handleOpenUrlInBrowser = useCallback((targetUrl) => {
    if (!targetUrl) return;
    const desktopSplit = typeof window !== 'undefined' ? window.innerWidth > 900 : true;
    setShowBrowser(true);
    setShowFiles(false);
    setSplitMode(desktopSplit);
    persistSessionLayout(activeSessionRef.current, {
      pane: 'browser',
      splitMode: desktopSplit,
    });
    setRequestedBrowserTarget({
      url: targetUrl,
      seq: Date.now(),
    });
    setTimeout(() => {
      try {
        fitAddon.current?.fit();
      } catch {}
    }, 80);
  }, [persistSessionLayout]);

  const handleChatStageDragOver = (e) => {
    const dt = e?.dataTransfer;
    if (!dt) return;
    const types = Array.from(dt.types || []);
    if (types.includes('application/x-aim-file') || types.includes('text/plain')) {
      e.preventDefault();
      dt.dropEffect = 'copy';
      if (!chatDragOver) setChatDragOver(true);
    }
  };

  const handleChatStageDrop = (e) => {
    const dragged = parseDraggedAimFile(e?.dataTransfer);
    setChatDragOver(false);
    if (!dragged?.path) return;
    e.preventDefault();
    e.stopPropagation();
    attachToActiveComposer({
      id: `file-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
      filename: dragged.name || dragged.path.split('/').pop() || 'file',
      path: dragged.path,
      kind: dragged.isDir ? 'folder' : 'file',
      isDir: Boolean(dragged.isDir),
    });
    composerInputRef.current?.focus();
  };

  const handleOpenFileFromChat = useCallback((filePath, line = null, endLine = null) => {
    if (!filePath) return;
    const desktopSplit = typeof window !== 'undefined' ? window.innerWidth > 900 : true;
    setShowFiles(true);
    setShowBrowser(false);
    setSplitMode(desktopSplit);
    persistSessionLayout(activeSessionRef.current, {
      pane: 'files',
      splitMode: desktopSplit,
    });
    setRequestedExplorerFile({
      path: filePath,
      line: line || null,
      endLine: endLine || null,
      seq: Date.now(),
    });
    setTimeout(() => {
      try {
        fitAddon.current?.fit();
      } catch {}
    }, 80);
  }, [persistSessionLayout]);

  const selectWorkspaceTool = (tool) => {
    const desktopSplit = typeof window !== 'undefined' ? window.innerWidth > 900 : true;
    let nextPane = 'terminal';
    let nextSplit = desktopSplit;
    if (tool === 'none') {
      setShowBrowser(false);
      setShowFiles(false);
      setSplitMode(desktopSplit);
    } else if (tool === 'browser') {
      nextPane = 'browser';
      if (showBrowser) {
        nextSplit = !splitMode;
        setSplitMode(nextSplit);
      } else {
        setShowBrowser(true);
        setShowFiles(false);
        setSplitMode(desktopSplit);
      }
    } else if (tool === 'files') {
      nextPane = 'files';
      if (showFiles) {
        nextSplit = !splitMode;
        setSplitMode(nextSplit);
      } else {
        setShowFiles(true);
        setShowBrowser(false);
        setSplitMode(desktopSplit);
      }
    }
    if (activeSessionRef.current) {
      persistSessionLayout(activeSessionRef.current, {
        pane: nextPane,
        splitMode: nextSplit,
      });
    }
    setTimeout(() => {
      try {
        fitAddon.current?.fit();
      } catch {}
    }, 80);
  };

  if (!isAuthenticated) {
    return (
      <AuthScreen
        passphrase={passphrase}
        setPassphrase={setPassphrase}
        password={password}
        setPassword={setPassword}
        showPassword={showPassword}
        setShowPassword={setShowPassword}
        pin={pin}
        authError={authError}
        e2eeSecret={e2eeSecret}
        setE2eeSecret={setE2eeSecret}
        onPinInput={handlePinInput}
        onBackspace={handleBackspace}
        onPasteClick={handlePasteClick}
        onWebAuthnLogin={handleWebAuthnLogin}
        onRefreshApp={handleHardRefreshApp}
        nodeInfo={nodeInfo}
        serverDirectory={serverDirectory}
        onSwitchServer={handleSwitchServer}
        onAddLocalServer={handleAddLocalServer}
        onRemoveLocalServer={handleRemoveLocalServer}
      />
    );
  }

  return (
    <div className="app-container cockpit-shell" data-op-style={operatorStyle} data-op-side={operatorSide}>
      <div className="ld-grid-backdrop" />
      <div className="ld-aurora-wash" />

      {/* Frosted 50px Header (Half-Screen Coherent — Preserves #229 & #255 Invariants) */}
      <header className="app-header ld-header">
        <div className="hdr-cluster">
          <button
            type="button"
            className={`ghost-btn desktop-only ${showFleetSidebar ? 'active' : ''}`}
            onClick={toggleFleetSidebar}
            title="Toggle Multi-Session Fleet Sidebar"
            style={{ position: 'relative' }}
          >
            <Icon name="sidebar" />
            {unreadSessions.length > 0 && (
              <span className="fleet-header-unread-dot" title={`${unreadSessions.length} unread completed session(s)`}>
                {unreadSessions.length}
              </span>
            )}
          </button>

          <div
            className="ld-brand"
            data-scramble-manual="1"
            onClick={() => switchToSession('')}
            onMouseEnter={() => {
              brandAimScramble.triggerScramble();
              brandConnScramble.triggerScramble();
            }}
            onMouseLeave={() => {
              brandAimScramble.resetScramble();
              brandConnScramble.resetScramble();
            }}
            title="Return to A.I.M. Connect Welcome Screen"
          >
            <div className="ld-brand-box">
              <Icon name="aimMark" size={18} />
            </div>
            <div className="ld-brand-word">
              <strong style={{ color: 'var(--text-primary)' }}>{brandAimScramble.display}</strong>
              <span>{brandConnScramble.display}</span>
            </div>
          </div>

          {(nodeInfo?.is_customized || serverDirectory.length > 1) && (
            <button
              type="button"
              className="subbar-util-btn"
              style={{
                height: '24px',
                padding: '0 8px',
                borderColor: nodeInfo?.app_color || 'var(--border-hairline)',
                color: 'var(--text-primary)',
              }}
              onClick={() => openSettingsModal('appearance')}
              title={`Connected to ${nodeInfo?.node_label || nodeInfo?.host || 'this server'} — click to manage or switch AIM-Connect servers`}
            >
              <span
                style={{
                  width: '6px',
                  height: '6px',
                  borderRadius: '50%',
                  background: nodeInfo?.app_color || 'var(--accent)',
                  boxShadow: `0 0 6px ${nodeInfo?.app_color || 'var(--accent)'}`,
                }}
              />
              <span>{nodeInfo?.node_label || nodeInfo?.monogram || 'SERVER'}</span>
            </button>
          )}

          {activeSession && (() => {
            const activeColor = getAgentColor(activeSession);
            return (
              <span
                className="active-session-badge"
                style={{ '--agent-color': activeColor.hex, '--agent-rgb': activeColor.rgb }}
                title={`Active tmux session: ${activeSession} (${activeColor.name})`}
              >
                <span className="project-pill-dot" />
                {activeSession}
              </span>
            );
          })()}

          {waitingSessions.length > 0 && (
            <button
              type="button"
              className="wait-alert-pill hide-halfscreen"
              onClick={() => {
                const targetSess = waitingSessions[0];
                switchToSession(targetSess);
                const wf = fleet.find((f) => f && f.session_name === targetSess);
                if (wf?.browser_waiting_for_human) {
                  setShowBrowser(true);
                  setShowFiles(false);
                  const wTarget = wf.browser_waiting_for_human.targetId || '';
                  if (wTarget) {
                    setPreferredBrowserTargetId(wTarget);
                  }
                  persistSessionLayout(targetSess, {
                    pane: 'browser',
                    ...(wTarget ? { browserTargetId: wTarget } : {}),
                  });
                }
              }}
              title={`Agent waiting for permission or input: ${waitingSessions.join(', ')}`}
            >
              GATE // {waitingSessions.length}
            </button>
          )}

          {unreadSessions.length > 0 && (
            <button
              type="button"
              className="new-reply-pill hide-halfscreen"
              onClick={() => switchToSession(unreadSessions[0])}
              title="Click to jump straight to next unread completed session"
            >
              NEW // {unreadSessions.length}
            </button>
          )}
        </div>

        <div className="hdr-center desktop-only">
          <div
            className="cmdk-bar"
            onClick={() => setShowCommandPalette(true)}
            title="Open Command Palette (⌘K / Ctrl+K)"
          >
            <span className="cmdk-bar-inner">
              <Icon name="search" />
              <span className="cmdk-bar-text">Search nodes, files, commands...</span>
            </span>
            <span className="mono-kbd">⌘K</span>
          </div>

          <div className="seg-rail">
            <button
              type="button"
              className={`seg-item ${!showBrowser && !showFiles ? 'active' : ''}`}
              data-scramble-manual="1"
              onClick={() => selectWorkspaceTool('none')}
              onMouseEnter={termTabScramble.triggerScramble}
              onMouseLeave={termTabScramble.resetScramble}
              title="Terminal Only"
            >
              <Icon name="terminal" />
              <span>{termTabScramble.display}</span>
            </button>
            <button
              type="button"
              className={`seg-item ${showBrowser ? 'active' : ''}`}
              data-scramble-manual="1"
              onClick={() => selectWorkspaceTool('browser')}
              onMouseEnter={browserTabScramble.triggerScramble}
              onMouseLeave={browserTabScramble.resetScramble}
              title="Toggle Live CDP Co-Pilot Browser Split-Pane (Re-click to toggle Split vs Full)"
            >
              <Icon name="globe" />
              <span>{browserTabScramble.display}</span>
              {showBrowser && (
                <span className={`seg-expand-badge ${!splitMode ? 'is-full' : ''}`}>
                  {!splitMode ? 'SPLIT' : 'FULL'}
                </span>
              )}
            </button>
            <button
              type="button"
              className={`seg-item ${showFiles ? 'active' : ''}`}
              data-scramble-manual="1"
              onClick={() => selectWorkspaceTool('files')}
              onMouseEnter={filesTabScramble.triggerScramble}
              onMouseLeave={filesTabScramble.resetScramble}
              title="Toggle File Explorer, Brain & Git Diff (Re-click to toggle Split vs Full)"
            >
              <Icon name="files" />
              <span>{filesTabScramble.display}</span>
              {showFiles && (
                <span className={`seg-expand-badge ${!splitMode ? 'is-full' : ''}`}>
                  {!splitMode ? 'SPLIT' : 'FULL'}
                </span>
              )}
            </button>
          </div>
        </div>

        <div className="hdr-cluster">
          {appUpdateAvailable && (
            <button
              type="button"
              className="subbar-util-btn active"
              onClick={handleHardRefreshApp}
              title={`New frontend bundle ready (${latestBuildId || 'update'}) — tap to reload`}
            >
              <Icon name="refresh" size={11} />
              <span>UPDATE</span>
            </button>
          )}
          <button
            type="button"
            className={`ghost-btn desktop-only ${showHistory ? 'active' : ''}`}
            data-scramble-manual="1"
            onClick={() => setShowHistory((prev) => !prev)}
            onMouseEnter={historyTabScramble.triggerScramble}
            onMouseLeave={historyTabScramble.resetScramble}
            title="Project Session Notebook & Past-Reincarnations History Vault"
          >
            <Icon name="history" />
            <span className="hide-halfscreen">{historyTabScramble.display}</span>
          </button>

          <button
            type="button"
            className={`ghost-btn ${showKeyboard ? 'active' : ''}`}
            data-kb-toggle="true"
            data-scramble-manual="1"
            onClick={() => setShowKeyboard((prev) => !prev)}
            onMouseEnter={kbTabScramble.triggerScramble}
            onMouseLeave={kbTabScramble.resetScramble}
            title={`Toggle On-Screen Sovereign Keyboard (${showKeyboard ? 'ON' : 'OFF'})`}
          >
            <Icon name="keyboard" />
            <span className="hide-halfscreen">{kbTabScramble.display}</span>
          </button>

          <button
            type="button"
            className={`ghost-btn desktop-only ${showSettings ? 'active' : ''}`}
            onClick={() => openSettingsModal('appearance')}
            title="System Settings (Themes, Standalone App, Keyboard, Voice, Vault & 3FA)"
          >
            <Icon name="settings" />
          </button>

          <div
            className={`status-indicator ${connState}`}
            title={`WebSocket Status: ${connState.toUpperCase()}${e2eeSecret ? ' · E2EE Active' : ''}`}
          />
        </div>
      </header>

      <div
        className={`cockpit-body ${isDraggingSplit ? 'is-resizing-split' : ''} ${
          effectiveSplitMode && (showFiles || showBrowser) ? 'has-split' : ''
        }`}
        ref={cockpitBodyRef}
        style={{ '--split-pane-width': `${splitWidthPct}%` }}
      >
        <FleetSidebar
          isOpen={showFleetSidebar}
          onClose={toggleFleetSidebar}
          sessions={sessions}
          fleet={fleet}
          activeSession={activeSession}
          unreadSessions={unreadSessions}
          recentSessions={recentSessions}
          historyCounts={historyCounts}
          onSelectSession={switchToSession}
          onCreateSession={createSession}
          onOpenRepoLauncher={openRepoLauncher}
          onFastResumeSession={fastResumeSession}
          onSaveWorkspaceState={() => saveTmuxWorkspace(false)}
          onRestoreWorkspaceState={restoreTmuxWorkspace}
          showSidebarResurrectBar={tmuxBootSettings.show_sidebar_resurrect_bar !== false}
          resurrectGate={resurrectGate(resurrectStatus)}
          onKillSession={killSession}
          onRenameSession={renameSession}
          onToggleAutoMemoryMode={toggleSessionAutoMemory}
          onSendSessionCommand={sendSessionCommand}
          onOpenWorkspaceDoc={(sess, absPath) => {
            if (sess && sess !== activeSession) switchToSession(sess);
            handleOpenFileFromChat(absPath);
          }}
        />

        <div
          ref={terminalColumnRef}
          onDragOver={handleChatStageDragOver}
          onDragLeave={(e) => {
            if (!e.currentTarget.contains(e.relatedTarget)) setChatDragOver(false);
          }}
          onDrop={handleChatStageDrop}
          style={{
            display: (!showFiles && !showBrowser) || effectiveSplitMode ? 'flex' : 'none',
            flexDirection: 'column',
            flex: 1,
            minHeight: 0,
            minWidth: 0,
            overflow: 'hidden',
            position: 'relative',
          }}
        >
          {chatDragOver && (
            <div className="chat-file-drop-overlay" aria-hidden="true">
              <Icon name="files" size={20} />
              <span>DROP TO ATTACH @FILE TO CHAT</span>
            </div>
          )}
          {activeSession && (() => {
            const activeFleetItem = fleet.find((f) => f.session_name === activeSession);
            const isRawTmux =
              activeFleetItem &&
              (activeFleetItem.vessel === 'service' ||
                (activeFleetItem.vessel === 'shell' && !activeFleetItem.tokens_used));
            const histCount = historyCounts[activeSession] || 0;
            return (
              <div className="node-subbar">
                <div className="node-title-tag" style={{ minWidth: 0, overflow: 'hidden' }}>
                  <Icon name={isRawTmux ? 'terminal' : 'shield'} />
                  <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {activeSession}
                  </span>
                  {!activeFleetItem?.has_browser_lease && (
                    <span className="mono-kbd" style={{ fontSize: '9px', padding: '1px 5px', color: 'var(--text-muted)' }}>
                      {isRawTmux ? 'SPLIT TMUX' : 'NO BROWSER'}
                    </span>
                  )}
                </div>
                <div className="subbar-tools-row">
                  {isRawTmux ? (
                    <button
                      type="button"
                      className={`subbar-util-btn ${tmuxStageMode === 'grid' ? 'active' : ''}`}
                      onClick={() => {
                        setTmuxStageMode((prev) => {
                          const next = prev === 'grid' ? 'pty' : 'grid';
                          if (next === 'pty') {
                            setTimeout(() => {
                              syncTerminalFitAndResize();
                            }, 60);
                          }
                          return next;
                        });
                      }}
                      title="Toggle Simultaneous Multi-Window Tmux Split Grid vs Interactive Xterm"
                    >
                      <Icon name={tmuxStageMode === 'grid' ? 'grid' : 'terminal'} size={12} />
                      <span>{tmuxStageMode === 'grid' ? 'SPLIT GRID' : 'RAW TERM'}</span>
                    </button>
                  ) : (
                    <button
                      type="button"
                      className="subbar-util-btn"
                      onClick={() => {
                        const next = agentStageMode === 'chat' ? 'pty' : 'chat';
                        setAgentStageMode(next);
                        if (next === 'pty') {
                          setTimeout(() => {
                            try {
                              syncTerminalFitAndResize();
                              term.current?.scrollToBottom?.();
                            } catch {}
                          }, 60);
                        }
                      }}
                      title={
                        agentStageMode === 'chat'
                          ? 'Switch to Raw Interactive Terminal (RAW TERM)'
                          : 'Switch to Structured Chat View (CHAT VIEW)'
                      }
                    >
                      <Icon name={agentStageMode === 'chat' ? 'terminal' : 'message'} size={12} />
                      <span key={agentStageMode}>
                        {agentStageMode === 'chat' ? 'RAW TERM' : 'CHAT VIEW'}
                      </span>
                    </button>
                  )}
                  {!isRawTmux && agentStageMode === 'chat' && (
                    <button
                      type="button"
                      className={`subbar-util-btn ${sessionAutoScroll ? 'active' : ''}`}
                      style={{ padding: '0 6px' }}
                      onClick={() => {
                        setSessionAutoScroll((prev) =>
                          saveSessionAutoScroll(
                            typeof window !== 'undefined' ? window.localStorage : null,
                            !prev
                          )
                        );
                      }}
                      title={`Auto-Scroll to Latest Reply: ${
                        sessionAutoScroll
                          ? 'ON (pauses when you scroll up — click to turn OFF)'
                          : 'OFF (parked reading mode — click to follow new replies)'
                      }`}
                      aria-label="Toggle Session Auto-Scroll"
                    >
                      <Icon name="arrowDownToLine" size={12} />
                    </button>
                  )}
                  <button
                    type="button"
                    className={`subbar-util-btn ${pasteFlash ? 'active' : ''}`}
                    onClick={async () => {
                      try {
                        const text = await navigator.clipboard.readText();
                        if (text) {
                          pasteToTerminal(text);
                          setPasteFlash(true);
                          setTimeout(() => setPasteFlash(false), 1400);
                        }
                      } catch (e) {
                        console.error('Paste failed', e);
                      }
                    }}
                    title="Bracketed Paste from Clipboard"
                  >
                    <Icon name={pasteFlash ? 'check' : 'clipboard'} />
                    <span>{pasteFlash ? 'PASTED!' : 'PASTE'}</span>
                  </button>
                  <button
                    type="button"
                    className={`subbar-util-btn ${isNativeScrollMode ? 'active' : ''}`}
                    onClick={() => {
                      if (isNativeScrollMode) closeNativeScrollMode();
                      else enterNativeScrollMode({ focusSearch: false });
                    }}
                    title="Full 2,000-Line Scroll / Copy & Multi-Page Search (Ctrl+F)"
                  >
                    <Icon name="copyText" />
                    <span>SCROLL/COPY</span>
                  </button>
                  <button
                    type="button"
                    className={`subbar-util-btn ${showTokenGrabber ? 'active' : ''}`}
                    onClick={() => setShowTokenGrabber(true)}
                    title="Extract URLs, File Paths, IPs & Git SHAs"
                  >
                    <Icon name="link" />
                    <span>GRAB</span>
                  </button>
                  {!isRawTmux && (
                    <button
                      type="button"
                      className={`subbar-util-btn ${showForensics ? 'active' : ''}`}
                      onClick={() => setShowForensics(true)}
                      title="Forensic Tool Inspector, SQLite FTS5 Search & Swarm Dispatcher"
                    >
                      <Icon name="microscope" />
                      <span className="subbar-lbl-collapse">FORENSICS</span>
                    </button>
                  )}
                  <button
                    type="button"
                    className={`subbar-util-btn ${showHistory ? 'active' : ''}`}
                    onClick={() => {
                      setShowHistory((prev) => {
                        const next = !prev;
                        if (next) closeNativeScrollMode();
                        return next;
                      });
                    }}
                    title="Project Session Notebook & Baton-Pass Reincarnations"
                  >
                    <Icon name="history" />
                    <span className="subbar-lbl-collapse">{isRawTmux ? 'FLEET HISTORY' : 'HISTORY'}</span>
                    {!isRawTmux && histCount > 0 && <span>({histCount})</span>}
                  </button>
                </div>
              </div>
            );
          })()}

          <div style={{ position: 'relative', flex: 1, minHeight: 0 }}>
            {!activeSession && !showHistory && (
              <div className="welcome-screen home-stage">
                <div className="ld-grid-backdrop" />
                <div className="ld-aurora-wash" />

                <div className="home-hero-badge">
                  <span className="pulse-led" />
                  <span>SOVEREIGN FLEET COCKPIT // 100% OPEN SOURCE</span>
                </div>

                <div style={{ position: 'relative', zIndex: 2 }}>
                  <h1 className="home-slogan">
                    Own your stack.
                    <br />
                    <span
                      className="home-slogan-grad"
                      data-scramble-manual="1"
                      onMouseEnter={homeSloganScramble.triggerScramble}
                      onMouseLeave={homeSloganScramble.resetScramble}
                    >
                      {homeSloganScramble.display}
                    </span>
                  </h1>
                  <p
                    style={{
                      maxWidth: '480px',
                      margin: '12px auto 0',
                      fontSize: '13.5px',
                      color: 'var(--text-secondary)',
                      lineHeight: 1.6,
                    }}
                  >
                    You are securely authenticated via 3FA &amp; E2EE, with no active workspace attached to the center viewport.
                  </p>
                </div>

                {shouldShowSafeBootRecoveryCard({
                  sessions,
                  fleet,
                  resurrectStatus,
                }) && (
                  <div
                    className="home-quick-card home-safe-boot-card ld-mask-glass"
                    style={{ borderColor: 'rgba(var(--accent-rgb), 0.45)' }}
                  >
                    <div
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                        gap: '8px',
                        flexWrap: 'wrap',
                      }}
                    >
                      <span
                        style={{
                          fontFamily: 'var(--font-mono)',
                          fontSize: '10px',
                          fontWeight: 700,
                          letterSpacing: '0.16em',
                          color: 'var(--accent)',
                        }}
                      >
                        SAFE BOOT RECOVERY // SAVED WORKSPACE READY
                      </span>
                      {resurrectStatus?.last_saved_at && (
                        <span style={{ fontFamily: 'var(--font-mono)', fontSize: '10.5px', color: 'var(--text-muted)' }}>
                          Saved {new Date(resurrectStatus.last_saved_at * 1000).toLocaleString()}
                        </span>
                      )}
                    </div>
                    <div style={{ fontSize: '12.5px', color: 'var(--text-secondary)', lineHeight: 1.55 }}>
                      Safe Mode started AIM-Connect without auto-launching your saved sessions so the web cockpit stays fast and responsive. Reopen everything at once, or pick individual sessions if one caused a crash.
                    </div>
                    <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', alignItems: 'center', paddingTop: '2px' }}>
                      <button
                        type="button"
                        className="neon-cta-btn"
                        disabled={resurrectBusy}
                        onClick={restoreTmuxWorkspace}
                      >
                        <Icon name="refresh" size={13} />
                        <span>
                          {resurrectBusy
                            ? 'RESTORING...'
                            : `RESTORE ALL (${resurrectStatus?.saved_session_count || 0})`}
                        </span>
                      </button>
                      <button
                        type="button"
                        className="subbar-util-btn"
                        style={{ height: '34px', padding: '0 13px' }}
                        disabled={resurrectBusy}
                        onClick={() => setIsSelectiveRestoreOpen(true)}
                      >
                        <span>SELECT SESSIONS...</span>
                      </button>
                    </div>
                  </div>
                )}

                <div className="home-quick-card ld-mask-glass">
                  <div
                    style={{
                      fontFamily: 'var(--font-mono)',
                      fontSize: '10px',
                      fontWeight: 700,
                      letterSpacing: '0.16em',
                      color: 'var(--accent)',
                    }}
                  >
                    QUICK LAUNCH // ATTACH WORKSPACE
                  </div>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: '7px' }}>
                    {sessions.length === 0 ? (
                      <span style={{ fontSize: '12px', color: 'var(--text-muted)', fontFamily: 'var(--font-mono)' }}>
                        No active tmux sessions yet — click + New in the Fleet rail to spawn one.
                      </span>
                    ) : (
                      sessions.slice(0, 6).map((sName) => {
                        const sColor = getAgentColor(sName);
                        return (
                          <button
                            key={sName}
                            type="button"
                            className="project-pill"
                            style={{
                              '--agent-color': sColor.hex,
                              '--agent-rgb': sColor.rgb,
                              cursor: 'pointer',
                              padding: '5px 12px',
                            }}
                            onClick={() => switchToSession(sName)}
                          >
                            <span className="project-pill-dot" />
                            {sName}
                          </button>
                        );
                      })
                    )}
                  </div>
                  <div
                    style={{
                      display: 'flex',
                      flexWrap: 'wrap',
                      gap: '8px',
                      paddingTop: '4px',
                    }}
                  >
                    <button
                      type="button"
                      className="subbar-util-btn"
                      style={{ height: '32px', padding: '0 12px' }}
                      onClick={() => setShowCommandPalette(true)}
                    >
                      <Icon name="search" size={13} />
                      <span>COMMAND PALETTE (⌘K)</span>
                    </button>
                    <button
                      type="button"
                      className="subbar-util-btn"
                      style={{ height: '32px', padding: '0 12px' }}
                      onClick={() => setShowHistory(true)}
                    >
                      <Icon name="history" size={13} />
                      <span>HISTORY VAULT</span>
                    </button>
                    <button
                      type="button"
                      className="subbar-util-btn"
                      style={{ height: '32px', padding: '0 12px' }}
                      onClick={openRepoLauncher}
                    >
                      <Icon name="plus" size={13} />
                      <span>+ NEW SESSION</span>
                    </button>
                  </div>
                  <div
                    style={{
                      fontSize: '12px',
                      color: 'var(--text-muted)',
                      display: 'flex',
                      justifyContent: 'space-between',
                      flexWrap: 'wrap',
                      gap: '8px',
                      paddingTop: '6px',
                      borderTop: '1px solid var(--border-hairline)',
                    }}
                  >
                    <span>
                      Press <span className="mono-kbd">⌘K</span> to search sessions, macros &amp; commands
                    </span>
                    <span>
                      Click <strong>+ New</strong> in the Fleet rail to spawn an isolated node
                    </span>
                  </div>
                </div>

                <div className="home-coffee-card">
                  <div style={{ fontSize: '12.5px', color: 'var(--text-secondary)', lineHeight: 1.6, maxWidth: '460px' }}>
                    A.I.M. Connect is proudly <strong>100% ad-free and open-source</strong>. If this tool helps you take back control, consider buying me a coffee to keep the servers humming.
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '12px', flexWrap: 'wrap', justifyContent: 'center', marginTop: '2px' }}>
                    <a
                      href="https://buymeacoffee.com/brianv1981"
                      target="_blank"
                      rel="noreferrer"
                      className="coffee-cta-btn"
                    >
                      <Icon name="coffee" />
                      <span>BUY ME A COFFEE</span>
                    </a>
                    <a
                      href="https://github.com/BrianV1981/aim-connect"
                      target="_blank"
                      rel="noreferrer"
                      className="subbar-util-btn"
                      style={{ height: '36px', padding: '0 12px', textDecoration: 'none' }}
                    >
                      [ GITHUB ]
                    </a>
                    <a
                      href="https://github.com/BrianV1981/aim-ecosystem"
                      target="_blank"
                      rel="noreferrer"
                      className="subbar-util-btn"
                      style={{ height: '36px', padding: '0 12px', textDecoration: 'none' }}
                    >
                      [ A.I.M. ECOSYSTEM ]
                    </a>
                  </div>
                </div>
              </div>
            )}

            {(() => {
              const activeFleetItem = fleet.find((f) => f.session_name === activeSession);
              const isRawTmux =
                Boolean(activeSession) &&
                activeFleetItem &&
                (activeFleetItem.vessel === 'service' ||
                  (activeFleetItem.vessel === 'shell' && !activeFleetItem.tokens_used));
              const showLiveChat =
                Boolean(activeSession) &&
                !isRawTmux &&
                agentStageMode === 'chat' &&
                !showHistory &&
                !isNativeScrollMode;
              const showTmuxGrid =
                Boolean(activeSession) &&
                Boolean(isRawTmux) &&
                tmuxStageMode === 'grid' &&
                !showHistory &&
                !isNativeScrollMode;
              const hideXterm = showHistory || showLiveChat || showTmuxGrid;

              return (
                <>
                  <div
                    className="terminal-stage-pad"
                    style={{
                      pointerEvents: isNativeScrollMode || hideXterm ? 'none' : 'auto',
                      visibility: hideXterm ? 'hidden' : 'visible',
                    }}
                  >
                    <div
                      className="terminal-container"
                      ref={terminalRef}
                    />
                  </div>
                  {!hideXterm &&
                    activeSession &&
                    !isNativeScrollMode &&
                    shouldShowRawTermHopBottom({
                      xtermScrolledUp,
                      serverInCopyMode: Boolean(activeFleetItem?.in_copy_mode),
                      optimisticCopyMode: rawTermCopyModeOptimistic,
                      exitedAgoMs: rawTermExitedAtRef.current
                        ? Date.now() - rawTermExitedAtRef.current
                        : Infinity,
                    }) && (
                      <button
                        type="button"
                        className="hop-bottom-fab"
                        onClick={() => exitRawTermCopyMode(activeSession)}
                        title="Exit scrollback (copy-mode) & jump to live terminal bottom"
                        aria-label="Hop to bottom of terminal"
                      >
                        <Icon name="arrowDown" size={14} />
                      </button>
                    )}
                  {showLiveChat && (
                    <LiveTranscriptStage
                      activeSession={activeSession}
                      fleetItem={activeFleetItem}
                      operatorStyle={operatorStyle}
                      operatorSide={operatorSide}
                      termFontSize={termFontSize}
                      termTheme={termTheme}
                      autoScroll={sessionAutoScroll}
                      optimisticMessages={optimisticChatBySession[activeSession] || []}
                      resetMarker={chatResetBySession[activeSession] || null}
                      onSnapshotMeta={(sess, meta) => {
                        if (sess) liveTurnsMetaRef.current[sess] = meta;
                      }}
                      onResetResolved={(sess) => {
                        if (!sess) return;
                        setChatResetBySession((prev) => {
                          if (!prev[sess]) return prev;
                          const next = { ...prev };
                          delete next[sess];
                          return next;
                        });
                      }}
                      onReconcileOptimistic={reconcileOptimisticChat}
                      onOpenFileLink={handleOpenFileFromChat}
                      onDownloadAttachment={downloadShotFile}
                      onSpeakText={(txt) => speakSummaryText(txt)}
                      onSendRawCommand={sendCommand}
                      onInterruptSession={interruptActiveSession}
                      onPasteText={pasteToTerminal}
                      onGateActionSent={scheduleFastFleetRefresh}
                      onSwitchToTerminal={() => {
                        setAgentStageMode('pty');
                        setTimeout(() => {
                          try {
                            syncTerminalFitAndResize();
                            term.current?.scrollToBottom?.();
                          } catch {}
                        }, 60);
                      }}
                    />
                  )}
                  {showTmuxGrid && (
                    <TmuxServerStage
                      activeSession={activeSession}
                      termFontSize={termFontSize}
                      onSwitchToInteractiveTerm={() => {
                        setTmuxStageMode('pty');
                        setTimeout(() => {
                          syncTerminalFitAndResize();
                        }, 60);
                      }}
                    />
                  )}
                </>
              );
            })()}
            {showHistory && (
              <HistoryVault
                activeSession={activeSession}
                fleet={fleet}
                operatorStyle={operatorStyle}
                operatorSide={operatorSide}
                onHistoryCountsChange={setHistoryCounts}
                onOpenFileLink={handleOpenFileFromChat}
                onInjectToAgent={(text) => {
                  setShowHistory(false);
                  pasteToTerminal(text);
                }}
                onClose={() => setShowHistory(false)}
              />
            )}
            {isNativeScrollMode && !showHistory && (
              <ScrollbackOverlay
                scrollbackContent={scrollbackContent}
                rawScrollback={rawScrollback}
                isSelectMode={isSelectMode}
                focusSearch={scrollFocusSearch}
                onToggleSelectMode={toggleScrollbackSelectMode}
                onRefresh={() => enterNativeScrollMode({ focusSearch: false })}
                onClose={closeNativeScrollMode}
              />
            )}
          </div>

          {activeSession && (() => {
            const isControlKeyMacro = (m) =>
              m.id.startsWith('pre-') || m.id === '1';
            const pinnedKeys = macroLibrary.filter((m) => m.isPinned && isControlKeyMacro(m));
            const pinnedCmds = macroLibrary.filter((m) => m.isPinned && !isControlKeyMacro(m));
            const curStaged = stagedAttachments[activeSession] || [];

            return (
              <div className="ld-composer-shell">
                {showBoltPopover && (
                  <div className="quick-actions-popover" onClick={(e) => e.stopPropagation()}>
                    <div
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                        paddingBottom: '6px',
                        borderBottom: '1px solid var(--border-hairline)',
                      }}
                    >
                      <span
                        style={{
                          fontFamily: 'var(--font-mono)',
                          fontSize: '10px',
                          fontWeight: 700,
                          letterSpacing: '0.14em',
                          color: 'var(--accent)',
                        }}
                      >
                        MACROS &amp; CONTROL KEYS
                      </span>
                      <button
                        type="button"
                        className={`subbar-util-btn ${showKeybar ? 'active' : ''}`}
                        onClick={() => {
                          setShowKeybar((prev) => {
                            const next = !prev;
                            localStorage.setItem('aim-show-keybar', String(next));
                            setTimeout(() => {
                              try {
                                fitAddon.current?.fit();
                              } catch {}
                            }, 50);
                            return next;
                          });
                        }}
                      >
                        <Icon name="keyboard" size={12} />
                        <span>KEYBAR: {showKeybar ? 'ON' : 'OFF'}</span>
                      </button>
                    </div>

                    {pinnedKeys.length > 0 && (
                      <>
                        <div
                          style={{
                            fontFamily: 'var(--font-mono)',
                            fontSize: '9.5px',
                            color: 'var(--text-muted)',
                            letterSpacing: '0.1em',
                            marginTop: '2px',
                          }}
                        >
                          TERMINAL CONTROL PAD ({pinnedKeys.length})
                        </div>
                        <div className="ctrl-key-grid">
                          {pinnedKeys.map((k) => (
                            <button
                              key={k.id}
                              type="button"
                              className="ctrl-mini-key"
                              onClick={() => {
                                sendCommand(k.cmd);
                                setShowBoltPopover(false);
                              }}
                              title={k.voiceTrigger ? `${k.label} · mic: "${k.voiceTrigger}"` : k.label}
                            >
                              {k.label}
                            </button>
                          ))}
                        </div>
                      </>
                    )}

                    {pinnedCmds.length > 0 && (
                      <>
                        <div
                          style={{
                            fontFamily: 'var(--font-mono)',
                            fontSize: '9.5px',
                            color: 'var(--text-muted)',
                            letterSpacing: '0.1em',
                            marginTop: '4px',
                          }}
                        >
                          PINNED COMMANDS &amp; SKILLS ({pinnedCmds.length})
                        </div>
                        <div style={{ display: 'flex', flexDirection: 'column', gap: '3px' }}>
                          {pinnedCmds.map((m) => (
                            <button
                              key={m.id}
                              type="button"
                              className="bolt-cmd-item"
                              onClick={() => {
                                sendCommand(m.cmd);
                                setShowBoltPopover(false);
                              }}
                            >
                              <span>
                                {m.isServer ? '☁ ' : ''}
                                {m.label}
                              </span>
                              <span className="mono-kbd">
                                {String(m.cmd || '').replace(/\r/g, '\\r')}
                              </span>
                            </button>
                          ))}
                        </div>
                      </>
                    )}

                    <button
                      type="button"
                      className="macro-manage-footer-btn"
                      onClick={() => {
                        setShowBoltPopover(false);
                        setMacroReturnToVoice(false);
                        setShowMacroLibrary(true);
                      }}
                    >
                      <Icon name="settings" size={13} />
                      <span>MACRO STUDIO // CREATE, EDIT &amp; SYNC ({macroLibrary.length})</span>
                    </button>
                  </div>
                )}

                {showKeybar && !showKeyboard && (
                  <div className="commander-toolbar composer-keybar">
                    <div className="macro-group">
                      {macroLibrary
                        .filter((m) => m.isPinned)
                        .map((macro) => (
                          <button
                            key={macro.id}
                            type="button"
                            className="macro-btn action"
                            onClick={() => sendCommand(macro.cmd)}
                            onContextMenu={(e) => {
                              e.preventDefault();
                              toggleMacroPin(macro.id);
                            }}
                          >
                            {macro.isServer ? '☁ ' : ''}
                            {macro.label}
                          </button>
                        ))}
                      <button
                        type="button"
                        className="macro-btn action add-macro"
                        onClick={() => {
                          setMacroReturnToVoice(false);
                          setShowMacroLibrary(true);
                        }}
                        title="Open Macro Studio"
                      >
                        <Icon name="settings" size={13} />
                      </button>
                    </div>
                  </div>
                )}

                {curStaged.length > 0 && (
                  <div className="staged-attachments-row">
                    {curStaged.map((att) => {
                      const isFileRef = att.kind === 'file' || att.kind === 'folder';
                      return (
                      <span key={att.id} className="staged-shot-chip" title={att.path}>
                        <span style={{ color: 'var(--accent)', display: 'inline-flex' }}>
                          <Icon name={att.isDir ? 'folder' : isFileRef ? 'file' : 'camera'} size={12} />
                        </span>
                        <button
                          type="button"
                          className="shot-link-btn"
                          onClick={() => handleOpenFileFromChat(att.path)}
                          title={`Preview ${att.filename} in Files`}
                        >
                          {isFileRef ? `@${att.filename}` : att.filename}
                        </button>
                        {att.annotated && (
                          <span className="mono-kbd" style={{ fontSize: '8.5px', color: 'var(--accent)' }}>
                            MARKED
                          </span>
                        )}
                        {att.dims && <span style={{ color: 'var(--text-muted)' }}>{att.dims}</span>}
                        {!isFileRef && (
                          <button
                            type="button"
                            className="shot-chip-icon-btn"
                            onClick={() => setEditingShot({ sessionKey: activeSession, attachment: att })}
                            title="Open Visual Markup Studio (drop ① ② ③ pins, circles, or arrows)"
                            aria-label={`Annotate ${att.filename}`}
                          >
                            <Icon name="edit" size={11} />
                          </button>
                        )}
                        {!att.isDir && (
                          <button
                            type="button"
                            className="shot-chip-icon-btn"
                            onClick={() => downloadShotFile(att)}
                            title={`Download ${att.filename}`}
                            aria-label={`Download ${att.filename}`}
                          >
                            <Icon name="downloadSm" size={11} />
                          </button>
                        )}
                        <button
                          type="button"
                          className="ghost-btn"
                          style={{ height: '18px', padding: '0 4px' }}
                          onClick={() => removeStagedAttachment(activeSession, att.id)}
                          title="Remove attached file"
                        >
                          ×
                        </button>
                      </span>
                      );
                    })}
                  </div>
                )}

                {slashDropdownItems.length > 0 && (
                  <div className="slash-autocomplete-popover" role="listbox" aria-label="Slash commands and skills">
                    <div className="slash-autocomplete-hdr">
                      <span>SLASH COMMANDS &amp; SKILLS</span>
                      <span style={{ color: 'var(--text-muted)' }}>↑↓ · Enter / Tab to insert · Enter again to run</span>
                    </div>
                    <div className="slash-autocomplete-list">
                      {slashDropdownItems.map((item, idx) => (
                        <button
                          key={item.cmd}
                          type="button"
                          role="option"
                          aria-selected={idx === slashActiveIdx}
                          className={`slash-autocomplete-item ${idx === slashActiveIdx ? 'active' : ''}`}
                          onMouseDown={(e) => {
                            e.preventDefault();
                            applySlashCommandChoice(item);
                          }}
                          onMouseEnter={() => setSlashActiveIdx(idx)}
                        >
                          <div className="slash-item-top">
                            <span className="slash-item-cmd">{item.cmd}</span>
                            <span className={`slash-item-badge ${item.kind === 'skill' ? 'is-skill' : ''}`}>
                              {item.kind === 'skill' ? 'SKILL' : (item.source || 'CLI').toUpperCase()}
                            </span>
                          </div>
                          {item.description && (
                            <div className="slash-item-desc">{item.description}</div>
                          )}
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                <form className="ld-composer-row" onSubmit={handleComposerSubmit}>
                  <button
                    type="button"
                    className={`ld-bolt-btn ${showBoltPopover ? 'active' : ''}`}
                    onClick={() => setShowBoltPopover((prev) => !prev)}
                    title="Terminal Control Pad, Pinned Macros & Macro Studio"
                  >
                    <Icon name="zap" size={15} />
                  </button>
                  <div
                    className={`ld-input-box ${isListening ? 'is-listening' : ''} ${
                      isResizingComposer ? 'is-resizing' : ''
                    }`}
                  >
                    <div
                      className="composer-resize-handle"
                      role="separator"
                      aria-orientation="horizontal"
                      aria-label="Drag top-right corner to resize prompt box"
                      title="Drag up/down to resize · Double-click to reset"
                      onPointerDown={handleComposerResizePointerDown}
                      onDoubleClick={handleComposerResizeReset}
                    />
                    <textarea
                      ref={composerInputRef}
                      rows={1}
                      inputMode={showKeyboard ? 'none' : undefined}
                      className="ld-prompt-field"
                      style={
                        composerCustomHeight !== null
                          ? { height: `${composerCustomHeight}px` }
                          : undefined
                      }
                      placeholder={
                        isListening
                          ? `Listening on mic — speak directive for ${activeSession}...`
                          : `Transmit directive to ${activeSession}... (Enter send · Shift+Enter newline · / commands · Ctrl+V image)`
                      }
                      value={composerText}
                      onChange={(e) => {
                        setSlashDismissed(false);
                        setSlashActiveIdx(0);
                        setComposerText(e.target.value);
                      }}
                      onKeyDown={handleComposerKeyDown}
                      onPaste={handleComposerPaste}
                      autoComplete="off"
                    />
                    {isListening && voiceInterimText && (
                      <div
                        className="composer-interim-preview"
                        aria-live="polite"
                        style={{
                          fontFamily: 'var(--font-mono)',
                          fontSize: '11px',
                          color: 'var(--accent)',
                          padding: '2px 8px',
                          opacity: 0.85,
                        }}
                      >
                        🎙 {voiceInterimText}
                      </div>
                    )}
                    <div className="composer-actions-group" data-actions-layout={composerActionsLayout}>
                      <button
                        type="button"
                        className={`composer-icon-btn composer-mic-btn ${isListening ? 'mic-on' : ''}`}
                        onClick={startDictation}
                        title={isListening ? 'Stop Voice Dictation' : 'Start Voice Dictation'}
                      >
                        <Icon name={isListening ? 'mic' : 'micOff'} size={14} />
                      </button>
                      <button
                        type="button"
                        className={`composer-icon-btn composer-speak-btn ${isSpeaking || voiceAutoRead ? 'speak-on' : ''}`}
                        onClick={handleSpeakSummary}
                        title="Speak latest 🔊 agent summary"
                      >
                        <Icon name={isSpeaking ? 'volumeOff' : 'volume'} size={14} />
                      </button>
                      {(() => {
                        const activeFleet = fleet.find((f) => f.session_name === activeSession);
                        const pendingOpt = (optimisticChatBySession[activeSession] || []).length;
                        const hasDraft = Boolean(composerText.trim()) || curStaged.length > 0;
                        const showStopBtn =
                          !hasDraft &&
                          agentStageMode === 'chat' &&
                          isSessionInterruptible({
                            status: activeFleet?.status,
                            pendingOptimisticCount: pendingOpt,
                          });
                        if (showStopBtn) {
                          return (
                            <button
                              type="button"
                              className={`ld-send-btn is-stop ${interruptFlash ? 'sent' : ''}`}
                              onClick={() => interruptActiveSession()}
                              title={interruptFlash ? 'Interrupt sent (Esc)' : 'Stop / Cancel active turn (Esc)'}
                              aria-label="Stop active turn (Esc)"
                            >
                              <Icon name={interruptFlash ? 'check' : 'stopSign'} size={14} />
                            </button>
                          );
                        }
                        return (
                          <button type="submit" className="ld-send-btn" title="Send Directive (Enter)">
                            <Icon name="send" size={14} />
                          </button>
                        );
                      })()}
                    </div>
                  </div>
                </form>
              </div>
            );
          })()}
        </div>

        {effectiveSplitMode && (showFiles || showBrowser) && (
          <div
            className={`split-pane-resizer ${isDraggingSplit ? 'dragging' : ''}`}
            role="separator"
            aria-orientation="vertical"
            aria-label="Drag vertical divider to resize split panel"
            title="Drag to resize panel · Double-click to reset"
            onPointerDown={handleSplitDividerPointerDown}
            onDoubleClick={handleSplitDividerDoubleClick}
          >
            <span className="split-pane-resizer-grip" />
          </div>
        )}

        <FileExplorer
          isOpen={showFiles}
          activeSession={activeSession}
          activeOsMode={activeFleetOsMode}
          splitMode={effectiveSplitMode}
          uiTheme={theme}
          treeSide={filesTreeSide}
          onToggleTreeSide={() => {
            setFilesTreeSide((prev) => {
              const next = prev === 'right' ? 'left' : 'right';
              localStorage.setItem('aim-files-tree-side', next);
              return next;
            });
          }}
          hideDotfiles={filesHideDotfiles}
          onToggleHideDotfiles={() => {
            setFilesHideDotfiles((prev) => {
              const next = !prev;
              localStorage.setItem('aim-files-hide-dotfiles', JSON.stringify(next));
              return next;
            });
          }}
          docsSingleTabMode={docsSingleTabMode}
          onToggleDocsSingleTabMode={() => {
            setDocsSingleTabMode((prev) => {
              const next = !prev;
              localStorage.setItem('aim-docs-single-tab', String(next));
              return next;
            });
          }}
          editorFontSize={editorFontSize}
          editorWordWrap={editorWordWrap}
          requestedFile={requestedExplorerFile}
          selectMode={fileSelectMode}
          onToggleSelectMode={() => setFileSelectMode((prev) => !prev)}
          onToggleSplitMode={() => {
            const nextSplit = !splitMode;
            setSplitMode(nextSplit);
            persistSessionLayout(activeSessionRef.current, { pane: 'files', splitMode: nextSplit });
            setTimeout(() => {
              try {
                fitAddon.current?.fit();
              } catch {}
            }, 80);
          }}
          onClose={() => {
            setShowFiles(false);
            setFileSelectMode(false);
            persistSessionLayout(activeSessionRef.current, { pane: 'terminal' });
            setTimeout(() => {
              try {
                fitAddon.current?.fit();
              } catch {}
            }, 80);
          }}
          editorRef={editorRef}
          savedFilesState={activeSession ? sessionLayoutMapRef.current[activeSession]?.files || null : null}
          onFilesStateChange={handleFilesStateChange}
          onOpenInBrowser={handleOpenUrlInBrowser}
          onAttachToComposer={attachToActiveComposer}
        />

        <BrowserPane
          isOpen={showBrowser}
          splitMode={effectiveSplitMode}
          apiToken={apiToken}
          activeSession={activeSession}
          preferredTargetId={preferredBrowserTargetId}
          fleet={fleet}
          requestedUrl={requestedBrowserTarget}
          onOpenFileInExplorer={handleOpenFileFromChat}
          onAttachToComposer={attachToActiveComposer}
          onSendSessionCommand={sendSessionCommand}
          onActiveTargetChange={handleBrowserTargetChange}
          onToggleSplitMode={() => {
            const nextSplit = !splitMode;
            setSplitMode(nextSplit);
            persistSessionLayout(activeSessionRef.current, { pane: 'browser', splitMode: nextSplit });
            setTimeout(() => {
              try {
                fitAddon.current?.fit();
              } catch {}
            }, 80);
          }}
          onClose={() => {
            setShowBrowser(false);
            persistSessionLayout(activeSessionRef.current, { pane: 'terminal' });
            setTimeout(() => {
              try {
                fitAddon.current?.fit();
              } catch {}
            }, 80);
          }}
        />
      </div>

      {/* Frosted Mobile Bottom Dock (<768px 1-Tap Full-View Browser, Files, Voice & Settings — #258, #280) */}
      <nav className="ld-mobile-dock" aria-label="Mobile Navigation Dock">
        <button
          type="button"
          className={`m-dock-tab ${showFleetSidebar ? 'active' : ''}`}
          onClick={toggleFleetSidebar}
          style={{ position: 'relative' }}
        >
          <Icon name="cpu" size={15} />
          <span>FLEET</span>
          {unreadSessions.length > 0 && (
            <span className="fleet-header-unread-dot" title={`${unreadSessions.length} unread completed session(s)`}>
              {unreadSessions.length}
            </span>
          )}
        </button>
        <button
          type="button"
          className={`m-dock-tab ${!showBrowser && !showFiles && !showFleetSidebar ? 'active' : ''}`}
          onClick={() => {
            setShowFleetSidebar(false);
            selectWorkspaceTool('none');
          }}
        >
          <Icon name="terminal" size={15} />
          <span>TERMINAL</span>
        </button>
        <button
          type="button"
          className={`m-dock-tab ${showBrowser && !showFleetSidebar ? 'active' : ''}`}
          onClick={() => {
            setShowFleetSidebar(false);
            setShowBrowser(true);
            setShowFiles(false);
            persistSessionLayout(activeSessionRef.current, { pane: 'browser' });
          }}
        >
          <Icon name="globe" size={15} />
          <span>BROWSER</span>
        </button>
        <button
          type="button"
          className={`m-dock-tab ${showFiles && !showFleetSidebar ? 'active' : ''}`}
          onClick={() => {
            setShowFleetSidebar(false);
            setShowFiles(true);
            setShowBrowser(false);
            persistSessionLayout(activeSessionRef.current, { pane: 'files' });
          }}
        >
          <Icon name="files" size={15} />
          <span>FILES</span>
        </button>
        <button
          type="button"
          className={`m-dock-tab ${isListening ? 'active' : ''}`}
          onClick={startDictation}
        >
          <Icon name="mic" size={15} />
          <span>VOICE</span>
        </button>
        <button
          type="button"
          className={`m-dock-tab ${showSettings ? 'active' : ''}`}
          onClick={() => openSettingsModal('appearance')}
        >
          <Icon name="settings" size={15} />
          <span>SETTINGS</span>
        </button>
      </nav>

      {showKeyboard && (
        <div
          className="sovereign-keyboard-dock"
          data-kb-dock="true"
          style={{ display: 'flex', flexDirection: 'column', flexShrink: 0 }}
        >
          <div className="commander-toolbar" style={{ borderTop: '1px solid var(--border-hairline)', borderRadius: 0 }}>
            <div className="macro-group">
              {macroLibrary
                .filter((m) => m.isPinned)
                .map((macro) => (
                  <button
                    key={macro.id}
                    type="button"
                    className="macro-btn action"
                    onClick={() => sendCommand(macro.cmd)}
                    onContextMenu={(e) => {
                      e.preventDefault();
                      toggleMacroPin(macro.id);
                    }}
                  >
                    {macro.isServer ? '☁ ' : ''}
                    {macro.label}
                  </button>
                ))}
              <button
                type="button"
                className="macro-btn action add-macro"
                onClick={() => {
                  setMacroReturnToVoice(false);
                  setShowMacroLibrary(true);
                }}
              >
                <Icon name="settings" size={13} />
              </button>
            </div>
          </div>
          <Keyboard
            mode={keyboardMode}
            hideHandoffKey={isJoshuaVesselItem(fleet.find((f) => f.session_name === activeSession))}
            onChangeMode={(nextMode) => {
              setKeyboardMode(nextMode);
              localStorage.setItem('aim-kb-mode', nextMode);
            }}
            onClose={() => setShowKeyboard(false)}
            autoCaps={autoCaps}
            feedbackMode={keyboardFeedback}
            onKeyPress={(key) => {
              if (shouldRouteVirtualKeyToEditor(showFiles, editorRef.current)) {
                const editor = editorRef.current;
                if (key === '\x7f') {
                  editor.trigger('keyboard', 'deleteLeft');
                } else if (key === '\r') {
                  editor.trigger('keyboard', 'type', { text: '\n' });
                } else if (key === '\x1b[A') {
                  editor.trigger('keyboard', 'cursorUp');
                } else if (key === '\x1b[B') {
                  editor.trigger('keyboard', 'cursorDown');
                } else if (key === '\x1b[C') {
                  editor.trigger('keyboard', 'cursorRight');
                } else if (key === '\x1b[D') {
                  editor.trigger('keyboard', 'cursorLeft');
                } else if (!key.startsWith('\x1b')) {
                  editor.trigger('keyboard', 'type', { text: key });
                }
                editor.focus();
              } else if (composerInputRef.current && agentStageModeRef.current === 'chat') {
                const el = composerInputRef.current;
                const res = applyVirtualKeyToComposer(composerTextRef.current, key, {
                  selectionStart: el.selectionStart,
                  selectionEnd: el.selectionEnd,
                });
                if (res.action === 'submit') {
                  submitComposerPrompt();
                } else if (res.action === 'edit') {
                  composerTextRef.current = res.text;
                  setComposerText(res.text);
                  setSlashDismissed(false);
                  setSlashActiveIdx(0);
                  requestAnimationFrame(() => {
                    const inp = composerInputRef.current;
                    if (!inp) return;
                    inp.focus();
                    try {
                      inp.setSelectionRange(res.caret, res.caret);
                    } catch {}
                  });
                } else if (res.action === 'caret') {
                  el.focus();
                  try {
                    el.setSelectionRange(res.caret, res.caret);
                  } catch {}
                } else if (res.action === 'passthrough_pty') {
                  sendCommand(key);
                }
              } else {
                sendCommand(key);
              }
            }}
          />
        </div>
      )}

      {showMacroLibrary && (
        <MacroLibraryModal
          macroLibrary={macroLibrary}
          onToggleMacroPin={toggleMacroPin}
          onSaveMacro={saveMacro}
          onDeleteMacro={deleteMacro}
          onImportMacros={importMacros}
          onRunMacro={(cmdStr) => sendCommand(cmdStr)}
          returnToVoice={macroReturnToVoice}
          onBackToVoice={() => {
            setMacroReturnToVoice(false);
            setShowMacroLibrary(false);
            openSettingsModal('voice');
          }}
          onClose={() => {
            setMacroReturnToVoice(false);
            setShowMacroLibrary(false);
          }}
        />
      )}

      {showSettings && (
        <SettingsModal
          onClose={() => setShowSettings(false)}
          initialTab={settingsInitialTab}
          activeSession={activeSession}
          macroLibrary={macroLibrary}
          onOpenVoiceMacros={() => {
            setShowSettings(false);
            setMacroReturnToVoice(true);
            setShowMacroLibrary(true);
          }}
          deferredInstallPrompt={deferredInstallPrompt}
          onTriggerInstallApp={triggerInstallApp}
          onLogout={handleLogout}
          autoCaps={autoCaps}
          setAutoCaps={setAutoCaps}
          keyboardMode={keyboardMode}
          setKeyboardMode={setKeyboardMode}
          theme={theme}
          setTheme={setTheme}
          operatorStyle={operatorStyle}
          setOperatorStyle={setOperatorStyle}
          operatorSide={operatorSide}
          setOperatorSide={setOperatorSide}
          keyboardFeedback={keyboardFeedback}
          setKeyboardFeedback={setKeyboardFeedback}
          keyboardAutoHide={keyboardAutoHide}
          setKeyboardAutoHide={setKeyboardAutoHide}
          alertChime={alertChime}
          setAlertChime={setAlertChime}
          termFontSize={termFontSize}
          setTermFontSize={setTermFontSize}
          termTheme={termTheme}
          setTermTheme={setTermTheme}
          filesTreeSide={filesTreeSide}
          setFilesTreeSide={setFilesTreeSide}
          filesHideDotfiles={filesHideDotfiles}
          setFilesHideDotfiles={setFilesHideDotfiles}
          docsSingleTabMode={docsSingleTabMode}
          setDocsSingleTabMode={setDocsSingleTabMode}
          sessionAutoScroll={sessionAutoScroll}
          setSessionAutoScroll={setSessionAutoScroll}
          recentSessionsLimit={recentSessionsLimit}
          setRecentSessionsLimit={updateRecentSessionsLimit}
          sessionLayoutMode={sessionLayoutMode}
          setSessionLayoutMode={(nextMode) => {
            const norm = normalizeLayoutMode(nextMode);
            setSessionLayoutMode(norm);
            if (norm === 'per-session' && activeSessionRef.current) {
              persistSessionLayout(activeSessionRef.current, {
                pane: showBrowser ? 'browser' : showFiles ? 'files' : 'terminal',
                splitMode,
              });
            }
          }}
          editorFontSize={editorFontSize}
          setEditorFontSize={setEditorFontSize}
          editorWordWrap={editorWordWrap}
          setEditorWordWrap={setEditorWordWrap}
          agentStageMode={agentStageMode}
          setAgentStageMode={(m) => setAgentStageMode(m, { persistGlobal: true })}
          splitWidthPct={splitWidthPct}
          onSetSplitPreset={(pctVal) => {
            setSplitWidthPct(pctVal);
            localStorage.setItem('aim-split-pane-pct', String(pctVal));
            setTimeout(() => {
              try {
                fitAddon.current?.fit();
              } catch {}
            }, 60);
          }}
          voiceAutoRead={voiceAutoRead}
          setVoiceAutoRead={setVoiceAutoRead}
          ttsVoice={ttsVoice}
          setTtsVoice={setTtsVoice}
          onPreviewVoice={(v) =>
            speakSummaryText('All systems online. Neural voice synthesis verified.', v)
          }
          voiceContinuous={voiceContinuous}
          setVoiceContinuous={setVoiceContinuous}
          voiceAutoEnter={voiceAutoEnter}
          setVoiceAutoEnter={setVoiceAutoEnter}
          voiceAutoSend={voiceAutoSend}
          setVoiceAutoSend={setVoiceAutoSend}
          voiceAutoExecute={voiceAutoExecute}
          setVoiceAutoExecute={setVoiceAutoExecute}
          voiceAutoCapitalize={voiceAutoCapitalize}
          setVoiceAutoCapitalize={setVoiceAutoCapitalize}
          voiceSlashes={voiceSlashes}
          setVoiceSlashes={setVoiceSlashes}
          apiToken={apiTokenRef.current}
          e2eeSecret={e2eeSecret}
          setE2eeSecret={setE2eeSecret}
          tmuxSettings={tmuxBootSettings}
          onTmuxSettingsChange={setTmuxBootSettings}
          onSaveWorkspaceState={() => saveTmuxWorkspace(false)}
          onRestoreWorkspaceState={restoreTmuxWorkspace}
          onOpenSelectiveRestore={() => setIsSelectiveRestoreOpen(true)}
          onRefreshApp={handleHardRefreshApp}
          appUpdateAvailable={appUpdateAvailable}
          currentBuildId={currentBuildId}
          latestBuildId={latestBuildId}
          nodeInfo={nodeInfo}
          onNodeInfoUpdated={setNodeInfo}
          serverDirectory={serverDirectory}
          onSwitchServer={handleSwitchServer}
          onAddLocalServer={handleAddLocalServer}
          onRemoveLocalServer={handleRemoveLocalServer}
        />
      )}

      {workspaceToast && (
        <div
          role="status"
          style={{
            position: 'fixed',
            bottom: '18px',
            right: '18px',
            zIndex: 9600,
            padding: '9px 14px',
            borderRadius: '10px',
            background: 'rgba(5, 10, 14, 0.94)',
            border: '1px solid var(--accent)',
            color: 'var(--text-primary)',
            fontFamily: 'var(--font-mono)',
            fontSize: '11.5px',
            boxShadow: '0 10px 28px rgba(0, 0, 0, 0.55)',
            maxWidth: 'min(420px, 90vw)',
          }}
        >
          {workspaceToast}
        </div>
      )}

      <SpawnSessionModal
        isOpen={isSpawnModalOpen}
        initialTab={spawnModalTab}
        defaultTmuxSettings={tmuxBootSettings}
        onClose={() => setIsSpawnModalOpen(false)}
        onConfirm={confirmCreateSession}
        onSelectExistingSession={switchToSession}
      />

      <ResurrectSaveModal
        isOpen={Boolean(resurrectConfirmState)}
        warningMessage={resurrectConfirmState?.warningMessage}
        activeCount={resurrectConfirmState?.activeCount || 0}
        savedCount={resurrectConfirmState?.savedCount || 0}
        busy={resurrectBusy}
        onClose={() => setResurrectConfirmState(null)}
        onConfirmOverwrite={() => saveTmuxWorkspace(true)}
      />

      <SelectiveRestoreModal
        isOpen={isSelectiveRestoreOpen}
        busy={resurrectBusy}
        onClose={() => setIsSelectiveRestoreOpen(false)}
        onRestoreSelected={restoreSelectedTmuxSessions}
        onRestoreAll={restoreTmuxWorkspace}
      />

      <ShotMarkupModal
        isOpen={Boolean(editingShot?.attachment)}
        attachment={editingShot?.attachment || null}
        onSaveAnnotated={(updated) => {
          if (editingShot?.sessionKey) {
            updateStagedAttachment(editingShot.sessionKey, updated);
          }
        }}
        onDownload={downloadShotFile}
        onClose={() => setEditingShot(null)}
      />

      <DeleteSessionModal
        isOpen={isDeleteSessionModalOpen}
        onClose={() => {
          setIsDeleteSessionModalOpen(false);
          setSessionToDelete('');
        }}
        onConfirm={confirmKillSession}
        sessionName={sessionToDelete || activeSession}
      />

      <CommandPalette
        isOpen={showCommandPalette}
        onClose={() => setShowCommandPalette(false)}
        sessions={sessions}
        fleet={fleet}
        activeSession={activeSession}
        macroLibrary={macroLibrary}
        onSelectSession={switchToSession}
        onCreateSession={createSession}
        onOpenRepoLauncher={openRepoLauncher}
        onFastResumeSession={fastResumeSession}
        onSaveWorkspaceState={() => saveTmuxWorkspace(false)}
        onRestoreWorkspaceState={restoreTmuxWorkspace}
        onOpenSelectiveRestore={() => setIsSelectiveRestoreOpen(true)}
        resurrectGate={resurrectGate(resurrectStatus)}
        onKillSession={killSession}
        onSendSessionCommand={sendSessionCommand}
        onSendRawCommand={sendCommand}
        onOpenWorkspaceDoc={(sess, absPath) => {
          if (sess && sess !== activeSession) switchToSession(sess);
          handleOpenFileFromChat(absPath);
        }}
        onToggleFiles={() => selectWorkspaceTool('files')}
        onToggleBrowser={() => selectWorkspaceTool('browser')}
        onToggleFleetSidebar={toggleFleetSidebar}
        onOpenTokenGrabber={() => setShowTokenGrabber(true)}
        onOpenForensics={() => setShowForensics(true)}
        onOpenHistory={() => {
          closeNativeScrollMode();
          setShowHistory(true);
        }}
        onToggleChatMode={() =>
          setAgentStageMode(agentStageMode === 'chat' ? 'pty' : 'chat')
        }
        onEnterScrollMode={() => enterNativeScrollMode({ focusSearch: false })}
        onOpenSearch={() => enterNativeScrollMode({ focusSearch: true })}
        onToggleKeyboard={() => setShowKeyboard((prev) => !prev)}
        onToggleVoice={startDictation}
        onSpeakSummary={handleSpeakSummary}
        onToggleVoiceAutoRead={() => {
          setVoiceAutoRead((prev) => {
            const next = !prev;
            localStorage.setItem('aim-voice-autoread', JSON.stringify(next));
            return next;
          });
        }}
        onOpenSettings={() => openSettingsModal('appearance')}
        onOpenTmuxSettings={() => openSettingsModal('tmux')}
        onOpenIntegrations={() => openSettingsModal('integrations')}
        onRefreshApp={handleHardRefreshApp}
        appUpdateAvailable={appUpdateAvailable}
        serverDirectory={serverDirectory}
        onSwitchServer={handleSwitchServer}
        onSetUiTheme={setTheme}
        onSetTermTheme={(newTheme) => {
          setTermTheme(newTheme);
          localStorage.setItem('aim-term-theme', newTheme);
        }}
        onChangeFontSize={(delta) => {
          setTermFontSize((prev) => {
            const next = Math.max(10, Math.min(24, prev + delta));
            localStorage.setItem('aim-term-fontsize', String(next));
            return next;
          });
        }}
      />

      <TokenGrabberModal
        isOpen={showTokenGrabber}
        onClose={() => setShowTokenGrabber(false)}
        activeSession={activeSession}
      />

      <ForensicsModal
        isOpen={showForensics}
        onClose={() => setShowForensics(false)}
        activeSession={activeSession}
        sessions={sessions}
        onSendSessionCommand={sendSessionCommand}
      />
    </div>
  );
}

export default App;
