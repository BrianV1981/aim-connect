# AIM-Connect Enterprise User Guide

> **Complete Operator Handbook** — Cockpit navigation, Fleet Sidebar, Chat View vs. Raw Terminal, File Explorer & Pinned Tabs, Inline Image Markup Editor, Co-Pilot Browser, Voice/Macros, Forensics, and 3FA/E2EE Security.
>
> **Tip:** An interactive, full-text searchable version of this handbook (with click-to-zoom screenshots) is built directly into the app under **Settings (⚙) → `USER GUIDE`**.

---

## Table of Contents

1. [Cockpit Overview & Navigation](#1-cockpit-overview--navigation)
2. [Fleet Sidebar & Session Lifecycle](#2-fleet-sidebar--session-lifecycle)
3. [Chat View, Raw Terminal & Composer](#3-chat-view-raw-terminal--composer)
4. [File Explorer, Pinned Tabs & Launchers](#4-file-explorer-pinned-tabs--launchers)
5. [Inline Image Markup Editor](#5-inline-image-markup-editor)
6. [Co-Pilot Browser (Shared CDP Engine)](#6-co-pilot-browser-shared-cdp-engine)
7. [Command Palette, Forensics & History Vault](#7-command-palette-forensics--history-vault)
8. [Voice Dictation, Neural TTS & Macro Studio](#8-voice-dictation-neural-tts--macro-studio)
9. [Settings, Boot Recovery & Security (3FA / E2EE)](#9-settings-boot-recovery--security-3fa--e2ee)
10. [Keyboard Shortcuts & Troubleshooting](#10-keyboard-shortcuts--troubleshooting)

---

## 1. Cockpit Overview & Navigation

AIM-Connect unifies your local and cloud AI coding agents, a split-pane code & media explorer, an inline image markup editor, and a shared Co-Pilot Chromium browser into a single responsive web cockpit.

![AIM-Connect Full Desktop Cockpit](../frontend/public/guide/guide-cockpit-overview.png)

### Key Workspace Elements

| Control / Element | Location | What It Does |
|---|---|---|
| **Server Switcher Pill** | Top-Left Header | Switch seamlessly between paired Mode A (Home Workstation) and Mode B (Cloud Gateway) nodes. |
| **Semantic `CONNECTED` LED** | Top Header | Solid emerald green indicates an active WebSocket connection across every theme. |
| **`NEW // N` Pill** | Top Header | Displays the count of sessions with unread replies since you last viewed them; click to jump directly. |
| **Search / `Ctrl+K`** | Top-Right Header | Opens the Command Palette to jump between sessions, files, macros, and settings. |
| **`FILES` / `BROWSER` / `TERMINAL`** | Top-Right Header | Toggle Split-Pane File Explorer, Co-Pilot Browser, or full-width Agent Stage. |
| **Settings Gear (⚙)** | Top-Right Header | Opens System Settings & Vault (`APPEARANCE & APP`, `TMUX & BOOT`, `KEYBOARD & ALERTS`, `VOICE & NEURAL TTS`, `SECURITY & 3FA`, and `USER GUIDE`). |

**Per-Session Layout Memory:** Every session remembers its own open split pane (`Terminal`, `Files`, or `Browser`), split state, open & pinned File Explorer tabs, and `CHAT VIEW` vs. `RAW TERM` preference.

---

## 2. Fleet Sidebar & Session Lifecycle

The Fleet Sidebar monitors every running `tmux` session and CLI agent (`Antigravity`, `Claude Code`, `Codex`, `OpenCode`, `Grok`, `Gemini`, and background daemons) with live thinking telemetry, context-window meters, and one-click session lifecycle actions.

![AIM-Connect Fleet Sidebar](../frontend/public/guide/guide-fleet-sidebar.png)

### Controls Reference

| Control | Location | What It Does |
|---|---|---|
| **Filter Box & Pills** | Sidebar Top | Filter nodes by name, git branch, harness, model, or state (`ALL`, `THINKING`, `NEW`, `RECENT`, `TMUX`, `CTX ≥30%`). |
| **`REPOS`** | Sidebar Header | Quick-launch or jump directly to any discovered Git repository in your configured search paths. |
| **`+ NEW`** | Sidebar Header | Spawn a new `tmux` session with your chosen CLI harness, working directory, and optional permission flags. |
| **`⋮` Session Menu** | Session Card Right | Rename a session (automatically migrating layout & tab state) or terminate/delete it cleanly. |
| **`/wiki` & `/handoff`** | Agent Card Footer | Inject `/aim-memory-wiki` or `/aim-handoff` safely via isolated bracketed paste. |
| **`SAVE STATE` / `RESTORE`** | Sidebar Bottom | Capture exact agent conversation IDs and selectively restore sessions after reboot (protected by the Empty-Save Guardrail). |

---

## 3. Chat View, Raw Terminal & Composer

Every agent session supports two synchronized views: **`CHAT VIEW`** renders structured live transcripts, collapsible tool calls, spoken summaries (`🔊`), and interactive prompt/rewind cards, while **`RAW TERM`** exposes the live `xterm.js` PTY stream.

![AIM-Connect Chat View & Composer](../frontend/public/guide/guide-chat-view.png)

### Controls Reference

| Control | Location | What It Does |
|---|---|---|
| **`RAW TERM` / `CHAT VIEW`** | Stage Top Bar | Toggle between structured Chat View and live `xterm.js` PTY terminal (remembered per session). |
| **`PASTE`** | Stage Top Bar | Injects multi-line clipboard text via isolated `tmux` bracketed paste. |
| **`SCROLL/COPY`** | Stage Top Bar | Opens a selectable HTML scrollback overlay for copying terminal text cleanly. |
| **`GRAB`** | Stage Top Bar | Opens Token / Path Grabber to copy URLs, paths, and hashes from recent output. |
| **`FORENSICS` / `HISTORY`** | Stage Top Bar | Search full-text SQLite `FTS5` transcripts across sessions or browse past archived conversations. |
| **Prompt Cards & `/rewind`** | Inline in Chat View | Answer CLI approval gates, multi-choice prompts, or interactive `/rewind` checkpoints with one click. |
| **Red Stop-Sign Icon** | Composer Right | Replaces Send while the agent is busy; cancels the active turn using the harness-native key (`Esc` or `Ctrl+C`). |

### Attachment & Submission Workflow

1. Press `Ctrl+V` inside the Chat Composer to paste a clipboard screenshot (click any staged thumbnail to annotate it in Visual Markup Studio before sending).
2. Drag any file from File Explorer onto the composer—or click `@CHAT`—to attach an `@file` reference.
3. Press `Enter` to send (`Shift+Enter` inserts a newline). AIM-Connect automatically exits `tmux` copy-mode if active and confirms CLI `@`-mention autocomplete so prompts with attachments submit cleanly on the first try.

---

## 4. File Explorer, Pinned Tabs & Launchers

The split-pane File Explorer provides a Monaco code editor, 2 MiB chunked Markdown preview, inline audio/video/image viewers, Git `DIFF VS HEAD`, automatic disk sync, and browser-style pinned tabs.

![AIM-Connect File Explorer with Pinned Tab](../frontend/public/guide/guide-file-explorer-pinned.png)

### Controls Reference

| Control | Location | What It Does |
|---|---|---|
| **`PIN TAB` / `UNPIN`** | Breadcrumb Bar & Tab Right-Click | Locks any open tab to the left of the tab strip with a pin icon, hides its `×` close button, ignores middle-click close, resists `MAX_TABS` eviction, and persists per session. |
| **`PREVIEW` / `EDIT CODE`** | Breadcrumb Bar (Markdown) | Switch between GitHub-style chunked Markdown preview (up to 2 MiB) and Monaco code editor. |
| **`DIFF VS HEAD`** | Breadcrumb Bar (Code) | Open a side-by-side Monaco DiffEditor comparing the current file to Git `HEAD`. |
| **`PC BROWSER`** | Breadcrumb Bar & Context Menu | Open the file or folder in a new tab of your local PC browser via a short-lived scoped HMAC view ticket. |
| **`CO-PILOT`** | Breadcrumb Bar & Context Menu | Open the file directly inside the built-in Co-Pilot Chromium split pane (works in both Mode A and Mode B). |
| **`LOCATE`** | Breadcrumb Bar & Context Menu | Reveal the file in your host file manager (WSL2 Windows Explorer / Linux `xdg-open`) and copy its path. |
| **`@CHAT`** | Breadcrumb Bar & Context Menu | Attach the open file as an `@file` chip directly into the active Chat Composer. |
| **Right-Click Context Menu** | File Tree & Open Tabs | Pin/Unpin Tab, Open in Editor / PC Browser / Co-Pilot, Locate, Attach to Chat, Copy Path/URI, Rename, Duplicate, Delete. |

---

## 5. Inline Image Markup Editor

Open any image in File Explorer and click **`EDIT`** to annotate it directly inside the browser viewer without launching an external app.

![AIM-Connect Inline Image Markup Editor](../frontend/public/guide/guide-image-editor.png)

### Toolbar & Tools Reference

| Control | Location | What It Does |
|---|---|---|
| **`EDIT`** | Image Breadcrumb Bar | Enters inline markup mode in place and pauses background disk auto-reload while editing. |
| **Undo / Redo (`↶` / `↷`)** | Editor Top-Left | Full undo/redo history for every stroke, erase, and `Erase all annotations` action (`Ctrl+Z` / `Ctrl+Y`). |
| **`Cancel`** | Editor Top-Left | Discards unsaved edits and returns to the normal image viewer (`Esc`). |
| **`Save ▾` Split Dropdown** | Editor Top-Left | Primary click overwrites PNG/JPG/WebP atomically; `▾` dropdown selects **Save** (overwrite), **Save as copy** (creates `<name>_copy.<ext>` and opens it), or **Copy image** (copies full-resolution PNG directly to clipboard). |
| **Pen Tool** | Editor Top-Center | Click active Pen for **30 colors** (5×6 grid), live curved size preview + slider, and **6 draw styles** (Freehand, Freehand Arrow, Freehand Double-Arrow, Straight Line, Arrow, Double-Arrow). |
| **Highlighter Tool** | Editor Top-Center | Translucent wide marker; click active Highlighter for **6 vivid colors**, thickness slider, and **2 draw styles** (Freehand, Straight Line). |
| **Eraser Tool** | Editor Top-Center | Click or drag across drawn strokes to erase individual annotations cleanly; click active Eraser for undoable **`Erase all annotations`**. |
| **Zoom Controls** | Editor Bottom-Right | Switch between `Fit`, `100%`, or `10%–400%` via buttons, slider, or `Ctrl+Wheel`. |

---

## 6. Co-Pilot Browser (Shared CDP Engine)

The Co-Pilot Browser streams a shared loopback Chromium (`:9222`) engine straight into your split pane with per-agent tab leases (`--tab <lease>`), human login handoff, download tracking, and Visual Markup Studio.

![AIM-Connect Co-Pilot Browser](../frontend/public/guide/guide-copilot-browser.png)

### Controls Reference

| Control | Location | What It Does |
|---|---|---|
| **Address Bar & Tabs** | Browser Top Bar | Back, Forward, Reload, URL bar (supports `chrome://settings`), New Tab (`+`), and middle-click close. |
| **`CLEAN LOGIN` / `CLEAN DESKTOP LOGIN` *(Recommended)*** | Browser Toolbar & Gate Banner | **Recommended for Passkeys, Google OAuth, SSO, CAPTCHAs & 2FA:** pauses `:9222` CDP and opens stock desktop Chrome on the shared profile; sign in there, then click **`SAVE COOKIES & RESUME CO-PILOT`**. |
| **`TAKE CONTROL`** | Browser Toolbar | Enables direct mouse/keyboard interaction with the live Chromium tab. |
| **`POPOUT LIVE`** | Browser Toolbar | Mirrors the live `:9222` CDP window onto the host desktop (WSLg / X11 / Wayland) and docks back seamlessly. |
| **`SHOT`** | Browser Toolbar | Captures viewport or full-page screenshots into Visual Markup Studio (`① PIN`, box, circle, arrow, pen) for one-click attachment to Chat View. |
| **`DOWNLOADS`** | Browser Toolbar | Tracks live download progress/errors and opens the configurable Download Folder settings modal. |
| **Right-Click Canvas Menu** | Browser Viewport | Paste, Copy Selection, Open Link/Image in New Tab, Copy Link, Pass Right-Click to Page (`Shift+Right-Click`), plus File Explorer / Locate / `@Chat` actions on local file previews. |

---

## 7. Command Palette, Forensics & History Vault

![AIM-Connect Command Palette](../frontend/public/guide/guide-command-palette.png)

- **Command Palette (`Ctrl+K` / `Cmd+K`):** Fuzzy-search active sessions, macros, files, and settings actions without leaving the keyboard.
- **Forensics (`FORENSICS`):** Local SQLite `FTS5` full-text search across historical prompts, replies, and tool outputs.
- **History Vault (`HISTORY`):** Browse archived conversation generations scoped to the current project.

---

## 8. Voice Dictation, Neural TTS & Macro Studio

- **Voice Dictation (Mic):** Dictate prompts directly into the Chat Composer with optional voice submit/macro keywords.
- **Neural TTS (`🔊`):** Plays each agent's plain-English spoken summary via offline Piper, Edge Neural, or browser speech engines.
- **Macro Studio (Lightning Bolt):** Build, organize, pin, and JSON import/export reusable commands synced across all devices via `macros.json` (`0600`).
- **Mobile Keyboards:** Switch between `STANDARD ABC` (touch QWERTY + sticky `Ctrl`) and `HACKER KEYS` quick-action decks (see also [TERMINAL_SHORTCUTS.md](./TERMINAL_SHORTCUTS.md)).

---

## 9. Settings, Boot Recovery & Security (3FA / E2EE)

![AIM-Connect System Settings & Vault](../frontend/public/guide/guide-settings-vault.png)

- **`APPEARANCE & APP`:** Choose Emerald Matrix, Deep Navy, OLED Black, or Crisp Light themes, configure Per-Session vs. Global layout memory, and install AIM-Connect as a PWA.
- **`TMUX & BOOT`:** Configure default CLI harness, auto-resume (`-c`), Empty-Save Guardrail, Git repo search paths, and supervised `systemd` status (see [HEADLESS_BOOT_AND_RECOVERY.md](./HEADLESS_BOOT_AND_RECOVERY.md)).
- **`KEYBOARD & ALERTS`:** Tune virtual keyboard mode, sound/badge alerts, and composer behavior.
- **`VOICE & NEURAL TTS`:** Select TTS voice, auto-play spoken summaries, and speech-to-text triggers.
- **`SECURITY & 3FA`:** Register FIDO2/WebAuthn Passkeys, verify TOTP + Passphrase 3FA, and manage Zero-Knowledge AES-GCM E2EE keys.
- **`USER GUIDE`:** Opens the searchable in-app edition of this handbook with category filters and click-to-zoom screenshots.

---

## 10. Keyboard Shortcuts & Troubleshooting

### Keyboard & Mouse Shortcuts

| Shortcut | Context | Action |
|---|---|---|
| `Ctrl+K` / `Cmd+K` | Global | Open Command Palette |
| `Enter` | Chat Composer | Send prompt & `@file` attachments |
| `Shift+Enter` | Chat Composer | Insert newline without sending |
| `Escape` | Chat View | Interrupt/cancel active agent turn (`Esc` or `Ctrl+C` per harness) or dismiss slash menu |
| `Ctrl+V` | Chat Composer / Co-Pilot | Paste clipboard screenshot into Chat View or paste text into Co-Pilot Browser |
| `Middle-Click Tab` | Files & Browser | Close unpinned tab (safely ignored on pinned File Explorer tabs) |
| `Ctrl+Z` / `Ctrl+Y` | Inline Image Editor | Undo / Redo markup strokes |
| `Ctrl+Wheel` | Inline Image Editor | Smooth canvas zoom |
| `Shift+Right-Click` | Co-Pilot Browser | Pass native right-click straight through to remote webpage |
| `Ctrl+Click Doc Chip` | File Explorer | Open Brain/Docs file in a separate tab instead of reusing Docs Reader |

### Common Troubleshooting

| Symptom | Resolution |
|---|---|
| **UI looks outdated after update** | Hard-refresh (`Ctrl+Shift+R`) or click the update banner in Settings → Appearance. |
| **Copy Image blocked in Image Editor** | Clipboard image writes require HTTPS (your tunnel domain) or `localhost`; use **Save** or **Save as copy** over plain LAN HTTP. |
| **Cannot close a File Explorer tab** | Pinned tabs intentionally hide `×` and ignore middle-click; click **`UNPIN`** in the breadcrumb toolbar or right-click the tab → **Unpin Tab** first. |
| **Passkey / SSO / CAPTCHA / 2FA popup not showing in Co-Pilot Browser** | Headless screencasts stream web-page DOM pixels only (not native Chrome WebAuthn passkey or extension popups). Click **`CLEAN LOGIN`** / **`CLEAN DESKTOP LOGIN`** *(Recommended)*, authenticate in the stock desktop Chrome window, then click **`SAVE COOKIES & RESUME CO-PILOT`**. |
| **Agent waiting for approval or confirmation** | Click the inline Prompt Card in Chat View, press `Esc` / red Stop-Sign to interrupt, or toggle **`RAW TERM`** to inspect the raw terminal screen. |
