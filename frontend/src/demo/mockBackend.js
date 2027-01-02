// Zero-backend interactive showcase adapter for `vite build --mode demo` (#356 / CONN-EGM-012).
// Runs 100% of the real React frontend (`frontend/src/`) against realistic in-memory state.

const DEMO_TOKEN = 'demo-showcase-token';

// Valid 1x1 emerald PNG for interactive demo FileExplorer / #417 Image Markup Editor preview
const DEMO_SAMPLE_PNG_B64 =
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+P+/HgAFhAJ/wlseKgAAAABJRU5ErkJggg==';

const SHOWCASE_NODES = [
  {
    name: 'aim-auditor',
    vessel: 'claude',
    badge: 'CLAUDE',
    status: 'THINKING',
    branch: 'feat/egm-goldfish-swarm',
    model_label: 'Claude Opus 4.5',
    effort_label: 'High',
    tokens_used: 46_200,
    tokens_limit: 200_000,
    has_browser_lease: false,
    preview: 'Verified 6-wave remediation invariants across backend/main.py & routes_webauthn.py',
    spoken: 'Claude Code completed the EGM delta check with zero regressions.',
  },
  {
    name: 'aim-calendar',
    vessel: 'agy',
    badge: 'AGY',
    status: 'IDLE',
    branch: 'master',
    model_label: 'Gemini 2.5 Pro',
    effort_label: 'Med',
    background_tasks: [
      { id: 'bg-cal-1', label: 'Delta sync watcher', status: 'running', elapsed: '12m' },
    ],
    tokens_used: 88_000,
    tokens_limit: 1_000_000,
    has_browser_lease: false,
    preview: 'Synced Google Calendar webhook listener & daily briefing schedule',
    spoken: 'Calendar sync daemon is green and idle.',
  },
  {
    name: 'aim-connect',
    vessel: 'agy',
    badge: 'AGY',
    status: 'IDLE',
    branch: 'master',
    model_label: 'Gemini 2.5 Pro',
    effort_label: 'High',
    tokens_used: 184_000,
    tokens_limit: 1_000_000,
    has_browser_lease: true,
    browser_tab_id: 'tab-connect',
    preview: 'Dual-use fleet cockpit v2.1.0 — VS Code File Browser, 6 themes, Image Markup Editor, Co-Pilot Pin/Mute & CDP :9222',
    spoken: 'AIM Connect cockpit is online with 12 active tmux sessions and Co-Pilot Browser ready.',
  },
  {
    name: 'aim-connect-workspace',
    vessel: 'service',
    badge: 'TMUX',
    status: 'IDLE',
    branch: 'master',
    tokens_used: 0,
    tokens_limit: 200_000,
    has_browser_lease: false,
    window_count: 3,
    pane_count: 3,
    preview: 'uvicorn main:app --host 0.0.0.0 --port 8000 · mcp :8001 · cloudflared',
    spoken: '',
  },
  {
    name: 'aim-joshua',
    vessel: 'grok',
    badge: 'GROK',
    status: 'THINKING',
    branch: 'feat/lance-hybrid-rag',
    tokens_used: 62_400,
    tokens_limit: 256_000,
    has_browser_lease: true,
    browser_tab_id: 'tab-joshua',
    preview: 'Indexing 24 architecture pages into LanceDB hybrid vector+BM25 memory',
    spoken: 'Hybrid RAG index updated across 24 architecture documents.',
  },
  {
    name: 'aim-ld',
    vessel: 'claude',
    badge: 'CLAUDE',
    status: 'WAITING',
    branch: 'fix/e2ee-v2-compat',
    tokens_used: 54_000,
    tokens_limit: 200_000,
    has_browser_lease: true,
    browser_tab_id: 'tab-ld',
    browser_waiting_for_human: {
      lease: 'aim-ld',
      targetId: 'tab-ld',
      reason: 'Human 2FA confirmation requested on preview deployment',
      requestedAt: 1733076000,
    },
    preview: 'GATE: Human 2FA confirmation requested on preview deployment',
    spoken: 'Paused at preview SSO login gate — tap Take Control in Browser to complete 2FA.',
  },
  {
    name: 'aim-tbsoftwash',
    vessel: 'opencode',
    badge: 'OC',
    status: 'WAITING',
    branch: 'main',
    tokens_used: 41_500,
    tokens_limit: 200_000,
    has_browser_lease: true,
    browser_tab_id: 'tab-softwash',
    preview: 'GATE: Which deployment target should I ship this release to?',
    spoken: 'Waiting for deployment target selection via Prompt Cards.',
    gate_info: {
      kind: 'agy_question',
      title: 'AGENT QUESTION',
      question: 'Which deployment target should I ship this release to?',
      details: [
        'aim-connect v2.1.0 · 837+ tests green · clean worktree',
        'Choose a numbered Prompt Card or press 4 to write a custom answer.',
      ],
      multi_select: false,
      write_in_active: false,
      step_current: 1,
      step_total: 1,
      direct_digit: true,
      can_go_back: false,
      can_go_next: false,
      options: [
        { key: '1', label: 'Production (Home PC + aim-oci)', selected: false, checked: false },
        { key: '2', label: 'Staging only', selected: false, checked: false },
        { key: '3', label: 'Run extra verification first', selected: false, checked: false },
        { key: '4', label: 'Write a custom deployment note...', is_write_in: true, selected: false, checked: false },
      ],
    },
  },
  {
    name: 'aim-tbsoftwash-content',
    vessel: 'codex',
    badge: 'CDX',
    status: 'IDLE',
    branch: 'content/seasonal-guides',
    tokens_used: 33_800,
    tokens_limit: 200_000,
    has_browser_lease: false,
    preview: 'Generated 4 structured technical maintenance checklists with schema markup',
    spoken: 'Four technical checklists committed and linted.',
  },
  {
    name: 'aim-youtube',
    vessel: 'agy',
    badge: 'AGY',
    status: 'THINKING',
    branch: 'feat/chapter-sop-pipeline',
    tokens_used: 129_000,
    tokens_limit: 1_000_000,
    has_browser_lease: false,
    preview: 'Extracting chapter timestamps & code snippets into structured SOP markdown',
    spoken: 'Video transcript synthesis in progress.',
    thinking_activity: {
      tool_call: '● Read(/workspace/aim-youtube/pipeline/extract_chapters.py)',
      step_progress: '3/5 steps',
      thought_preview: 'Validating timestamp chapter boundaries and fenced code blocks before writing SOP guide...',
      elapsed: '14s',
      checklist: [
        { status: 'done', title: 'Fetch watch-page metadata and chapter markers' },
        { status: 'done', title: 'Normalize speaker segments and code blocks' },
        { status: 'in_progress', title: 'Verify chapter SOP schema and markdown links' },
        { status: 'pending', title: 'Run unit tests and export mega-guide artifact' },
        { status: 'pending', title: 'Update workspace memory index' },
      ],
    },
  },
  {
    name: 'leaddeeds-motion-vault',
    vessel: 'opencode',
    badge: 'OC',
    status: 'IDLE',
    branch: 'main',
    os_mode: 'joshua-vessel',
    controlled_memory: true,
    model: 'deepseek/deepseek-v4-flash',
    model_short: 'deepseek-v4-flash',
    tokens_used: 184_000,
    tokens_limit: 1_000_000,
    vessel_meta: {
      vessel_name: 'Concierge Vessel Seat',
      template: 'concierge',
      context_window: 1_000_000,
      warn_tokens: 300_000,
      cliff_tokens: 500_000,
      two_tier_autonomy: true,
      gen_number: 3,
      handoff_armed: false,
      message_count: 42,
      wiki_page_count: 9,
      default_harness: 'opencode',
      default_provider: 'deepseek',
    },
    has_browser_lease: false,
    preview: 'Controlled Autopilot Seat (GEN #3 · OpenCode + DeepSeek) — profile.md & 9 wiki pages synced automatically',
    spoken: 'Concierge vessel seat generation three is active with automatic memory consolidation.',
  },
  {
    name: 'tbsoftwash-academy',
    vessel: 'grok',
    badge: 'GROK',
    status: 'IDLE',
    branch: 'main',
    tokens_used: 49_200,
    tokens_limit: 256_000,
    has_browser_lease: true,
    browser_tab_id: 'tab-academy',
    preview: 'Quiz grading rubric & module progress persistence passing 38/38 Vitest specs',
    spoken: 'All thirty-eight training portal tests are green.',
  },
  {
    name: 'tbsoftwash-ai-book',
    vessel: 'codex',
    badge: 'CDX',
    status: 'IDLE',
    branch: 'draft/ch07-automation',
    tokens_used: 64_100,
    tokens_limit: 200_000,
    has_browser_lease: false,
    preview: 'Compiled Chapter 7 diagrams and cross-referenced citations',
    spoken: 'Chapter seven manuscript build succeeded.',
  },
];

function screenForUrl(url = '') {
  const u = String(url || '').toLowerCase();
  if (u.includes('youtube')) return './screens/youtube.webp';
  if (u.includes('google')) return './screens/google.webp';
  if (u.includes('joshua')) return './screens/github-joshua.webp';
  if (u.includes('academy')) return './screens/academy.webp';
  if (u.includes('softwash')) return './screens/tbsoftwash.webp';
  if (u.includes('leaddeed') || u.includes('portal')) return './screens/leaddeeds.webp';
  return './screens/github-connect.webp';
}

function buildFortyHistoryRecords() {
  const vessels = ['AGY', 'CLAUDE', 'GROK', 'OC', 'CDX'];
  const nonService = SHOWCASE_NODES.filter((n) => n.vessel !== 'service');
  const records = [];
  for (let i = 0; i < 40; i += 1) {
    const node = nonService[i % nonService.length];
    const genIdx = Math.floor(i / nonService.length) + 1;
    const v = i % 5 === 1 ? 'CLAUDE' : node.badge || vessels[i % vessels.length];
    const epoch = 1732900000 + i * 3600;
    records.push({
      id: `demo-gen-${String(i + 1).padStart(2, '0')}-${node.name}`,
      session: node.name,
      vessel: v,
      gen: `GEN #${String(genIdx).padStart(2, '0')}`,
      title: `${node.name} — ${node.preview.slice(0, 68)}`,
      turns: 4 + (i % 7),
      tokens: v === 'AGY' ? '184k (18.4%)' : '46k (23.0%)',
      compaction_count: 0,
      seal: i >= 30 ? 'LIVE WORKSPACE' : 'BLACKBOX SEALED',
      when: i >= 36 ? 'ACTIVE NOW' : '2026-11-30 18:20',
      mtime_epoch: epoch,
      is_current: i >= 29,
      log_path: `/workspace/${node.name}/session_${i + 1}.jsonl`,
      workspace_root: `/workspace/${node.name}`,
    });
  }
  return records.reverse();
}

export function createDemoState() {
  const turnsBySession = {};
  SHOWCASE_NODES.forEach((n) => {
    const primaryBody = `### ${n.name} (${n.badge})\n\n- **Branch:** \`${n.branch}\`\n- **Latest Status:** ${n.preview}\n- **Verification:** All unit & security checks green on \`127.0.0.1:8000\`.`;
    const primarySpoken = n.spoken || `${n.name} is verified and ready for your next directive.`;
    const baseTurn = {
      idx: 1,
      stamp: '14:22:10',
      user: `Inspect ${n.name} status on branch ${n.branch} and summarize next actions.`,
      tools: [
        `Read(/workspace/${n.name}/README.md)`,
        'Bash(pytest -q && npm run lint)',
      ],
      body: primaryBody,
      spoken: primarySpoken,
    };
    if (n.name === 'aim-connect') {
      baseTurn.segments = [
        {
          stamp: '14:22:10',
          tools: [`Read(/workspace/${n.name}/README.md)`],
          body: 'Checked workspace status and active branch telemetry before running the verification suite.',
          spoken: '',
        },
        {
          stamp: '14:22:18',
          tools: ['Bash(pytest -q && npm run lint)'],
          body: primaryBody,
          spoken: primarySpoken,
        },
      ];
    }
    turnsBySession[n.name] = [baseTurn];
  });

  const tabs = [
    {
      id: 'tab-connect',
      title: 'BrianV1981/aim-connect — GitHub',
      url: 'https://github.com/BrianV1981/aim-connect',
      lease: 'aim-connect',
      pinned: true,
      muted: false,
      history: ['https://github.com/BrianV1981/aim-connect'],
      histIdx: 0,
    },
    {
      id: 'tab-joshua',
      title: 'AIM Ecosystem Architecture — GitHub',
      url: 'https://github.com/BrianV1981/aim-ecosystem',
      lease: 'aim-joshua',
      pinned: false,
      muted: false,
      history: ['https://github.com/BrianV1981/aim-ecosystem'],
      histIdx: 0,
    },
    {
      id: 'tab-ld',
      title: 'Preview Deployment — 2FA Gate',
      url: 'https://portal.example.com/login',
      lease: 'aim-ld',
      pinned: false,
      muted: false,
      history: ['https://portal.example.com/login'],
      histIdx: 0,
    },
    {
      id: 'tab-academy',
      title: 'Training Academy Portal',
      url: 'https://academy.example.com',
      lease: 'tbsoftwash-academy',
      pinned: false,
      muted: false,
      history: ['https://academy.example.com'],
      histIdx: 0,
    },
    {
      id: 'tab-user-google',
      title: 'Google Search',
      url: 'https://www.google.com',
      lease: '',
      pinned: false,
      muted: false,
      history: ['https://www.google.com'],
      histIdx: 0,
    },
    {
      id: 'tab-user-youtube',
      title: 'YouTube — AI Engineering',
      url: 'https://www.youtube.com',
      lease: '',
      pinned: false,
      muted: true,
      history: ['https://www.youtube.com'],
      histIdx: 0,
    },
  ];

  const filesByPath = {
    '/workspace/aim-connect/README.md': {
      content:
        '# AIM-Connect (Interactive Demo)\n\nDual-use AI fleet cockpit: orchestrate `Claude Code`, `Codex`, `OpenCode`, `Grok`, and `Antigravity` across persistent `tmux` sessions + Co-Pilot Browser (`CDP :9222`).\n',
      language: 'markdown',
      mtime: 1733076000,
    },
    '/workspace/aim-connect/backend/harness_registry.py': {
      content:
        'HARNESS_SPECS = {\n    "agy": "Antigravity",\n    "claude": "Claude Code",\n    "grok": "Grok CLI",\n    "opencode": "OpenCode",\n    "codex": "Codex CLI",\n}\n',
      language: 'python',
      mtime: 1733076100,
    },
    '/workspace/aim-connect/.env.example': {
      content:
        'AIM_HOST=0.0.0.0\nAIM_PORT=8000\nAIM_ENABLE_HOSTED_MODULES=false\nALLOW_HTTP=false\n',
      language: 'shell',
      mtime: 1733076200,
    },
    '/workspace/aim-connect/preview-card.png': {
      content: `data:image/png;base64,${DEMO_SAMPLE_PNG_B64}`,
      language: 'image',
      is_binary: true,
      mime: 'image/png',
      mtime: 1733076300,
    },
  };

  return {
    nodeInfo: {
      app_name: 'A.I.M. Connect',
      node_label: 'DEMO SHOWCASE',
      monogram: 'AC',
      app_color: '#00FFA3',
      build_id: 'demo-v2.0.1',
      hosted_modules_enabled: false,
      peer_servers: [
        { label: 'HOME WORKSTATION', url: 'https://198.51.100.42:8443', color: '#00FFA3' },
        { label: 'CLOUD GATEWAY', url: 'https://203.0.113.88:8443', color: '#00B8FF' },
      ],
    },
    nodes: structuredClone(SHOWCASE_NODES),
    turnsBySession,
    historyRecords: buildFortyHistoryRecords(),
    recentSessions: ['aim-connect', 'aim-auditor', 'aim-ld', 'aim-joshua'],
    recentLimit: 8,
    macros: [
      { id: 'srv-1', label: 'Run Pytest', cmd: 'pytest -q\r', voiceTrigger: 'run tests', isPinned: true },
      { id: 'srv-2', label: 'Git Status', cmd: 'git status --short\r', voiceTrigger: 'git status', isPinned: true },
    ],
    tmuxSettings: {
      default_agent: 'claude',
      auto_resume_c: true,
      skip_permissions: false,
      auto_restore_on_boot: false,
      empty_save_guardrail: true,
      show_sidebar_resurrect_bar: true,
      search_paths: ['/workspace'],
    },
    browser: {
      running: true,
      headless: true,
      has_display: true,
      tabs,
      favorites: [
        {
          id: 'fav-folder-docs',
          type: 'folder',
          title: 'Docs & Repos',
          items: [
            { id: 'fav-1', type: 'bookmark', title: 'AIM-Connect GitHub', url: 'https://github.com/BrianV1981/aim-connect' },
            { id: 'fav-2', type: 'bookmark', title: 'AIM Ecosystem', url: 'https://github.com/BrianV1981/aim-ecosystem' },
          ],
        },
        { id: 'fav-google', type: 'bookmark', title: 'Google', url: 'https://www.google.com' },
        { id: 'fav-yt', type: 'bookmark', title: 'YouTube', url: 'https://www.youtube.com' },
      ],
    },
    filesByPath,
    ptyListeners: new Set(),
    browserWsListeners: new Set(),
  };
}

export function handleDemoBrowserWsCommand(state, msg = {}) {
  const tabs = state.browser.tabs;
  const targetId = msg.target_id || tabs[0]?.id || '';
  const tab = tabs.find((t) => t.id === targetId) || tabs[0];
  if (!tab) return { target_id: '', url: '', frameUrl: './screens/github-connect.webp' };

  if (msg.type === 'navigate' && msg.url) {
    let cleanUrl = String(msg.url).trim();
    if (!/^https?:\/\//i.test(cleanUrl)) cleanUrl = `https://${cleanUrl}`;
    tab.history = tab.history.slice(0, tab.histIdx + 1);
    tab.history.push(cleanUrl);
    tab.histIdx = tab.history.length - 1;
    tab.url = cleanUrl;
    tab.title = cleanUrl.replace(/^https?:\/\//, '').slice(0, 42);
  } else if (msg.type === 'back' && tab.histIdx > 0) {
    tab.histIdx -= 1;
    tab.url = tab.history[tab.histIdx];
  } else if (msg.type === 'forward' && tab.histIdx < tab.history.length - 1) {
    tab.histIdx += 1;
    tab.url = tab.history[tab.histIdx];
  }

  return {
    target_id: tab.id,
    url: tab.url,
    frameUrl: screenForUrl(tab.url),
  };
}

function buildFleetPayload(state) {
  const sorted = [...state.nodes].sort((a, b) => a.name.localeCompare(b.name));
  const fleet = sorted.map((n) => {
    const pct = n.tokens_limit > 0 ? Number(((n.tokens_used / n.tokens_limit) * 100).toFixed(1)) : 0;
    return {
      session_name: n.name,
      vessel: n.vessel,
      status: n.status,
      command: n.vessel === 'service' ? 'uvicorn' : n.vessel,
      path: `/workspace/${n.name}`,
      repo_name: n.name,
      branch: n.branch,
      is_worktree:
        n.os_mode !== 'joshua-vessel' &&
        (n.branch.startsWith('fix/') || n.branch.startsWith('feat/')),
      os_mode: n.os_mode || (n.vessel === 'service' ? 'standard' : 'joshua'),
      controlled_memory: Boolean(n.controlled_memory),
      is_joshua_enabled: n.vessel !== 'service',
      is_upstream_kernel: n.name === 'aim-joshua',
      vessel_meta: n.vessel_meta || null,
      model: n.model || '',
      model_short: n.model_short || '',
      model_label: n.model_label || '',
      effort_label: n.effort_label || '',
      background_tasks: Array.isArray(n.background_tasks) ? n.background_tasks : [],
      tokens_used: n.tokens_used,
      tokens_limit: n.tokens_limit,
      context_pct: pct,
      compaction_count: 0,
      tier:
        n.os_mode === 'joshua-vessel'
          ? n.tokens_used >= (n.vessel_meta?.cliff_tokens || 500_000)
            ? 'critical'
            : n.tokens_used >= (n.vessel_meta?.warn_tokens || 300_000) || n.vessel_meta?.handoff_armed
              ? 'warning'
              : 'normal'
          : pct >= 28
            ? 'critical'
            : pct >= 22
              ? 'warning'
              : 'normal',
      preview: n.preview,
      thinking_activity: n.status === 'THINKING' ? n.thinking_activity || null : null,
      spoken_summary: n.spoken || '',
      turn_digest: `demo-${n.name}`,
      has_browser_lease: Boolean(n.has_browser_lease),
      browser_tab_id: n.browser_tab_id || '',
      browser_waiting_for_human: n.browser_waiting_for_human || null,
      gate_info: n.gate_info || null,
      in_copy_mode: false,
      window_count: n.window_count || 1,
      pane_count: n.pane_count || 1,
      panes: [
        {
          session_name: n.name,
          window_index: 0,
          window_name: 'main',
          pane_index: 0,
          target: `${n.name}:0.0`,
          command: n.vessel === 'service' ? 'uvicorn' : n.vessel,
          path: `/workspace/${n.name}`,
          vessel: n.vessel,
          status: n.status,
          preview: n.preview,
          thinking_activity: n.status === 'THINKING' ? n.thinking_activity || null : null,
          gate_info: n.gate_info || null,
        },
      ],
    };
  });
  return {
    sessions: sorted.map((n) => n.name),
    fleet,
    panes: fleet.flatMap((f) => f.panes),
  };
}

export async function handleDemoApiRequest(state, rawUrl, method = 'GET', bodyObj = null) {
  const parsed = new URL(rawUrl, 'https://demo.example.com');
  const path = parsed.pathname;
  const m = String(method || 'GET').toUpperCase();

  if (path === '/api/health') {
    return { status: 200, body: { status: 'ok', service: 'aim-connect', hosted_modules_enabled: false } };
  }
  if (path === '/api/diagnostics/client-error' && m === 'POST') {
    return { status: 200, body: { ok: true, event_id: 'demo-crash' } };
  }
  if (path === '/api/node-info') {
    if (m === 'PUT' && bodyObj) {
      state.nodeInfo = { ...state.nodeInfo, ...bodyObj };
    }
    return { status: 200, body: state.nodeInfo };
  }
  if (path === '/api/auth') {
    return { status: 200, body: { api_token: DEMO_TOKEN, build_id: state.nodeInfo.build_id } };
  }
  if (path === '/api/logout') {
    return { status: 200, body: { message: 'Logged out' } };
  }
  if (path === '/api/webauthn/status') {
    return {
      status: 200,
      body: {
        has_credentials: true,
        credentials: [{ id: 'demo-passkey-1', name: 'Operator Hardware Passkey', created_at: '2026-11-28' }],
      },
    };
  }
  if (path === '/api/settings/e2ee') {
    return { status: 200, body: { enabled: true, configured: true } };
  }
  if (path === '/api/sessions' && m === 'GET') {
    return { status: 200, body: buildFleetPayload(state) };
  }
  if (path === '/api/sessions' && m === 'POST') {
    const name = String(bodyObj?.name || 'new-session').replace(/[^a-zA-Z0-9_-]+/g, '-');
    const agent = String(bodyObj?.agent || 'claude').toLowerCase();
    const badgeMap = { agy: 'AGY', claude: 'CLAUDE', grok: 'GROK', opencode: 'OC', codex: 'CDX' };
    if (!state.nodes.some((n) => n.name === name)) {
      state.nodes.push({
        name,
        vessel: badgeMap[agent] ? agent : 'claude',
        badge: badgeMap[agent] || 'CLAUDE',
        status: 'IDLE',
        branch: 'main',
        tokens_used: 4_200,
        tokens_limit: 200_000,
        has_browser_lease: false,
        preview: `Spawned ${name} (${agent}) in interactive demo`,
        spoken: `${name} spawned and ready.`,
      });
      state.turnsBySession[name] = [];
    }
    return { status: 200, body: { status: 'created', session: name } };
  }
  if (path.startsWith('/api/sessions/') && path.endsWith('/live-turns')) {
    const sess = decodeURIComponent(path.split('/')[3] || 'aim-connect');
    const node = state.nodes.find((n) => n.name === sess);
    const turns = state.turnsBySession[sess] || [];
    return {
      status: 200,
      body: {
        session: sess,
        vessel: node?.badge || 'AGY',
        source: `/workspace/${sess}/transcript.jsonl`,
        turn_count: turns.length,
        turns,
      },
    };
  }
  if (path.startsWith('/api/sessions/') && path.endsWith('/slash-commands')) {
    return {
      status: 200,
      body: {
        commands: [
          { cmd: '/compact', kind: 'builtin', description: 'Compact conversation context', source: 'claude' },
          { cmd: '/model', kind: 'builtin', description: 'Switch active AI model', source: 'claude' },
          { cmd: '/resume', kind: 'builtin', description: 'Resume saved conversation', source: 'claude' },
          { cmd: '/cost', kind: 'builtin', description: 'Show session token usage', source: 'claude' },
          { cmd: '/new', kind: 'builtin', description: 'Start a fresh conversation', source: 'agy' },
        ],
      },
    };
  }
  if (path.startsWith('/api/sessions/') && path.endsWith('/mode')) {
    const sessName = decodeURIComponent(path.split('/')[3] || '').trim();
    const targetNode = state.nodes.find((n) => n.name === sessName);
    if (!targetNode || targetNode.vessel === 'service') {
      return { status: 404, body: { detail: `Session '${sessName}' not found.` } };
    }
    const isUpstream = sessName === 'aim-joshua';
    if (m === 'GET') {
      const isV = targetNode.os_mode === 'joshua-vessel';
      return {
        status: 200,
        body: {
          ok: true,
          changed: false,
          session_name: sessName,
          previous_mode: isV ? 'vessel' : 'developer',
          mode: isV ? 'vessel' : 'developer',
          auto_memory: isV,
          mode_label: isV ? 'Auto Memory Mode' : 'Developer GitOps Mode',
          template: isV ? targetNode.vessel_meta?.template || 'personal' : null,
          vessel_name: isV ? targetNode.vessel_meta?.vessel_name || sessName : null,
          workspace_dir: `/workspace/${sessName}`,
          is_upstream_kernel: isUpstream,
          has_developer_snapshot: true,
          has_conversations_db: isV,
          has_memory_wiki: true,
          os_mode: isV ? 'joshua-vessel' : 'joshua',
          controlled_memory: isV,
          vessel_meta: isV ? targetNode.vessel_meta : null,
        },
      };
    }
    if (m === 'POST') {
      if (isUpstream) {
        return {
          status: 409,
          body: {
            ok: false,
            is_upstream_kernel: true,
            detail: "Upstream 'aim-joshua' kernel repository must remain in Developer GitOps Mode.",
          },
        };
      }
      const reqTarget = String(bodyObj?.target || 'toggle').trim().toLowerCase();
      const prevIsV = targetNode.os_mode === 'joshua-vessel';
      const nextIsV =
        reqTarget === 'toggle'
          ? !prevIsV
          : ['auto', 'vessel', 'easy', 'on'].includes(reqTarget);
      const tpl = String(bodyObj?.template || targetNode.vessel_meta?.template || 'personal')
        .trim()
        .toLowerCase();
      targetNode.os_mode = nextIsV ? 'joshua-vessel' : 'joshua';
      targetNode.controlled_memory = nextIsV;
      if (nextIsV) {
        targetNode.tokens_limit = 1_000_000;
        targetNode.vessel_meta = targetNode.vessel_meta || {
          vessel_name: `${sessName} Vessel`,
          template: ['personal', 'concierge', 'analyst'].includes(tpl) ? tpl : 'personal',
          context_window: 1_000_000,
          warn_tokens: 300_000,
          cliff_tokens: 500_000,
          two_tier_autonomy: true,
          gen_number: 1,
          handoff_armed: false,
          message_count: 12,
          wiki_page_count: 4,
          default_harness: 'opencode',
          default_provider: 'deepseek',
        };
      }
      return {
        status: 200,
        body: {
          ok: true,
          changed: prevIsV !== nextIsV,
          session_name: sessName,
          previous_mode: prevIsV ? 'vessel' : 'developer',
          mode: nextIsV ? 'vessel' : 'developer',
          auto_memory: nextIsV,
          mode_label: nextIsV ? 'Auto Memory Mode' : 'Developer GitOps Mode',
          template: nextIsV ? targetNode.vessel_meta.template : null,
          vessel_name: nextIsV ? targetNode.vessel_meta.vessel_name : null,
          workspace_dir: `/workspace/${sessName}`,
          is_upstream_kernel: false,
          has_developer_snapshot: true,
          has_conversations_db: nextIsV,
          has_memory_wiki: true,
          os_mode: targetNode.os_mode,
          controlled_memory: nextIsV,
          vessel_meta: nextIsV ? targetNode.vessel_meta : null,
        },
      };
    }
  }
  if (path.startsWith('/api/sessions/') && path.endsWith('/exit-copy-mode')) {
    return { status: 200, body: { status: 'ok' } };
  }
  if (path.startsWith('/api/sessions/') && m === 'PATCH') {
    const oldName = decodeURIComponent(path.split('/')[3] || '').trim();
    const newName = String(bodyObj?.new_name || '').trim();
    const validRe = /^[a-zA-Z0-9_-]{1,64}$/;
    if (!validRe.test(oldName) || !validRe.test(newName)) {
      return {
        status: 400,
        body: { detail: 'Invalid session name. Use only letters, numbers, hyphens, underscores (max 64 chars).' },
      };
    }
    if (oldName === 'aim-connect-workspace' || newName === 'aim-connect-workspace') {
      return {
        status: 400,
        body: { detail: "Cannot rename protected system session 'aim-connect-workspace'." },
      };
    }
    const targetNode = state.nodes.find((n) => n.name === oldName);
    if (!targetNode) {
      return { status: 404, body: { detail: `Session '${oldName}' not found.` } };
    }
    if (oldName === newName) {
      return {
        status: 200,
        body: {
          status: 'success',
          old_name: oldName,
          new_name: newName,
          renamed: false,
          migrated: { recent_sessions: 0, pane_sessions: 0, browser_leases: 0 },
        },
      };
    }
    if (state.nodes.some((n) => n.name === newName)) {
      return { status: 409, body: { detail: `Session '${newName}' already exists.` } };
    }
    targetNode.name = newName;
    if (Object.prototype.hasOwnProperty.call(state.turnsBySession, oldName)) {
      state.turnsBySession[newName] = state.turnsBySession[oldName];
      delete state.turnsBySession[oldName];
    }
    return {
      status: 200,
      body: {
        status: 'success',
        old_name: oldName,
        new_name: newName,
        renamed: true,
        migrated: { recent_sessions: 0, pane_sessions: 0, browser_leases: 0 },
      },
    };
  }
  if (path.startsWith('/api/sessions/') && m === 'DELETE') {
    const sess = decodeURIComponent(path.split('/')[3] || '');
    state.nodes = state.nodes.filter((n) => n.name !== sess);
    return { status: 200, body: { status: 'success' } };
  }
  if (path === '/api/sessions/history') {
    const filterSess = parsed.searchParams.get('session') || '';
    const counts = {};
    state.historyRecords.forEach((r) => {
      counts[r.session] = (counts[r.session] || 0) + 1;
    });
    const records = filterSess
      ? state.historyRecords.filter((r) => r.session === filterSess)
      : state.historyRecords;
    return { status: 200, body: { session: filterSess, total: state.historyRecords.length, counts_by_project: counts, records } };
  }
  if (path.startsWith('/api/sessions/history/') && path.endsWith('/turns')) {
    const recId = decodeURIComponent(path.split('/')[4] || '');
    const rec = state.historyRecords.find((r) => r.id === recId) || state.historyRecords[0];
    return {
      status: 200,
      body: {
        record: rec,
        turn_count: 2,
        turns: [
          {
            idx: 1,
            stamp: '14:05:00',
            operator: `Execute TDD verification on ${rec?.session || 'aim-connect'}.`,
            tool: 'Read(README.md) · Bash(pytest -q)',
            agent: `Completed full verification for **${rec?.session || 'aim-connect'}** (${rec?.vessel || 'AGY'}).`,
          },
          {
            idx: 2,
            stamp: '14:12:30',
            operator: 'Seal handoff checkpoint.',
            tool: 'Write(HANDOFF.md)',
            agent: 'Updated tactical state and sealed generation record cleanly.',
          },
        ],
      },
    };
  }
  if (path === '/api/recent-sessions') {
    if (m === 'POST' && bodyObj?.session) {
      state.recentSessions = [
        bodyObj.session,
        ...state.recentSessions.filter((s) => s !== bodyObj.session),
      ].slice(0, 30);
    }
    return {
      status: 200,
      body: {
        limit: state.recentLimit,
        sessions: state.recentSessions.slice(0, state.recentLimit),
      },
    };
  }
  if (path === '/api/recent-sessions/settings') {
    state.recentLimit = Math.max(3, Math.min(30, Number(bodyObj?.limit) || 8));
    return {
      status: 200,
      body: { limit: state.recentLimit, sessions: state.recentSessions.slice(0, state.recentLimit) },
    };
  }
  if (path === '/api/macros') {
    if (m === 'POST' && Array.isArray(bodyObj?.macros)) {
      state.macros = bodyObj.macros;
      return { status: 200, body: { status: 'success' } };
    }
    return { status: 200, body: state.macros };
  }
  if (path === '/api/tmux/settings') {
    if (m === 'PUT' && bodyObj) {
      state.tmuxSettings = { ...state.tmuxSettings, ...bodyObj };
    }
    return {
      status: 200,
      body: {
        settings: state.tmuxSettings,
        resurrect: {
          installed: true,
          active_session_count: state.nodes.length,
          saved_session_count: 6,
          last_saved_at: 1733072400,
          should_warn: false,
          warning_message: '',
        },
        host_status: {
          is_wsl: true,
          wsl_idle_timeout_configured: true,
          windows_startup_installed: true,
          windows_onstart_task_installed: true,
          windows_onstart_task_name: 'AIM-Connect-WSL-Boot',
          wsl_keepalive_running: true,
          wsl_always_on_enabled: true,
          systemd_boot_unit_installed: true,
          systemd_supervised_installed: true,
          cli_enable_cmd: './scripts/wsl-keepalive.sh on',
          cli_onstart_cmd: './scripts/wsl-keepalive.sh on --onstart',
          cli_disable_cmd: './scripts/wsl-keepalive.sh off',
        },
      },
    };
  }
  if (path === '/api/tmux/resurrect/snapshot') {
    return {
      status: 200,
      body: {
        installed: true,
        has_snapshot: true,
        last_saved_at: 1733072400,
        supervised_systemd: true,
        active_session_count: state.nodes.length,
        saved_session_count: 5,
        agent_pane_count: 5,
        exact_pane_count: 5,
        sessions: [
          { session_name: 'aim-connect', active: true, window_count: 1, pane_count: 1, cwd: '/workspace/aim-connect', agents: ['agy'], agent_pane_count: 1, exact_pane_count: 1 },
          { session_name: 'aim-auditor', active: true, window_count: 1, pane_count: 1, cwd: '/workspace/aim-auditor', agents: ['claude'], agent_pane_count: 1, exact_pane_count: 1 },
          { session_name: 'aim-ld', active: true, window_count: 1, pane_count: 1, cwd: '/workspace/aim-ld', agents: ['claude'], agent_pane_count: 1, exact_pane_count: 1 },
          { session_name: 'aim-joshua', active: false, window_count: 1, pane_count: 1, cwd: '/workspace/aim-joshua', agents: ['grok'], agent_pane_count: 1, exact_pane_count: 1 },
          { session_name: 'aim-tbsoftwash', active: false, window_count: 1, pane_count: 1, cwd: '/workspace/aim-tbsoftwash', agents: ['opencode'], agent_pane_count: 1, exact_pane_count: 1 },
        ],
      },
    };
  }
  if (path === '/api/tmux/resurrect/save') {
    return {
      status: 200,
      body: {
        status: 'saved',
        active_session_count: state.nodes.length,
        saved_session_count: state.nodes.length,
        agent_pane_count: 11,
        exact_pane_count: 11,
      },
    };
  }
  if (path === '/api/tmux/resurrect/restore' || path === '/api/tmux/resurrect/restore-selected') {
    const sel = Array.isArray(bodyObj?.sessions) ? bodyObj.sessions : [];
    return {
      status: 200,
      body: {
        status: 'restoring',
        bootstrapped_daemon: false,
        restored_sessions: sel,
        restored_session_count: sel.length || 5,
        agent_pane_count: sel.length || 5,
        exact_pane_count: sel.length || 5,
      },
    };
  }
  if (path === '/api/projects/repos') {
    return {
      status: 200,
      body: {
        repos: state.nodes
          .filter((n) => n.vessel !== 'service')
          .map((n) => ({
            name: n.name,
            session_name: n.name,
            path: `/workspace/${n.name}`,
            short_path: `~/repos/${n.name}`,
            active: true,
          })),
      },
    };
  }
  if (path === '/api/browser/status') {
    return {
      status: 200,
      body: {
        running: state.browser.running,
        headless: state.browser.headless,
        has_display: state.browser.has_display,
        clean_signin: { active: false, pid: 0, url: '' },
        tabs: state.browser.tabs.map(({ history, histIdx, ...rest }) => rest),
        favorites: state.browser.favorites,
        hud: null,
      },
    };
  }
  if (path === '/api/browser/start') {
    state.browser.running = true;
    return { status: 200, body: { status: 'started', running: true, tabs: state.browser.tabs } };
  }
  if (path === '/api/browser/stop') {
    state.browser.running = false;
    return { status: 200, body: { status: 'stopped', running: false } };
  }
  if (path === '/api/browser/tabs' && m === 'POST') {
    const url = bodyObj?.url || 'https://www.google.com';
    const id = `tab-${Date.now().toString(36)}`;
    const newTab = { id, title: url.replace(/^https?:\/\//, ''), url, lease: '', history: [url], histIdx: 0 };
    state.browser.tabs.push(newTab);
    return { status: 200, body: { tab: newTab, tabs: state.browser.tabs } };
  }
  if (path.startsWith('/api/browser/tabs/') && path.endsWith('/mute') && m === 'POST') {
    const tid = decodeURIComponent(path.split('/')[4] || '');
    const target = state.browser.tabs.find((t) => t.id === tid);
    if (!target) return { status: 404, body: { detail: 'Tab not found' } };
    const nextMuted = bodyObj?.muted === undefined || bodyObj?.muted === null ? !Boolean(target.muted) : Boolean(bodyObj.muted);
    target.muted = nextMuted;
    return { status: 200, body: { target_id: tid, muted: nextMuted, applied: true, media_count: 0 } };
  }
  if (path.startsWith('/api/browser/tabs/') && path.endsWith('/pin') && m === 'POST') {
    const tid = decodeURIComponent(path.split('/')[4] || '');
    const target = state.browser.tabs.find((t) => t.id === tid);
    if (!target) return { status: 404, body: { detail: 'Tab not found' } };
    const nextPinned = bodyObj?.pinned === undefined || bodyObj?.pinned === null ? !Boolean(target.pinned) : Boolean(bodyObj.pinned);
    target.pinned = nextPinned;
    state.browser.tabs = [
      ...state.browser.tabs.filter((t) => t.pinned),
      ...state.browser.tabs.filter((t) => !t.pinned),
    ];
    return { status: 200, body: { target_id: tid, pinned: nextPinned, tabs: state.browser.tabs } };
  }
  if (path.startsWith('/api/browser/tabs/') && path.endsWith('/reload') && m === 'POST') {
    const tid = decodeURIComponent(path.split('/')[4] || '');
    return { status: 200, body: { target_id: tid, reloaded: true } };
  }
  if (path.startsWith('/api/browser/tabs/') && path.endsWith('/duplicate') && m === 'POST') {
    const tid = decodeURIComponent(path.split('/')[4] || '');
    const srcTab = state.browser.tabs.find((t) => t.id === tid) || state.browser.tabs[0];
    const dup = {
      id: `tab-dup-${Date.now().toString(36)}`,
      title: srcTab?.title || 'New Tab',
      url: srcTab?.url || 'about:blank',
      lease: '',
      pinned: false,
      muted: Boolean(state.browser.settings?.mute_new_tabs),
      history: [srcTab?.url || 'about:blank'],
      histIdx: 0,
    };
    state.browser.tabs.push(dup);
    return { status: 200, body: { tab: dup, tabs: state.browser.tabs } };
  }
  if (path === '/api/browser/tabs/order' && m === 'POST') {
    const order = Array.isArray(bodyObj?.order) ? bodyObj.order : [];
    if (order.length) {
      const rank = new Map(order.map((id, i) => [id, i]));
      state.browser.tabs.sort((a, b) => (rank.get(a.id) ?? 999) - (rank.get(b.id) ?? 999));
    }
    return { status: 200, body: { tabs: state.browser.tabs } };
  }
  if (path === '/api/browser/tabs/close-all' && m === 'POST') {
    const keepPinned = bodyObj?.keep_pinned !== false;
    state.browser.tabs = keepPinned ? state.browser.tabs.filter((t) => t.pinned) : [];
    return { status: 200, body: { running: state.browser.running, tabs: state.browser.tabs } };
  }
  if (path === '/api/browser/settings') {
    if (!state.browser.settings) {
      state.browser.settings = {
        download_dir: '',
        default_download_dir: '~/Downloads/aim-browser',
        effective_download_dir: '~/Downloads/aim-browser',
        default_new_tab_url: 'about:blank',
        mute_new_tabs: false,
        idle_shutdown_minutes: 0,
        screencast_quality: 'balanced',
        auto_control_operator_tabs: true,
      };
    }
    if (m === 'PUT' && bodyObj) {
      if (bodyObj.download_dir !== undefined) {
        state.browser.settings.download_dir = String(bodyObj.download_dir || '');
        state.browser.settings.effective_download_dir = state.browser.settings.download_dir || state.browser.settings.default_download_dir;
      }
      if (bodyObj.default_new_tab_url !== undefined) state.browser.settings.default_new_tab_url = String(bodyObj.default_new_tab_url || 'about:blank');
      if (bodyObj.mute_new_tabs !== undefined) state.browser.settings.mute_new_tabs = Boolean(bodyObj.mute_new_tabs);
      if (bodyObj.idle_shutdown_minutes !== undefined) state.browser.settings.idle_shutdown_minutes = Number(bodyObj.idle_shutdown_minutes) || 0;
      if (bodyObj.screencast_quality !== undefined) state.browser.settings.screencast_quality = String(bodyObj.screencast_quality || 'balanced');
      if (bodyObj.auto_control_operator_tabs !== undefined) state.browser.settings.auto_control_operator_tabs = Boolean(bodyObj.auto_control_operator_tabs);
    }
    return { status: 200, body: state.browser.settings };
  }
  if (path.startsWith('/api/browser/tabs/') && m === 'DELETE') {
    const tid = decodeURIComponent(path.split('/')[4] || '');
    state.browser.tabs = state.browser.tabs.filter((t) => t.id !== tid);
    return { status: 200, body: { tabs: state.browser.tabs } };
  }
  if (path === '/api/browser/favorites' && m === 'POST') {
    const fav = {
      id: `fav-${Date.now().toString(36)}`,
      type: 'bookmark',
      title: bodyObj?.title || 'Bookmark',
      url: bodyObj?.url || 'https://example.com',
    };
    if (bodyObj?.folder_id) {
      const folder = state.browser.favorites.find((f) => f.id === bodyObj.folder_id && f.type === 'folder');
      if (folder) folder.items.push(fav);
      else state.browser.favorites.push(fav);
    } else {
      state.browser.favorites.push(fav);
    }
    return { status: 200, body: { favorites: state.browser.favorites } };
  }
  if (path === '/api/browser/favorites/folders' && m === 'POST') {
    state.browser.favorites.push({
      id: `folder-${Date.now().toString(36)}`,
      type: 'folder',
      title: bodyObj?.title || 'New Folder',
      items: [],
    });
    return { status: 200, body: { favorites: state.browser.favorites } };
  }
  if (path === '/api/browser/favorites/order' && m === 'POST') {
    return { status: 200, body: { favorites: state.browser.favorites } };
  }
  if (path.startsWith('/api/browser/favorites/') && m === 'DELETE') {
    const fid = decodeURIComponent(path.split('/')[4] || '');
    state.browser.favorites = state.browser.favorites
      .filter((f) => f.id !== fid)
      .map((f) => (f.type === 'folder' ? { ...f, items: (f.items || []).filter((i) => i.id !== fid) } : f));
    return { status: 200, body: { favorites: state.browser.favorites } };
  }
  if (path.startsWith('/api/browser/leases/') && path.endsWith('/clear-human')) {
    const node = state.nodes.find((n) => n.name === 'aim-ld');
    if (node) {
      node.browser_waiting_for_human = null;
      node.status = 'IDLE';
    }
    return { status: 200, body: { status: 'cleared' } };
  }
  if (path.startsWith('/api/browser/leases/') && m === 'DELETE') {
    const leaseName = decodeURIComponent(path.split('/')[4] || '');
    for (const t of state.browser.tabs) {
      if (t.lease === leaseName) t.lease = '';
    }
    return { status: 200, body: { released: leaseName, tabs: state.browser.tabs } };
  }
  if (path === '/api/browser/telemetry/clear' && m === 'POST') {
    return { status: 200, body: { cleared: true } };
  }
  if (path === '/api/browser/diagnostics/save' && m === 'POST') {
    return { status: 200, body: { saved: true, path: '/workspace/aim-connect/browser-diagnostics.json' } };
  }
  if (path === '/api/browser/upload-staging' && m === 'POST') {
    return { status: 200, body: { path: '/workspace/aim-connect/staged-upload.png', filename: 'staged-upload.png' } };
  }
  if (path === '/api/browser/host-window' && m === 'POST') {
    return { status: 200, body: { opened: true, demo: true } };
  }
  if (path === '/api/browser/clean-signin' && m === 'POST') {
    return { status: 200, body: { active: false, demo: true, message: 'Clean Sign-In requires a live host desktop display.' } };
  }
  if (path === '/api/browser/clean-signin/resume' && m === 'POST') {
    return { status: 200, body: { running: true, tabs: state.browser.tabs } };
  }
  if (path.startsWith('/api/browser/downloads/') && m === 'GET') {
    return { status: 200, body: { ok: true, demo: true } };
  }
  if (path === '/api/browser/downloads') {
    return { status: 200, body: { downloads: [] } };
  }
  if (path === '/api/browser/screenshot' || path === '/api/browser/screenshot/save') {
    return {
      status: 200,
      body: {
        filename: 'demo-capture.webp',
        path: '/workspace/aim-connect/demo-capture.webp',
        dims: '1280x800',
        url: 'https://github.com/BrianV1981/aim-connect',
        full_page: false,
      },
    };
  }
  if (path === '/api/workspace/context') {
    const sess = parsed.searchParams.get('session') || 'aim-connect';
    const root = `/workspace/${sess}`;
    const targetNode = state.nodes.find((n) => n.name === sess);
    const isVessel = targetNode?.os_mode === 'joshua-vessel';
    if (!state.filesByPath[`${root}/README.md`]) {
      state.filesByPath[`${root}/README.md`] = {
        content: `# ${sess}\n\nInteractive showcase workspace for **${sess}**.\n`,
        language: 'markdown',
        mtime: 1733076000,
      };
    }
    if (isVessel) {
      if (!state.filesByPath[`${root}/VESSEL.md`]) {
        state.filesByPath[`${root}/VESSEL.md`] = {
          content: `# ${sess} — Vessel Capability Card\n\n- **Mode:** Controlled Autopilot (\`--mode vessel\`)\n- **Runtime:** OpenCode + DeepSeek API\n- **Baton-Relay:** 300k warn / 500k auto-rollover (no manual \`/handoff\` or \`/wiki\`)\n`,
          language: 'markdown',
          mtime: 1733076000,
        };
      }
      if (!state.filesByPath[`${root}/profile.md`]) {
        state.filesByPath[`${root}/profile.md`] = {
          content: `# Operator Profile\n\n- **Focus:** Controlled autopilot concierge seat\n- **Autonomy:** Two-Tier guardrails enabled\n`,
          language: 'markdown',
          mtime: 1733076000,
        };
      }
    }
    const brainFiles = isVessel
      ? [
          { label: 'VESSEL.md', category: 'vessel', path: `${root}/VESSEL.md`, exists: true },
          { label: 'profile.md', category: 'profile', path: `${root}/profile.md`, exists: true },
          { label: 'README.md', category: 'readme', path: `${root}/README.md`, exists: true },
        ]
      : [{ label: 'README.md', category: 'readme', path: `${root}/README.md`, exists: true }];
    return {
      status: 200,
      body: {
        session: sess,
        pane_path: root,
        repo_root: root,
        main_repo_root: root,
        os_mode: isVessel ? 'joshua-vessel' : 'joshua',
        controlled_memory: isVessel,
        vessel_meta: targetNode?.vessel_meta || null,
        brain_files: brainFiles,
      },
    };
  }
  if (path === '/api/files') {
    const dir = parsed.searchParams.get('path') || '/workspace/aim-connect';
    const entries = Object.keys(state.filesByPath)
      .filter((k) => k.startsWith(`${dir}/`))
      .map((k) => {
        const rest = k.slice(dir.length + 1);
        const first = rest.split('/')[0];
        const isDir = rest.includes('/');
        return {
          name: first,
          path: `${dir}/${first}`,
          is_dir: isDir,
          size: isDir ? 0 : state.filesByPath[k].content.length,
        };
      });
    const dedup = Array.from(new Map(entries.map((e) => [e.path, e])).values());
    return { status: 200, body: { path: dir, current_path: dir, parent_path: '/workspace', items: dedup } };
  }
  if (path === '/api/file/raw' && m === 'GET') {
    const fpath = parsed.searchParams.get('path') || '/workspace/aim-connect/preview-card.png';
    const entry = state.filesByPath[fpath];
    if (entry?.is_binary && typeof entry.content === 'string' && entry.content.startsWith('data:')) {
      return { status: 200, rawDataUrl: entry.content, contentType: entry.mime || 'image/png', body: {} };
    }
    return {
      status: 200,
      rawText: typeof entry?.content === 'string' ? entry.content : '',
      contentType: 'text/plain; charset=utf-8',
      body: {},
    };
  }
  if (path === '/api/file/download' && m === 'GET') {
    const fpath = parsed.searchParams.get('path') || '/workspace/aim-connect/README.md';
    const entry = state.filesByPath[fpath];
    return {
      status: 200,
      rawText: typeof entry?.content === 'string' ? entry.content : '',
      contentType: 'application/octet-stream',
      body: {},
    };
  }
  if (path === '/api/file/image/save' && m === 'POST') {
    const fpath = String(bodyObj?.path || '/workspace/aim-connect/preview-card.png');
    const saveAsCopy = Boolean(bodyObj?.save_as_copy);
    const outPath = saveAsCopy ? fpath.replace(/(\.[^.]+)?$/, '-markup$1') : fpath;
    const dataUrl = String(bodyObj?.data_url || `data:image/png;base64,${DEMO_SAMPLE_PNG_B64}`);
    const mtime = Date.now() / 1000;
    state.filesByPath[outPath] = { content: dataUrl, language: 'image', is_binary: true, mime: 'image/png', mtime };
    return { status: 200, body: { path: outPath, mtime, saved: true } };
  }
  if (path === '/api/file/rename' && m === 'POST') {
    const oldPath = String(bodyObj?.path || '');
    const newPath = String(bodyObj?.new_path || '');
    if (oldPath && newPath && state.filesByPath[oldPath]) {
      state.filesByPath[newPath] = state.filesByPath[oldPath];
      delete state.filesByPath[oldPath];
    }
    return { status: 200, body: { old_path: oldPath, new_path: newPath || oldPath } };
  }
  if (path === '/api/file/duplicate' && m === 'POST') {
    const srcPath = String(bodyObj?.path || '');
    const copyPath = srcPath.replace(/(\.[^.]+)?$/, '-copy$1');
    if (srcPath && state.filesByPath[srcPath]) {
      state.filesByPath[copyPath] = { ...state.filesByPath[srcPath], mtime: Date.now() / 1000 };
    }
    return { status: 200, body: { path: copyPath } };
  }
  if (path === '/api/file/view-ticket' && m === 'POST') {
    const fpath = String(bodyObj?.path || '/workspace/aim-connect/README.md');
    const q = encodeURIComponent(fpath);
    return { status: 200, body: { url: `/api/file/view?path=${q}`, local_view_url: `/api/file/view?path=${q}` } };
  }
  if (path === '/api/file/view' && m === 'GET') {
    return { status: 200, rawText: '<html><body><p>Demo file preview</p></body></html>', contentType: 'text/html', body: {} };
  }
  if (path === '/api/file/reveal' && m === 'POST') {
    const fpath = String(bodyObj?.path || '/workspace/aim-connect/README.md');
    const winPath = `\\\\wsl.localhost\\Ubuntu${fpath.replace(/\//g, '\\')}`;
    return {
      status: 200,
      body: { revealed: true, method: 'explorer.exe', linux_path: fpath, windows_path: winPath, demo: true },
    };
  }
  if (path === '/api/file/stat' && m === 'GET') {
    const fpath = parsed.searchParams.get('path') || '/workspace/aim-connect/README.md';
    const entry = state.filesByPath[fpath] || {
      content: `# ${fpath.split('/').pop()}\n`,
      language: 'markdown',
      mtime: 1733076000,
    };
    const size = typeof entry.content === 'string' ? entry.content.length : 0;
    return { status: 200, body: { path: fpath, mtime: entry.mtime || 1733076000, size_bytes: size } };
  }
  if (path === '/api/file' && m === 'GET') {
    const fpath = parsed.searchParams.get('path') || '/workspace/aim-connect/README.md';
    const entry = state.filesByPath[fpath] || {
      content: `# ${fpath.split('/').pop()}\n`,
      language: 'markdown',
      mtime: 1733076000,
    };
    return { status: 200, body: { path: fpath, ...entry } };
  }
  if (path === '/api/file' && m === 'PUT') {
    const fpath = bodyObj?.path || '/workspace/aim-connect/README.md';
    const mtime = Date.now() / 1000;
    state.filesByPath[fpath] = {
      content: String(bodyObj?.content ?? ''),
      language: state.filesByPath[fpath]?.language || 'plaintext',
      mtime,
    };
    return { status: 200, body: { status: 'saved', mtime } };
  }
  if (path === '/api/git/status') {
    return {
      status: 200,
      body: {
        branch: 'master',
        repo_path: '/workspace/aim-connect',
        files: [{ status: 'M', path: '/workspace/aim-connect/backend/harness_registry.py', rel_path: 'backend/harness_registry.py' }],
      },
    };
  }
  if (path === '/api/git/diff') {
    const fpath = parsed.searchParams.get('path') || '/workspace/aim-connect/backend/harness_registry.py';
    return {
      status: 200,
      body: {
        path: fpath,
        rel_path: 'backend/harness_registry.py',
        language: 'python',
        original: 'HARNESS_SPECS = {\n    "agy": "Antigravity",\n}\n',
        modified: state.filesByPath['/workspace/aim-connect/backend/harness_registry.py'].content,
      },
    };
  }
  if (path === '/api/brain/search') {
    const q = String(bodyObj?.query || parsed.searchParams.get('q') || '').trim();
    return {
      status: 200,
      body: {
        query: q,
        results: q
          ? [
              {
                source: 'memory-wiki/pages/backend_architecture.md',
                score: 0.94,
                snippet: `Hybrid RAG match for "${q}" in AIM-Connect architecture wiki.`,
              },
            ]
          : [],
      },
    };
  }
  if (path.startsWith('/api/sessions/') && path.endsWith('/interrupt') && m === 'POST') {
    const sess = decodeURIComponent(path.split('/')[3] || '');
    const node = state.nodes.find((n) => n.name === sess);
    if (node) node.status = 'IDLE';
    return { status: 200, body: { session: sess, interrupted: true, sequence: 'Escape' } };
  }
  if (path.startsWith('/api/sessions/') && path.endsWith('/fast-resume') && m === 'POST') {
    const sess = decodeURIComponent(path.split('/')[3] || '');
    return { status: 200, body: { session: sess, resumed: true, agent: 'claude' } };
  }
  if (path.startsWith('/api/sessions/') && path.endsWith('/command') && m === 'POST') {
    const sess = decodeURIComponent(path.split('/')[3] || '');
    return { status: 200, body: { session: sess, sent: true, command: String(bodyObj?.command || '') } };
  }
  if (path.startsWith('/api/sessions/history/') && m === 'GET') {
    const hid = decodeURIComponent(path.split('/')[4] || '');
    const rec = state.historyRecords.find((r) => r.id === hid) || state.historyRecords[0];
    return {
      status: 200,
      body: {
        id: rec?.id || hid,
        session: rec?.session || 'aim-connect',
        turns: state.turnsBySession[rec?.session || 'aim-connect'] || [],
      },
    };
  }
  if (path.startsWith('/api/tmux/') && path.endsWith('/windows') && m === 'GET') {
    const sess = decodeURIComponent(path.split('/')[3] || 'aim-connect');
    return {
      status: 200,
      body: {
        session: sess,
        windows: [{ index: 0, name: 'main', active: true, panes: 1 }],
      },
    };
  }
  if (path.startsWith('/api/tmux/') && path.endsWith('/exec') && m === 'POST') {
    const sess = decodeURIComponent(path.split('/')[3] || 'aim-connect');
    return { status: 200, body: { session: sess, ok: true, demo: true } };
  }
  if (path === '/api/tmux/host-control' && m === 'POST') {
    return { status: 200, body: { ok: true, demo: true } };
  }
  if (path === '/api/forensics/search') {
    const q = (parsed.searchParams.get('q') || '').trim();
    return {
      status: 200,
      body: {
        query: q,
        results: q
          ? [
              {
                session_name: 'aim-auditor',
                source_path: '/workspace/aim-auditor/session_2.jsonl',
                role: 'assistant',
                tool_names: 'Read, Bash',
                created_at: '2026-12-01T14:22:00Z',
                snippet: `Matched [${q}] in Claude Code verification transcript …`,
              },
            ]
          : [],
      },
    };
  }
  if (path.startsWith('/api/forensics/')) {
    const sess = decodeURIComponent(path.split('/')[3] || 'aim-connect');
    return {
      status: 200,
      body: {
        session: sess,
        pane_path: `/workspace/${sess}`,
        source: `/workspace/${sess}/transcript.jsonl`,
        tool_call_count: 2,
        turns: [
          {
            step_index: 1,
            role: 'assistant',
            created_at: '2026-12-01T14:22:10Z',
            content: `Completed verification for ${sess}.`,
            thinking: 'Checked transport trust, WebAuthn origins, and Claude Code transcript tailing.',
            tool_calls: [{ id: 'tc-1', name: 'Bash', args: '{"command":"pytest -q"}', output: '518 passed in 8.4s', status: 'DONE' }],
          },
        ],
      },
    };
  }
  if (path === '/api/swarm/activity') {
    return {
      status: 200,
      body: {
        dispatches: [
          {
            id: 'amail-demo-01',
            sender: 'aim-connect',
            recipient: 'aim-auditor',
            reply_to: 'aim-connect',
            state: 'done',
            priority: 'normal',
            subject: 'Wave 6 Delta Verification',
            preview: 'Wave 6 Delta Verification — Confirm zero unescaped innerHTML sinks.',
            content: 'ID: amail-demo-01 [DONE]\nFrom: aim-connect -> To: aim-auditor\n\nConfirm zero unescaped innerHTML sinks.',
            mtime: 1733076000,
          },
        ],
      },
    };
  }
  if (path === '/api/swarm/dispatch') {
    return { status: 200, body: { status: 'dispatched', to: bodyObj?.to || 'aim-auditor' } };
  }
  if (path.startsWith('/api/scrollback/')) {
    const sess = decodeURIComponent(path.split('/')[3] || 'aim-connect');
    const raw = `\x1b[1;32m[${sess}]\x1b[0m Connected to interactive demo tmux pane\n$ pytest -q\n\x1b[32m518 passed in 8.42s\x1b[0m\n`;
    return { status: 200, body: { scrollback: raw, tokens: [], spoken_summary: 'All tests passed in demo scrollback.' } };
  }
  if (path === '/api/tts/voices') {
    return {
      status: 200,
      body: {
        voices: [
          { id: 'piper:en_GB-alan-medium', engine: 'piper', voice: 'en_GB-alan-medium', label: 'Offline Piper — Alan (UK J.O.S.H.U.A.)', offline: true, installed: true },
          { id: 'browser:default', engine: 'browser', voice: 'default', label: 'Browser Native Speech API', offline: true, installed: true },
        ],
      },
    };
  }

  return { status: 200, body: {} };
}

export function installDemoBackend() {
  if (typeof window === 'undefined' || window.__AIM_DEMO_INSTALLED__) return;
  window.__AIM_DEMO_INSTALLED__ = true;

  const state = createDemoState();
  if (!localStorage.getItem('aim-token')) {
    localStorage.setItem('aim-token', DEMO_TOKEN);
  }
  if (!localStorage.getItem('aim-active-session')) {
    localStorage.setItem('aim-active-session', 'aim-connect');
  }

  const nativeFetch = window.fetch.bind(window);
  window.fetch = async (resource, init = {}) => {
    const rawUrl = typeof resource === 'string' || resource instanceof URL ? String(resource) : resource?.url || '';
    let parsed;
    try {
      parsed = new URL(rawUrl, window.location.origin);
    } catch {
      return nativeFetch(resource, init);
    }
    if (parsed.origin !== window.location.origin || !parsed.pathname.startsWith('/api/')) {
      return nativeFetch(resource, init);
    }
    let bodyObj = null;
    if (init?.body && typeof init.body === 'string') {
      try {
        bodyObj = JSON.parse(init.body);
      } catch {
        bodyObj = null;
      }
    }
    const result = await handleDemoApiRequest(state, `${parsed.pathname}${parsed.search}`, init?.method || 'GET', bodyObj);
    if (result.rawDataUrl) {
      const b64 = result.rawDataUrl.split(',')[1] || '';
      const binStr = atob(b64);
      const bytes = new Uint8Array(binStr.length);
      for (let i = 0; i < binStr.length; i += 1) bytes[i] = binStr.charCodeAt(i);
      return new Response(bytes, {
        status: result.status,
        headers: {
          'Content-Type': result.contentType || 'application/octet-stream',
          'X-AIM-Build': state.nodeInfo.build_id,
        },
      });
    }
    if (result.rawText !== undefined) {
      return new Response(result.rawText, {
        status: result.status,
        headers: {
          'Content-Type': result.contentType || 'text/plain; charset=utf-8',
          'X-AIM-Build': state.nodeInfo.build_id,
        },
      });
    }
    return new Response(JSON.stringify(result.body), {
      status: result.status,
      headers: {
        'Content-Type': 'application/json',
        'X-AIM-Build': state.nodeInfo.build_id,
      },
    });
  };

  window.WebSocket = createDemoWebSocketClass(state);
}

export function createDemoWebSocketClass(state) {
  return class DemoWebSocket {
    static CONNECTING = 0;
    static OPEN = 1;
    static CLOSING = 2;
    static CLOSED = 3;

    constructor(url) {
      this.url = String(url || '');
      this.readyState = DemoWebSocket.CONNECTING;
      this.binaryType = 'arraybuffer';
      this.onopen = null;
      this.onmessage = null;
      this.onclose = null;
      this.onerror = null;
      this._listeners = { open: new Set(), message: new Set(), close: new Set(), error: new Set() };
      this._activeSession = 'aim-connect';
      this._isBrowser = this.url.includes('/ws/browser');

      setTimeout(() => {
        if (this.readyState !== DemoWebSocket.CONNECTING) return;
        this.readyState = DemoWebSocket.OPEN;
        this._dispatch('open', { type: 'open' });
      }, 25);
    }

    addEventListener(type, listener) {
      if (typeof listener !== 'function') return;
      const bucket = this._listeners[type] || (this._listeners[type] = new Set());
      bucket.add(listener);
    }

    removeEventListener(type, listener) {
      this._listeners[type]?.delete(listener);
    }

    dispatchEvent(event) {
      if (!event?.type) return false;
      this._dispatch(event.type, event);
      return true;
    }

    _dispatch(type, event) {
      const handler = this[`on${type}`];
      if (typeof handler === 'function') {
        handler.call(this, event);
      }
      const bucket = this._listeners[type];
      if (bucket) {
        for (const fn of Array.from(bucket)) {
          fn.call(this, event);
        }
      }
    }

    _emitJson(payload) {
      if (this.readyState !== DemoWebSocket.OPEN) return;
      this._dispatch('message', { type: 'message', data: JSON.stringify(payload) });
    }

    _emitPtyText(text) {
      if (this.readyState !== DemoWebSocket.OPEN) return;
      const enc = new TextEncoder().encode(text);
      this._dispatch('message', { type: 'message', data: enc.buffer });
    }

    send(data) {
      if (this.readyState !== DemoWebSocket.OPEN) return;
      if (typeof data === 'string') {
        try {
          const msg = JSON.parse(data);
          if (this._isBrowser) {
            if (msg.type === 'auth' || msg.type === 'switch_target') {
              const res = handleDemoBrowserWsCommand(state, { type: 'reload', target_id: msg.target_id });
              this._emitJson({ type: 'ready', target_id: res.target_id, url: res.url });
              this._emitJson({
                type: 'frame',
                target_id: res.target_id,
                data: res.frameUrl,
                metadata: { deviceWidth: 1280, deviceHeight: 800 },
              });
              return;
            }
            if (msg.type === 'navigate' || msg.type === 'back' || msg.type === 'forward' || msg.type === 'reload') {
              const res = handleDemoBrowserWsCommand(state, msg);
              this._emitJson({ type: 'navigated', target_id: res.target_id, url: res.url });
              this._emitJson({
                type: 'frame',
                target_id: res.target_id,
                data: res.frameUrl,
                metadata: { deviceWidth: 1280, deviceHeight: 800 },
              });
              return;
            }
            if (msg.type === 'inspect_element') {
              this._emitJson({
                type: 'element_inspected',
                filename: 'picked-element.webp',
                path: '/workspace/aim-connect/picked-element.webp',
                element: { selector: 'button.neon-cta-btn', url: 'https://github.com/BrianV1981/aim-connect' },
              });
              return;
            }
            return;
          }

          if (msg.type === 'auth') {
            this._activeSession = msg.session || 'aim-connect';
            this._emitJson({ type: 'auth_success', role: 'admin', session: this._activeSession });
            this._emitPtyText(`\r\n\x1b[1;32m[${this._activeSession}]\x1b[0m Attached to interactive demo session (type or use Chat View).\r\n$ `);
            return;
          }
          if (msg.type === 'ping') {
            this._emitJson({ type: 'pong', ts: msg.ts });
            return;
          }
          if (msg.type === 'switch_session' && msg.session) {
            this._activeSession = msg.session;
            this._emitPtyText(`\r\n\x1b[1;36m[switched -> ${this._activeSession}]\x1b[0m\r\n$ `);
            return;
          }
          if (msg.type === 'paste' && msg.data) {
            const promptText = String(msg.data).trim();
            if (promptText && msg.submit) {
              const sess = this._activeSession || 'aim-connect';
              const list = state.turnsBySession[sess] || (state.turnsBySession[sess] = []);
              const nowStr = new Date().toTimeString().slice(0, 8);
              list.push({
                idx: list.length + 1,
                stamp: nowStr,
                user: promptText,
                tools: [`Bash(echo "Executed in ${sess}")`],
                body: `Executed interactive demo directive on **${sess}**:\n\n> ${promptText}\n\nDeploy AIM-Connect locally with \`./scripts/quickstart.sh\` to connect live \`tmux\` agents!`,
                spoken: `Demo directive processed on ${sess}.`,
              });
              this._emitPtyText(`${promptText}\r\n\x1b[32m✓ Demo directive processed on ${sess}\x1b[0m\r\n$ `);
            }
            return;
          }
        } catch {
          this._emitPtyText(data === '\r' ? '\r\n$ ' : data);
        }
      }
    }

    close() {
      if (this.readyState === DemoWebSocket.CLOSED) return;
      this.readyState = DemoWebSocket.CLOSED;
      this._dispatch('close', { type: 'close', code: 1000, reason: 'Demo closed' });
    }
  };
}
