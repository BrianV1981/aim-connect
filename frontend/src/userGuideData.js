// AIM-Connect Enterprise User Guide — Structured Knowledge Base & Search Engine (#420)

export function resolveGuideAssetUrl(rawSrc, baseUrl) {
  const clean = String(rawSrc || '').trim().replace(/^\.?\//, '');
  if (!clean) return '';
  if (/^(https?:|data:|blob:)/i.test(rawSrc)) return rawSrc;
  const resolvedBase =
    baseUrl !== undefined
      ? String(baseUrl || '/')
      : (typeof import.meta !== 'undefined' && import.meta.env && import.meta.env.BASE_URL) || '/';
  const normalizedBase = resolvedBase.endsWith('/') ? resolvedBase : `${resolvedBase}/`;
  return `${normalizedBase}${clean}`;
}

export const GUIDE_CATEGORIES = [
  { id: 'all', label: 'All Chapters' },
  { id: 'workspace', label: 'Cockpit & Fleet' },
  { id: 'chat', label: 'Chat & Terminal' },
  { id: 'files', label: 'Files & Image Editor' },
  { id: 'browser', label: 'Co-Pilot Browser' },
  { id: 'voice', label: 'Voice & Macros' },
  { id: 'admin', label: 'Security & Ops' },
];

export const USER_GUIDE_SHORTCUTS = [
  { keys: 'Ctrl + K / Cmd + K', scope: 'Global', action: 'Open Command Palette (jump to sessions, files, macros, or settings)' },
  { keys: 'Enter', scope: 'Chat Composer', action: 'Submit prompt & attached @files / screenshots (auto-confirms @ autocomplete & exits tmux copy-mode)' },
  { keys: 'Shift + Enter', scope: 'Chat Composer', action: 'Insert a newline without sending' },
  { keys: 'Escape', scope: 'Chat View', action: 'Interrupt / cancel active agent turn (sends Esc or Ctrl+C per harness) or dismiss slash menu' },
  { keys: 'Ctrl + V', scope: 'Chat Composer / Co-Pilot', action: 'Paste clipboard screenshot into Chat Composer or paste text directly into Co-Pilot Browser' },
  { keys: 'Middle-Click Tab', scope: 'Files & Browser', action: 'Close unpinned tabs instantly (ignored on pinned File Explorer tabs)' },
  { keys: 'Ctrl + Z / Ctrl + Y', scope: 'Inline Image Editor', action: 'Undo / Redo drawing strokes and Erase-all actions' },
  { keys: 'Ctrl + Wheel', scope: 'Inline Image Editor', action: 'Zoom in / out smoothly on the image canvas' },
  { keys: 'Shift + Right-Click', scope: 'Co-Pilot Browser', action: 'Pass native right-click directly through to the remote webpage' },
  { keys: 'Ctrl + Click Doc Chip', scope: 'File Explorer Docs', action: 'Open a Brain/Docs markdown chip in a separate tab instead of reusing Docs Reader' },
];

export const USER_GUIDE_SECTIONS = [
  {
    id: 'cockpit-overview',
    number: '01',
    category: 'workspace',
    title: 'Cockpit Overview & Navigation',
    subtitle: 'Header telemetry, Multi-Server Switcher, Split-Pane layout, and Command Palette',
    badge: 'START HERE',
    summary:
      'AIM-Connect unifies your local and cloud AI coding agents, a split-pane code & media explorer, an inline image markup editor, and a shared Co-Pilot Chromium browser into a single responsive web cockpit.',
    screenshot: {
      src: 'guide/guide-cockpit-overview.png',
      alt: 'AIM-Connect full desktop split-pane cockpit',
      caption: 'Full desktop workspace: Fleet Sidebar (left), active Chat View / Terminal stage (center), and Split-Pane File Explorer with pinned tab (right).',
      callouts: [
        'Top Header: Server Switcher, active session pill, unread NEW counter, Command Palette (Ctrl+K), and pane toggles.',
        'Semantic Status LED: Solid emerald green indicates an active WebSocket connection across every theme.',
        'Per-Session Layout Memory: Every node remembers its own open pane (Terminal, Files, or Browser), split state, open/pinned tabs, and CHAT VIEW vs. RAW TERM mode.',
      ],
    },
    controls: [
      { control: 'Server Switcher Pill', location: 'Top-Left Header', behavior: 'Switch between paired Mode A (Home Workstation) and Mode B (Cloud Gateway) nodes.' },
      { control: 'NEW // N Pill', location: 'Top Header', behavior: 'Shows count of sessions with unread replies since you last focused them; click to jump directly.' },
      { control: 'Search / Ctrl+K', location: 'Top-Right Header', behavior: 'Opens Command Palette to jump between sessions, files, macros, and settings without leaving the keyboard.' },
      { control: 'FILES / BROWSER / TERMINAL', location: 'Top-Right Header', behavior: 'Toggle Split-Pane File Explorer, Co-Pilot Browser, or full-width Terminal/Chat View.' },
      { control: 'Settings Gear', location: 'Top-Right Header', behavior: 'Opens System Settings & Vault (Appearance, TMUX & Boot, Keyboard, Voice/TTS, Security & 3FA, and this User Guide).' },
    ],
    workflows: [
      'Press Ctrl+K (or Cmd+K on macOS) anywhere to jump to a session, run a macro, or open a workspace file.',
      'Click FILES or BROWSER in the top bar to open a side-by-side split pane alongside your active agent.',
      'Switch between sessions freely—AIM-Connect automatically restores each node’s exact pane layout and CHAT VIEW / RAW TERM preference.',
    ],
    tips: [
      'In Settings → Appearance & App, you can choose between Per-Session Layout Memory (default) and Global Layout Mode.',
      'Install AIM-Connect as a Progressive Web App (PWA) for a frameless desktop/mobile app window with native shortcuts.',
    ],
    keywords: ['header', 'layout', 'split pane', 'server switcher', 'connected', 'led', 'green', 'pwa', 'theme', 'navigation', 'overview'],
  },
  {
    id: 'fleet-sidebar',
    number: '02',
    category: 'workspace',
    title: 'Fleet Sidebar & Session Lifecycle',
    subtitle: 'Live agent telemetry, unread badges, filters, Git Repo launcher, and tmux-resurrect',
    badge: 'FLEET',
    summary:
      'The Fleet Sidebar monitors every running tmux session and CLI agent (Antigravity, Claude Code, Codex, OpenCode, Grok, Gemini, and background daemons) with live thinking state, context-window meters, and one-click session management.',
    screenshot: {
      src: 'guide/guide-fleet-sidebar.png',
      alt: 'AIM-Connect Fleet Sidebar with status filters, context bars, and resurrect controls',
      caption: 'Fleet Sidebar showing filter pills, active model/effort badges, context usage meters, unread indicators, and bottom SAVE STATE / RESTORE controls.',
      callouts: [
        'Filter Pills: Quickly slice by ALL, THINKING, NEW (unread), RECENT, TMUX (daemons), or CTX ≥30% (high context).',
        'Model & Context Telemetry: Displays exact CLI harness, active model/effort badge, and context fill bar (with 512K Cliff warning).',
        'SAVE STATE / RESTORE: Captures exact pane session IDs and restores sessions safely after reboot.',
      ],
    },
    controls: [
      { control: 'Filter Box & Pills', location: 'Sidebar Top', behavior: 'Filter nodes by name, git branch, harness, model, or live state (ALL, THINKING, NEW, RECENT, TMUX, CTX ≥30%).' },
      { control: 'REPOS', location: 'Sidebar Header', behavior: 'Quick-launch or jump directly to any discovered Git repository in your configured search paths.' },
      { control: '+ NEW', location: 'Sidebar Header', behavior: 'Spawn a new tmux session with your chosen CLI harness, working directory, and optional permission flags.' },
      { control: '⋮ Session Menu', location: 'Session Card Right', behavior: 'Rename a session (migrating layout & tab state automatically) or terminate/delete it cleanly.' },
      { control: '/wiki & /handoff', location: 'Agent Card Footer', behavior: 'One-click shortcuts to inject /aim-memory-wiki or /aim-handoff safely via bracketed paste.' },
      { control: 'SAVE STATE / RESTORE', location: 'Sidebar Bottom', behavior: 'Save or selectively restore your tmux workspace and exact agent conversation IDs (with Empty-Save Guardrail).' },
    ],
    workflows: [
      'Click + NEW to spin up a new agent session; pick a Git repo directory, session name, and harness.',
      'When a session card glows with a NEW badge, click it to read the latest reply—the unread indicator clears automatically on view.',
      'Click SAVE STATE before host maintenance (an automatic guarded 15-minute systemd timer also snapshots your fleet silently without interrupting active panes).',
    ],
    tips: [
      'Background tray tasks (e.g., long-running builds) appear cleanly on their own chip without falsely marking the agent as THINKING.',
      'Use CTX ≥30% to spot sessions approaching context limits so you can run /handoff proactively.',
    ],
    keywords: ['sidebar', 'fleet', 'sessions', 'thinking', 'unread', 'new', 'context', 'cliff', 'model', 'badge', 'repos', 'spawn', 'rename', 'delete', 'resurrect', 'save state', 'restore'],
  },
  {
    id: 'chat-and-terminal',
    number: '03',
    category: 'chat',
    title: 'Chat View, Raw Terminal & Composer',
    subtitle: 'Structured Markdown turns, Prompt Cards, /rewind picker, attachments, and instant interrupt',
    badge: 'CORE',
    summary:
      'Every agent session supports two synchronized views: CHAT VIEW renders structured live transcripts, tool calls, spoken summaries, and interactive gate cards, while RAW TERM exposes the direct xterm.js PTY stream.',
    screenshot: {
      src: 'guide/guide-chat-view.png',
      alt: 'AIM-Connect Chat View transcript and Composer stage',
      caption: 'Chat View showing operator prompts, collapsible tool call summaries, rendered Markdown replies, spoken summary (🔊) cards, and the multi-line Composer.',
      callouts: [
        'RAW TERM / CHAT VIEW Toggle: Switches views per session and remembers your choice for each node.',
        'Red Stop-Sign Button & Esc: Interrupts an active turn immediately using the harness-native key (Esc or Ctrl+C).',
        'Attachment Pipeline: Paste images (Ctrl+V), drag files from File Explorer, or click @CHAT; Chat View automatically exits tmux copy-mode and confirms @-mention autocomplete on Enter.',
      ],
    },
    controls: [
      { control: 'RAW TERM / CHAT VIEW', location: 'Stage Top Bar', behavior: 'Toggle between structured Chat View and live xterm.js PTY terminal (remembered per session).' },
      { control: 'PASTE', location: 'Stage Top Bar', behavior: 'Safely injects multi-line clipboard text via isolated tmux bracketed paste.' },
      { control: 'SCROLL/COPY', location: 'Stage Top Bar', behavior: 'Opens clean selectable HTML scrollback overlay for copying terminal output without xterm wrapping issues.' },
      { control: 'GRAB', location: 'Stage Top Bar', behavior: 'Opens the Token / Path Grabber modal to copy URLs, file paths, and hashes from recent output.' },
      { control: 'FORENSICS / HISTORY', location: 'Stage Top Bar', behavior: 'Search full-text SQLite FTS5 transcripts across sessions or browse past archived conversations.' },
      { control: 'Prompt Cards & /rewind', location: 'Inline in Chat View', behavior: 'Answer CLI approval gates, multi-choice questions, or interactive /rewind checkpoints with one click.' },
      { control: 'Stop-Sign Icon (Red)', location: 'Composer Right', behavior: 'Appears in place of Send while the agent is busy; cancels the active run cleanly.' },
    ],
    workflows: [
      'Type in the Chat Composer and press Enter to send (Shift+Enter for a newline). Type / to open slash-command autocomplete.',
      'Attach screenshots by pressing Ctrl+V directly inside the composer—click any staged thumbnail to annotate it before sending.',
      'Drag any file from the File Explorer tree straight onto the composer to attach an @file reference.',
    ],
    tips: [
      'Multi-reply turns display chronologically as separate engine blocks so consecutive agent replies and tool outputs never merge out of order.',
      'If a terminal pane was left scrolled up in tmux copy-mode, Chat View automatically exits copy-mode before submitting your prompt.',
    ],
    keywords: ['chat view', 'raw term', 'terminal', 'composer', 'prompt cards', 'rewind', 'stop', 'escape', 'interrupt', 'paste', 'attachments', 'screenshot', 'scroll', 'copy', 'grab'],
  },
  {
    id: 'file-explorer-pinned-tabs',
    number: '04',
    category: 'files',
    title: 'File Explorer, Pinned Tabs & Launchers',
    subtitle: 'Monaco IDE, Git Diffs, browser-style PIN TAB / UNPIN, PC Browser, Co-Pilot, Locate, and @Chat',
    badge: 'UPDATED',
    summary:
      'The split-pane File Explorer combines a full Monaco code editor, 2 MiB chunked Markdown preview, inline media players, Git diff viewer, automatic disk sync, and browser-style pinned tabs.',
    screenshot: {
      src: 'guide/guide-file-explorer-pinned.png',
      alt: 'AIM-Connect File Explorer with pinned tab, breadcrumb action bar, and rendered Markdown preview',
      caption: 'File Explorer showing a locked pinned tab (pin icon, left-aligned, close × hidden), the breadcrumb action toolbar, and rendered Markdown preview.',
      callouts: [
        'PIN TAB / UNPIN: Locks any open tab to the left of the strip, hides its close × button, blocks middle-click close, resists tab-cap eviction, and persists per session.',
        'PC BROWSER & CO-PILOT: Open any file or folder in your local PC browser or inside the built-in Co-Pilot Chromium split pane via a short-lived scoped ticket.',
        'LOCATE & @CHAT: Reveal files directly in your host OS file manager (WSL2 Explorer / xdg-open) or attach them as @file chips to Chat View.',
      ],
    },
    controls: [
      { control: 'PIN TAB / UNPIN', location: 'Breadcrumb Bar & Tab Right-Click', behavior: 'Lock any tab to the left of the strip with no × close button until explicitly unpinned.' },
      { control: 'PREVIEW / EDIT CODE', location: 'Breadcrumb Bar (Markdown)', behavior: 'Switch between rendered GitHub-style Markdown preview (up to 2 MiB chunked) and Monaco editor.' },
      { control: 'DIFF VS HEAD', location: 'Breadcrumb Bar (Code)', behavior: 'Compare the open file side-by-side against Git HEAD in Monaco DiffEditor.' },
      { control: 'PC BROWSER', location: 'Breadcrumb Bar & Context Menu', behavior: 'Opens the file or directory in a new tab of your local PC web browser using a scoped HMAC view ticket.' },
      { control: 'CO-PILOT', location: 'Breadcrumb Bar & Context Menu', behavior: 'Opens the file inside the built-in Co-Pilot Browser split pane (works in both Mode A and Mode B).' },
      { control: 'LOCATE', location: 'Breadcrumb Bar & Context Menu', behavior: 'Reveals the file in Windows Explorer (via wslpath) or Linux file manager and copies its path.' },
      { control: '@CHAT', location: 'Breadcrumb Bar & Context Menu', behavior: 'Stages the file as an @file chip directly in the active Chat Composer.' },
      { control: 'Right-Click Menu', location: 'Tree Items & Open Tabs', behavior: 'Pin/Unpin Tab, Open in Editor/PC Browser/Co-Pilot, Locate, Attach to Chat, Copy Path/URI, Rename, Duplicate, Delete.' },
    ],
    workflows: [
      'Click PIN TAB in the toolbar (or right-click a tab → Pin Tab) to lock key reference files like HANDOFF.md or README.md to the left of the strip.',
      'Click UNPIN in the toolbar (or right-click the pinned tab → Unpin Tab) whenever you want to unlock and close it.',
      'Open files stay synced with disk automatically every 2.5 seconds: clean tabs auto-reload when an agent edits them, while unsaved local edits surface a clear conflict banner.',
    ],
    tips: [
      'Middle-click any unpinned tab to close it immediately; pinned tabs safely ignore middle-click.',
      'In single-tab Docs mode, pinning the Docs Reader tab promotes that document into its own locked tab so subsequent Docs clicks never overwrite it.',
    ],
    keywords: ['files', 'file explorer', 'pin tab', 'unpin', 'tabs', 'markdown', 'monaco', 'diff', 'git', 'pc browser', 'co-pilot', 'locate', '@chat', 'drag', 'rename', 'duplicate', 'disk sync'],
  },
  {
    id: 'inline-image-editor',
    number: '05',
    category: 'files',
    title: 'Inline Image Markup Editor',
    subtitle: 'Annotate images directly in the File Explorer viewer with Pen, Highlighter, Eraser, and Save dropdown',
    badge: 'NEW',
    summary:
      'Click EDIT on any picture open in the File Explorer viewer to mark it up directly in place—no external app required. Built with familiar basic annotation tools, full Undo/Redo history, and flexible Save / Save as copy / Copy image actions.',
    screenshot: {
      src: 'guide/guide-image-editor.png',
      alt: 'AIM-Connect Inline Image Markup Editor with Pen color palette, size slider, draw styles, and Save split button',
      caption: 'Inline Image Markup Editor open inside File Explorer with drawn annotation, Pen popover (30 colors, live size preview, 6 draw styles), Undo/Redo, Cancel, and Save split-dropdown.',
      callouts: [
        'Save Split-Dropdown: Click Save to overwrite the image directly, or click ▾ to choose Save, Save as copy (<name>_copy.<ext>), or Copy image to clipboard.',
        'Pen Tool: 30-color palette (5×6), live curved thickness preview & slider, and 6 draw styles (Freehand, Freehand Arrow, Freehand Double-Arrow, Straight Line, Arrow, Double-Arrow).',
        'Highlighter & Eraser: 6 translucent highlighter colors (freehand or straight line) plus stroke-based Eraser with undoable Erase all annotations.',
      ],
    },
    controls: [
      { control: 'EDIT', location: 'Image Breadcrumb Bar', behavior: 'Enters inline markup mode right inside the File Explorer image stage and pauses background disk auto-reload.' },
      { control: 'Undo / Redo (↶ ↷)', location: 'Editor Top-Left', behavior: 'Step backward or forward through every stroke, erase, or Erase-all operation (Ctrl+Z / Ctrl+Y).' },
      { control: 'Cancel', location: 'Editor Top-Left', behavior: 'Discards unsaved annotations and returns to the standard image viewer (Esc).' },
      { control: 'Save ▾ Split Button', location: 'Editor Top-Left', behavior: 'Primary click overwrites PNG/JPG/WebP atomically; ▾ menu offers Save, Save as copy (opens new sibling copy), and Copy image (system clipboard).' },
      { control: 'Pen Tool', location: 'Editor Top-Center', behavior: 'Click once to draw; click again while active to open the 30-color palette, size slider, and 6 draw-style selectors.' },
      { control: 'Highlighter Tool', location: 'Editor Top-Center', behavior: 'Translucent wide marker; click active tool for 6 vivid colors, thickness slider, and Freehand vs. Straight Line styles.' },
      { control: 'Eraser Tool', location: 'Editor Top-Center', behavior: 'Click or drag across any drawn stroke to erase it cleanly; click active Eraser for Erase all annotations.' },
      { control: 'Zoom Bar', location: 'Editor Bottom-Right', behavior: 'Switch between Fit, 100%, or 10%–400% zoom via buttons, slider, or Ctrl+Wheel.' },
    ],
    workflows: [
      'Open any PNG, JPG, or WebP picture in File Explorer and click EDIT.',
      'Select Pen, Highlighter, or Eraser; click the active tool icon a second time to adjust color, stroke thickness, or arrow draw style.',
      'Click Save to overwrite the original file, or click the ▾ arrow beside Save to select Save as copy or Copy image to clipboard.',
    ],
    tips: [
      'For vector/animated formats like SVG or GIF, Save automatically writes a safe PNG sibling copy so the source file is never corrupted.',
      'Copy image copies full natural-resolution PNG bytes directly to your clipboard so you can immediately press Ctrl+V into Chat View or any other app.',
    ],
    keywords: ['image', 'picture', 'photo', 'edit', 'editor', 'markup', 'annotate', 'pen', 'highlighter', 'eraser', 'arrow', 'save', 'save as copy', 'copy image', 'undo', 'redo', 'zoom'],
  },
  {
    id: 'copilot-browser',
    number: '06',
    category: 'browser',
    title: 'Co-Pilot Browser (Shared CDP Engine)',
    subtitle: 'Live screencast control, multi-agent tab leases, right-click menu, downloads, and Visual Markup Studio',
    badge: 'BROWSER',
    summary:
      'The Co-Pilot Browser streams a shared loopback Chromium (:9222) instance straight into your split pane. Both you and your CLI agents can collaborate in the same browser with per-agent tab isolation (--tab <lease>), human login handoff, and instant annotated screenshots.',
    screenshot: {
      src: 'guide/guide-copilot-browser.png',
      alt: 'AIM-Connect Co-Pilot Browser split pane',
      caption: 'Co-Pilot Browser split pane with multi-tab strip, address bar, interactive screencast viewport, download progress controls, and screenshot capture.',
      callouts: [
        'Take Control & Paste: Interact directly with live web pages, use the Co-Pilot right-click menu (Paste, Copy, Open Link in New Tab), or Shift+Right-Click for native page menus.',
        'Agent Tab Leases: Agent-controlled tabs show their lease badge and HUD status without stealing your active tab.',
        'Download Manager & Settings: Track download progress live and configure your save folder via chrome://settings or the Downloads folder modal.',
      ],
    },
    controls: [
      { control: 'Address Bar & Nav', location: 'Browser Top Bar', behavior: 'Back, Forward, Reload, URL entry (including chrome://settings), and New Tab (+).' },
      { control: 'CLEAN LOGIN / CLEAN DESKTOP LOGIN (Recommended)', location: 'Browser Toolbar & Gate Banner', behavior: 'Recommended for Passkeys, Google OAuth, SSO, CAPTCHAs & 2FA: pauses :9222 CDP and opens stock desktop Chrome on the shared profile; authenticate there, then click SAVE COOKIES & RESUME CO-PILOT.' },
      { control: 'TAKE CONTROL', location: 'Browser Toolbar', behavior: 'Toggles live mouse/keyboard forwarding to the active Chromium tab.' },
      { control: 'POPOUT LIVE', location: 'Browser Toolbar', behavior: 'Mirrors the live :9222 CDP window onto your host desktop (WSLg / X11 / Wayland) and docks back seamlessly.' },
      { control: 'SHOT (Visual Markup)', location: 'Browser Toolbar', behavior: 'Captures the viewport (or full page) into Visual Markup Studio to drop numbered callout pins and attach straight to Chat View.' },
      { control: 'DOWNLOADS', location: 'Browser Toolbar', behavior: 'Shows live CDP download progress, completion badges, and lets you configure the host download directory.' },
      { control: 'Right-Click Canvas Menu', location: 'Browser Viewport', behavior: 'Paste, Copy Selection, Open Link/Image in New Tab, Copy Link, Pass Right-Click to Page, plus Open in Files Editor / Locate / @Chat on local file previews.' },
    ],
    workflows: [
      'Click BROWSER in the top header (or CO-PILOT on any file in File Explorer) to launch and stream the shared Chromium engine.',
      'Recommended Sign-In (Passkeys, Google / SSO & 2FA): Click CLEAN LOGIN (or CLEAN DESKTOP LOGIN), complete authentication in the stock desktop Chrome window, then click SAVE COOKIES & RESUME CO-PILOT.',
      'Right-click any input field or press Ctrl+V to paste text reliably into the remote browser page.',
      'Click SHOT to capture a page bug, annotate it with numbered pins, and press APPLY TO CHAT to send it straight to your active agent.',
    ],
    tips: [
      'Headless screencasts only capture web-page DOM pixels (not native Chrome WebAuthn passkey or extension popups)—always use CLEAN LOGIN → SAVE COOKIES & RESUME CO-PILOT for Passkeys, Google OAuth, SSO, and 2FA.',
      'Hold Shift while right-clicking inside the Co-Pilot viewport to bypass the Co-Pilot menu and trigger the website’s native context menu.',
      'Co-Pilot Chromium automatically shuts down cleanly when idle or stopped from the toolbar so it consumes 0% RAM/CPU when unused.',
    ],
    keywords: ['browser', 'co-pilot', 'copilot', 'chromium', 'cdp', 'screencast', 'tab', 'lease', 'download', 'chrome://settings', 'right-click', 'paste', 'shot', 'screenshot', 'pop-out', 'popout', 'login', 'clean login', 'clean desktop login', 'passkey', 'webauthn', 'sso', 'oauth', '2fa', 'resume'],
  },
  {
    id: 'command-palette-and-search',
    number: '07',
    category: 'workspace',
    title: 'Command Palette, Forensics & History Vault',
    subtitle: 'Keyboard-first navigation (Ctrl+K), full-text SQLite FTS5 search, and Blackbox session history',
    badge: 'SEARCH',
    summary:
      'Navigate large fleets and months of engineering transcripts in milliseconds using the Command Palette, full-text Forensics search, and the per-project Session History Vault.',
    screenshot: {
      src: 'guide/guide-command-palette.png',
      alt: 'AIM-Connect Command Palette quick search overlay',
      caption: 'Command Palette (Ctrl+K) for instant fuzzy jumping across active sessions, actions, macros, and settings tabs.',
      callouts: [
        'Instant Jump: Press Ctrl+K / Cmd+K to filter sessions, trigger macros, or toggle Files/Browser/Settings without touching the mouse.',
        'Forensics (FTS5): Search every past user prompt, assistant reply, and tool output across all indexed sessions.',
        'History Vault: Inspect previous session generations per project and jump straight to archived transcripts.',
      ],
    },
    controls: [
      { control: 'Command Palette (Ctrl+K)', location: 'Global Overlay', behavior: 'Fuzzy search sessions, macros, panes, and quick actions using arrow keys + Enter.' },
      { control: 'FORENSICS', location: 'Stage Top Bar', behavior: 'Opens SQLite FTS5 full-text search across historical agent sessions with highlighted match snippets.' },
      { control: 'HISTORY (N)', location: 'Stage Top Bar', behavior: 'Lists recorded session generations for the active project so you can review prior handoffs and decisions.' },
    ],
    workflows: [
      'Press Ctrl+K, type part of a session name, and hit Enter to switch immediately.',
      'Click FORENSICS in the stage bar and type an error message, issue number, or filename to locate which past session solved it.',
      'Click HISTORY to audit previous conversation turns for the current workspace without leaving your live session.',
    ],
    tips: [
      'Forensics searches run against a local SQLite FTS5 index so queries complete in milliseconds even with thousands of archived turns.',
    ],
    keywords: ['command palette', 'ctrl+k', 'cmd+k', 'search', 'forensics', 'fts5', 'history', 'vault', 'transcript', 'archive'],
  },
  {
    id: 'voice-macros-mobile',
    number: '08',
    category: 'voice',
    title: 'Voice Dictation, Neural TTS & Macro Studio',
    subtitle: 'Hands-free voice directives, Spoken Summary (🔊) audio playback, custom macros, and mobile keyboards',
    badge: 'AUTOMATION',
    summary:
      'Operate your entire fleet hands-free with browser speech dictation, natural Neural TTS audio readouts of agent replies, customizable Macro Studio buttons, and touch-optimized mobile keyboards.',
    controls: [
      { control: 'Mic Button', location: 'Chat Composer Right', behavior: 'Dictate prompts directly into the composer; supports optional voice trigger words (Send / Submit / custom macros).' },
      { control: 'Speaker / 🔊 Play Button', location: 'Composer & Reply Cards', behavior: 'Synthesizes and plays the agent’s plain-English spoken summary (🔊) via local Piper/Neural TTS or browser speech.' },
      { control: 'Macro Studio (Lightning Bolt)', location: 'Composer Left', behavior: 'Create, organize, pin, import/export (JSON), and trigger reusable command macros across all devices.' },
      { control: 'Pinned Keybar', location: 'Above Composer', behavior: 'One-tap bar for ^C, Esc, Tab, arrows, Submit, Clear, and your favorite pinned macros.' },
      { control: 'STANDARD ABC / HACKER KEYS', location: 'Mobile Keyboard Dock', behavior: 'Switch between full touch QWERTY with sticky Ctrl modifiers and a compact terminal shortcut deck.' },
    ],
    workflows: [
      'Open Settings → Voice & Neural TTS to select your preferred TTS voice, auto-readout preference, and voice submit keyword.',
      'Click the lightning icon beside the composer to open Macro Studio, add custom commands, and pin high-frequency actions to the Keybar.',
      'On phones and tablets, toggle the Keyboard Dock to send Ctrl+C, Esc, Tab, or arrow keys without fighting mobile autocorrect.',
    ],
    tips: [
      'Macros are persisted on the server (0600 macros.json) so your custom keybar syncs automatically across desktop and mobile browsers.',
    ],
    keywords: ['voice', 'dictation', 'mic', 'tts', 'neural tts', 'piper', 'spoken', 'audio', 'macro', 'keybar', 'keyboard', 'mobile', 'hacker keys', 'standard abc'],
  },
  {
    id: 'settings-security-ops',
    number: '09',
    category: 'admin',
    title: 'Settings, Boot Recovery & Security (3FA / E2EE)',
    subtitle: 'Passkeys, TOTP + Passphrase 3FA, Zero-Knowledge E2EE, supervised systemd, and Safe-Boot Restore',
    badge: 'ENTERPRISE',
    summary:
      'System Settings & Vault centralizes visual themes, supervised boot/resurrect preferences, keyboard & alert tuning, voice engines, and zero-trust cryptographic security controls.',
    screenshot: {
      src: 'guide/guide-settings-vault.png',
      alt: 'AIM-Connect System Settings & Vault modal',
      caption: 'System Settings & Vault modal organizing Appearance & App, TMUX & Boot, Keyboard & Alerts, Voice & Neural TTS, Security & 3FA, and this built-in User Guide.',
      callouts: [
        'Inline ? Help Bubbles: Every setting includes a plain-English ? tooltip explaining what it changes.',
        'Security & 3FA: Register FIDO2/WebAuthn Passkeys, verify TOTP + Passphrase login, and manage Zero-Knowledge AES-GCM E2EE secrets.',
        'TMUX & Boot: Configure default agent harness, skip-permissions flag, Empty-Save Guardrail, and Git repo search paths.',
      ],
    },
    controls: [
      { control: 'APPEARANCE & APP', location: 'Settings Tab 1', behavior: 'Choose UI theme (Emerald Matrix, Deep Navy, OLED Black, Crisp Light), layout memory mode, font sizes, and PWA install.' },
      { control: 'TMUX & BOOT', location: 'Settings Tab 2', behavior: 'Manage default CLI agent, auto-resume (-c), Empty-Save Guardrail, search paths, and supervised systemd status.' },
      { control: 'KEYBOARD & ALERTS', location: 'Settings Tab 3', behavior: 'Configure mobile keyboard deck, auto-caps, sound/notification alerts, and composer behavior.' },
      { control: 'VOICE & NEURAL TTS', location: 'Settings Tab 4', behavior: 'Select TTS engine/voice, auto-play spoken summaries, and speech-to-text auto-send rules.' },
      { control: 'SECURITY & 3FA', location: 'Settings Tab 5', behavior: 'Register Passkeys (Touch ID / Windows Hello / YubiKey), manage E2EE terminal encryption key, and inspect active node identity.' },
      { control: 'USER GUIDE', location: 'Settings Tab 6', behavior: 'Interactive, searchable enterprise handbook with visual screenshot snips and click-to-zoom lightbox.' },
    ],
    workflows: [
      'Register a FIDO2 Passkey under Security & 3FA for one-tap passwordless sign-in across desktop and mobile.',
      'Configure your workspace parent folders under TMUX & Boot → Search Paths so the REPOS launcher discovers all Git repos automatically.',
      'Use supervised systemd (KillMode=process) so restarting the :8000 web server never kills your running tmux agent sessions or tunnels.',
    ],
    tips: [
      'Never share a Cloudflare Tunnel UUID between your Home PC and Cloud VPS—each paired node uses its own dedicated tunnel and node_identity.json.',
    ],
    keywords: ['settings', 'vault', 'security', '3fa', 'passkey', 'webauthn', 'totp', 'e2ee', 'encryption', 'theme', 'light', 'dark', 'navy', 'emerald', 'oled', 'cyber', 'amethyst', 'amber', 'systemd', 'boot', 'recovery', 'guardrail'],
  },
  {
    id: 'shortcuts-and-troubleshooting',
    number: '10',
    category: 'admin',
    title: 'Keyboard Shortcuts & Troubleshooting',
    subtitle: 'Complete shortcut reference and fast answers to common operational questions',
    badge: 'REFERENCE',
    summary:
      'Use this quick reference to master keyboard workflows and resolve common browser, terminal, or file-viewing edge cases in seconds.',
    controls: [
      { control: 'App UI Looks Outdated', location: 'Troubleshooting', behavior: 'Hard-refresh the browser tab (Ctrl+Shift+R) or click the Update Available banner in Settings → Appearance.' },
      { control: 'Copy Image Blocked in Editor', location: 'Troubleshooting', behavior: 'Clipboard image writes require HTTPS (your tunnel domain) or localhost; use Save or Save as copy on plain LAN HTTP.' },
      { control: 'Agent Stuck Waiting on Prompt', location: 'Troubleshooting', behavior: 'Click the inline Prompt Card in Chat View, press Esc / red Stop-Sign to interrupt, or switch to RAW TERM to inspect raw TUI output.' },
      { control: 'Co-Pilot Browser Needs Login / 2FA', location: 'Troubleshooting', behavior: 'Click POP-OUT (or Clean Sign-In) in the Co-Pilot Browser bar to complete SSO/CAPTCHA in the host Chrome window, then dock back.' },
      { control: 'Cannot Close a Tab in Files', location: 'Troubleshooting', behavior: 'Pinned tabs lock against accidental close and hide ×; click UNPIN in the toolbar or right-click the tab → Unpin Tab first.' },
    ],
    workflows: [
      'Keep Ctrl+K for global navigation, Esc for immediate turn cancellation, and Ctrl+Z / Ctrl+Y inside the Inline Image Editor.',
      'When troubleshooting a terminal visual glitch, toggle RAW TERM briefly—your preference stays saved per session.',
    ],
    tips: [
      'The complete Markdown version of this guide is also tracked in docs/USER_GUIDE.md for offline reading and team onboarding.',
    ],
    keywords: ['shortcuts', 'hotkeys', 'keyboard', 'troubleshooting', 'help', 'faq', 'refresh', 'clipboard', 'stuck', 'login', 'captcha', 'unpin'],
  },
];

function collectSectionSearchHaystack(section) {
  const parts = [
    section.number,
    section.title,
    section.subtitle,
    section.badge,
    section.summary,
    ...(section.keywords || []),
    ...(section.workflows || []),
    ...(section.tips || []),
    section.screenshot?.caption || '',
    ...(section.screenshot?.callouts || []),
    ...(section.controls || []).flatMap((c) => [c.control, c.location, c.behavior]),
  ];
  return parts.join(' \n ').toLowerCase();
}

export function searchUserGuide(sections = USER_GUIDE_SECTIONS, rawQuery = '', category = 'all') {
  const list = Array.isArray(sections) ? sections : [];
  const cat = String(category || 'all').trim().toLowerCase();
  const inCategory = cat === 'all' ? list : list.filter((s) => s.category === cat);

  const tokens = String(rawQuery || '')
    .trim()
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean);

  if (tokens.length === 0) {
    return inCategory.map((section) => ({ section, score: 0, matchedControls: [] }));
  }

  const scored = [];
  for (const section of inCategory) {
    const haystack = collectSectionSearchHaystack(section);
    if (!tokens.every((tok) => haystack.includes(tok))) {
      continue;
    }

    const titleLower = `${section.title} ${section.subtitle}`.toLowerCase();
    const keywordsLower = (section.keywords || []).join(' ').toLowerCase();
    let score = 10;
    for (const tok of tokens) {
      if (titleLower.includes(tok)) score += 30;
      if (keywordsLower.includes(tok)) score += 15;
    }

    const matchedControls = (section.controls || []).filter((c) => {
      const text = `${c.control} ${c.location} ${c.behavior}`.toLowerCase();
      return tokens.some((tok) => text.includes(tok));
    });
    score += matchedControls.length * 4;

    scored.push({ section, score, matchedControls });
  }

  scored.sort((a, b) => b.score - a.score || a.section.number.localeCompare(b.section.number));
  return scored;
}
