// AIM-Connect Settings Navigation Catalog & Live Search Index (#422)

export const SETTINGS_NAV_SECTIONS = [
  { id: 'general', label: 'GENERAL & SERVERS', shortLabel: 'General', icon: 'globe', group: 'SYSTEM' },
  { id: 'appearance', label: 'APPEARANCE & APP', shortLabel: 'Appearance', icon: 'grid', group: 'EXPERIENCE' },
  { id: 'workspace', label: 'WORKSPACE & FILES', shortLabel: 'Workspace', icon: 'folder', group: 'EXPERIENCE' },
  { id: 'tmux', label: 'TMUX & BOOT', shortLabel: 'Sessions & Boot', icon: 'terminal', group: 'RUNTIME' },
  { id: 'keyboard', label: 'KEYBOARD & ALERTS', shortLabel: 'Keyboard', icon: 'keyboard', group: 'INPUT' },
  { id: 'voice', label: 'VOICE & NEURAL TTS', shortLabel: 'Voice & TTS', icon: 'mic', group: 'INPUT' },
  { id: 'integrations', label: 'INTEGRATIONS VAULT', shortLabel: 'Email Vault', icon: 'plug', group: 'SECURITY', hostedAgentOnly: true },
  { id: 'security', label: 'SECURITY & 3FA', shortLabel: 'Security', icon: 'shield', group: 'SECURITY' },
  { id: 'guide', label: 'USER GUIDE', shortLabel: 'User Guide', icon: 'bookOpen', group: 'HELP' },
];

export const SETTINGS_SEARCH_INDEX = [
  // General & Servers
  { id: 'installApp', section: 'general', title: 'Install App & Refresh Bundle', keywords: ['pwa', 'install', 'update', 'refresh', 'cache', 'bundle', 'home screen'] },
  { id: 'serverIdentity', section: 'general', title: 'Server Identity & Multi-Server Switcher', keywords: ['server', 'peer', 'switch', 'cloud', 'vps', 'home pc', 'badge', 'monogram', 'node'] },
  // Appearance
  { id: 'colorScheme', section: 'appearance', title: 'Color Theme', keywords: ['theme', 'dark', 'light', 'emerald', 'oled', 'navy', 'cyber', 'amethyst', 'purple', 'violet', 'amber', 'gold', 'phosphor', 'daylight', 'colors'] },
  { id: 'operatorReplies', section: 'appearance', title: 'Your Messages (Color & Side)', keywords: ['operator', 'messages', 'bubble', 'cyan', 'gold', 'left', 'right', 'chat'] },
  { id: 'terminalFont', section: 'appearance', title: 'Terminal Text Size & Colors', keywords: ['terminal', 'font', 'size', 'xterm', 'hacker', 'contrast'] },
  // Workspace & Files
  { id: 'agentStage', section: 'workspace', title: 'Default Session View (Chat vs Raw Terminal)', keywords: ['chat view', 'raw terminal', 'stage', 'markdown', 'default view'] },
  { id: 'paneMemory', section: 'workspace', title: 'Remember Layout Per Project', keywords: ['layout', 'memory', 'per-session', 'global', 'split', 'tabs'] },
  { id: 'splitPreset', section: 'workspace', title: 'Split-Screen Size Presets', keywords: ['split', 'width', '50/50', '60/40', '40/60', 'divider'] },
  { id: 'filesTreeSide', section: 'workspace', title: 'File Explorer Tree Side & Editor Options', keywords: ['files', 'tree', 'left', 'right', 'word wrap', 'editor', 'font', 'dotfiles', 'hidden'] },
  { id: 'docsSingleTab', section: 'workspace', title: 'Open Documents in One Tab', keywords: ['docs', 'single tab', 'reader', 'markdown', 'pin'] },
  { id: 'autoScroll', section: 'workspace', title: 'Jump to Newest Reply Automatically', keywords: ['scroll', 'auto-scroll', 'bottom', 'follow'] },
  { id: 'recentSessions', section: 'workspace', title: 'Recent Sessions Limit', keywords: ['recent', 'history', 'sidebar', 'limit'] },
  { id: 'downloadFolder', section: 'workspace', title: 'Co-Pilot Browser Download Folder', keywords: ['download', 'folder', 'directory', 'browser', 'co-pilot', 'chrome'] },
  { id: 'defaultNewTabUrl', section: 'workspace', title: 'Co-Pilot Browser Homepage / New Tab URL', keywords: ['browser', 'homepage', 'new tab', 'url', 'start page', 'google', 'about:blank'] },
  { id: 'muteNewTabs', section: 'workspace', title: 'Mute New Browser Tabs by Default', keywords: ['browser', 'mute', 'audio', 'speaker', 'sound', 'tab', 'quiet'] },
  { id: 'idleShutdownMinutes', section: 'workspace', title: 'Browser Auto-Shutdown When Idle', keywords: ['browser', 'idle', 'shutdown', 'memory', 'ram', 'sleep', 'quit'] },
  { id: 'screencastQuality', section: 'workspace', title: 'Browser Stream Quality (Saver / Balanced / HD)', keywords: ['browser', 'quality', 'hd', 'saver', 'bandwidth', 'stream', 'sharp'] },
  { id: 'autoControlOperatorTabs', section: 'workspace', title: 'Auto-Enable Control on Your Own Browser Tabs', keywords: ['browser', 'control', 'watch only', 'interactive', 'click', 'type'] },
  // Tmux & Boot
  { id: 'agentDefaults', section: 'tmux', title: 'Default AI Agent, Resume & Permissions', keywords: ['agent', 'agy', 'claude', 'codex', 'opencode', 'grok', 'gemini', 'resume', 'permissions', 'sync'] },
  { id: 'autoRestoreOnBoot', section: 'tmux', title: 'Auto-Restore After Restart (Safe Mode)', keywords: ['boot', 'restart', 'restore', 'safe mode', 'reboot'] },
  { id: 'keepAwake', section: 'tmux', title: 'Background Keepalive & Boot Units', keywords: ['wsl', 'always-on', 'pre-login', 'systemd', 'keepalive', 'sleep', 'battery'] },
  { id: 'saveGuardrail', section: 'tmux', title: 'Save & Restore Workspace + Guardrail', keywords: ['save', 'restore', 'backup', 'guardrail', 'resurrect', 'sidebar'] },
  { id: 'scanFolders', section: 'tmux', title: 'Project Scan Folders (REPOS)', keywords: ['repos', 'scan', 'folders', 'projects', 'search paths', 'git'] },
  // Keyboard & Alerts
  { id: 'keyboard', section: 'keyboard', title: 'On-Screen Keyboard & Feedback', keywords: ['keyboard', 'mobile', 'hacker', 'standard', 'audio', 'haptic', 'auto-caps', 'auto-hide'] },
  { id: 'alertChime', section: 'keyboard', title: 'Sound Alerts & Chime', keywords: ['chime', 'sound', 'alert', 'notification', 'waiting', 'finished'] },
  // Voice & Neural TTS
  { id: 'spokenSummary', section: 'voice', title: 'Read Summaries Aloud (Neural TTS)', keywords: ['tts', 'voice', 'piper', 'edge', 'spoken', 'read aloud', 'audio', 'test voice'] },
  { id: 'voiceMacros', section: 'voice', title: 'Custom Voice Macros', keywords: ['macro', 'voice trigger', 'shortcut', 'hands-free'] },
  { id: 'dictation', section: 'voice', title: 'Voice Typing & Send Keywords', keywords: ['dictation', 'mic', 'microphone', 'continuous', 'enter', 'send', 'execute', 'slash'] },
  // Integrations Vault
  { id: 'emailVault', section: 'integrations', title: 'Outbound Email Vault', keywords: ['email', 'gmail', 'smtp', 'app password', 'vault'] },
  // Security & 3FA
  { id: 'e2ee', section: 'security', title: 'Extra Encryption Passphrase (E2EE)', keywords: ['e2ee', 'encryption', 'passphrase', 'secret', 'zero knowledge'] },
  { id: 'passkey', section: 'security', title: 'Face / Fingerprint Sign-In (Passkeys)', keywords: ['passkey', 'faceid', 'touchid', 'windows hello', 'webauthn', 'biometric', '3fa'] },
  { id: 'logout', section: 'security', title: 'Sign Out / Lock 3FA Screen', keywords: ['logout', 'sign out', 'lock', '3fa'] },
  // User Guide
  { id: 'userGuide', section: 'guide', title: 'Enterprise User Guide & Screenshots', keywords: ['guide', 'manual', 'help', 'docs', 'screenshots', 'shortcuts', 'pin tab', 'image editor'] },
];

export function getVisibleSettingsSections(showIntegrationsVault = false) {
  return SETTINGS_NAV_SECTIONS.filter((sec) => !sec.hostedAgentOnly || Boolean(showIntegrationsVault));
}

export function isWslHostEnvironment(hostBootStatus) {
  if (!hostBootStatus || typeof hostBootStatus !== 'object') return true;
  if (typeof hostBootStatus.is_wsl === 'boolean') return hostBootStatus.is_wsl;
  if (typeof hostBootStatus.wsl_detected === 'boolean') return hostBootStatus.wsl_detected;
  if (hostBootStatus.windows_startup_installed || hostBootStatus.wsl_always_on_enabled || hostBootStatus.wsl_keepalive_running) {
    return true;
  }
  if (hostBootStatus.platform && String(hostBootStatus.platform).toLowerCase() === 'linux') {
    return false;
  }
  return true;
}

export function searchSettingsCatalog(rawQuery = '', { showIntegrationsVault = false } = {}) {
  const tokens = String(rawQuery || '')
    .trim()
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean);
  if (!tokens.length) return [];

  const allowedSections = new Set(getVisibleSettingsSections(showIntegrationsVault).map((s) => s.id));
  const sectionLabelById = new Map(SETTINGS_NAV_SECTIONS.map((s) => [s.id, s.shortLabel]));
  const matches = [];

  for (const item of SETTINGS_SEARCH_INDEX) {
    if (!allowedSections.has(item.section)) continue;
    const haystack = `${item.title} ${sectionLabelById.get(item.section) || ''} ${(item.keywords || []).join(' ')}`.toLowerCase();
    if (!tokens.every((tok) => haystack.includes(tok))) continue;
    let score = 10;
    const titleLower = item.title.toLowerCase();
    for (const tok of tokens) {
      if (titleLower.includes(tok)) score += 25;
      if ((item.keywords || []).some((k) => k === tok)) score += 15;
    }
    matches.push({
      ...item,
      sectionLabel: sectionLabelById.get(item.section) || item.section,
      score,
    });
  }

  matches.sort((a, b) => b.score - a.score || a.title.localeCompare(b.title));
  return matches;
}
