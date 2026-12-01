import json
import subprocess
from pathlib import Path


WORKTREE_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_SRC = WORKTREE_ROOT / "frontend" / "src"
SCROLL_UTILS_JS = FRONTEND_SRC / "sessionScrollUtils.js"


def test_gold_standard_defaults_and_migrations_in_node():
    """#334: Chat View ('chat') and Smart Auto-Scroll (true) are ON by default with one-time legacy upgrade."""
    script = f"""
import {{
  loadAgentStageMode,
  saveAgentStageMode,
  loadSessionAutoScroll,
  saveSessionAutoScroll,
}} from {json.dumps(SCROLL_UTILS_JS.as_uri())};

function makeStorage(seed = {{}}) {{
  const map = new Map(Object.entries(seed));
  return {{
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
  }};
}}

// 1. Fresh browser defaults to 'chat' and autoScroll=true
const fresh = makeStorage();
const freshMode = loadAgentStageMode(fresh);
const freshAuto = loadSessionAutoScroll(fresh);

// 2. Legacy browser stuck on old defaults ('pty' / 'false') upgrades once to gold standard
const legacy = makeStorage({{
  'aim-agent-stage-mode': 'pty',
  'aim-session-autoscroll': 'false',
}});
const upgradedMode = loadAgentStageMode(legacy);
const upgradedAuto = loadSessionAutoScroll(legacy);

// 3. Subsequent explicit user choices ('pty' / false) are honored across reloads
saveAgentStageMode(legacy, 'pty');
saveSessionAutoScroll(legacy, false);
const explicitMode = loadAgentStageMode(legacy);
const explicitAuto = loadSessionAutoScroll(legacy);

console.log(JSON.stringify({{
  freshMode,
  freshAuto,
  upgradedMode,
  upgradedAuto,
  explicitMode,
  explicitAuto,
}}));
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=4.0,
    )
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout.strip())
    assert out == {
        "freshMode": "chat",
        "freshAuto": True,
        "upgradedMode": "chat",
        "upgradedAuto": True,
        "explicitMode": "pty",
        "explicitAuto": False,
    }


def test_stream_signature_and_scroll_pin_state_machine_in_node():
    """#334: Signature tracks streaming tools & status; layout shrinks never poison pin state; user scroll-up locks immediately."""
    script = f"""
import {{
  buildLiveStreamSignature,
  resolveScrollPinOnScroll,
  decideTurnScrollAction,
}} from {json.dumps(SCROLL_UTILS_JS.as_uri())};

const sigIdle = buildLiveStreamSignature({{
  activeSession: 'aim-connect',
  turns: [{{ idx: 1, user: 'hi', tools: [], body: '', spoken: '' }}],
  optimisticCount: 0,
  fleetStatus: 'IDLE',
}});
const sigThinking = buildLiveStreamSignature({{
  activeSession: 'aim-connect',
  turns: [{{ idx: 1, user: 'hi', tools: [], body: '', spoken: '' }}],
  optimisticCount: 0,
  fleetStatus: 'THINKING',
}});
const sigTool1 = buildLiveStreamSignature({{
  activeSession: 'aim-connect',
  turns: [{{ idx: 1, user: 'hi', tools: ['read_file App.jsx'], body: '', spoken: '' }}],
  optimisticCount: 0,
  fleetStatus: 'THINKING',
}});
const sigTool2 = buildLiveStreamSignature({{
  activeSession: 'aim-connect',
  turns: [{{ idx: 1, user: 'hi', tools: ['read_file App.jsx', 'edit_file App.jsx'], body: '', spoken: '' }}],
  optimisticCount: 0,
  fleetStatus: 'THINKING',
}});

// Layout resize / gate banner shrink: scrollTop did not move upward (delta=0), dist grew to 135 -> stays pinned!
const afterGateBannerMount = resolveScrollPinOnScroll({{
  wasPinned: true,
  distanceFromBottomPx: 135,
  scrollTopDeltaPx: 0,
  isProgrammatic: false,
}});

// User drags scrollbar / wheels upward: scrollTop moved up (-38px), dist=140 -> unpins immediately!
const afterUserScrollUp = resolveScrollPinOnScroll({{
  wasPinned: true,
  distanceFromBottomPx: 140,
  scrollTopDeltaPx: -38,
  isProgrammatic: false,
}});

// User scrolls back down near bottom (dist=18px) -> re-engages pin!
const afterScrollBackToBottom = resolveScrollPinOnScroll({{
  wasPinned: false,
  distanceFromBottomPx: 18,
  scrollTopDeltaPx: 120,
  isProgrammatic: false,
}});

// Submitting own prompt while Auto-Scroll is OFF still scrolls down to show user's message
const offUserSend = decideTurnScrollAction({{
  autoScroll: false,
  wasPinnedBeforeUpdate: false,
  postRenderDistancePx: 520,
  optimisticAdded: true,
}});

// Toggling Auto-Scroll OFF -> ON immediately snaps to bottom and clears unseen badge
const toggleOnSnap = decideTurnScrollAction({{
  autoScroll: true,
  autoScrollToggledOn: true,
  wasPinnedBeforeUpdate: false,
  postRenderDistancePx: 740,
  optimisticAdded: false,
}});

// Auto-Scroll OFF on short 120px reply stays parked (no erratic <180px jump)
const offShortReply = decideTurnScrollAction({{
  autoScroll: false,
  wasPinnedBeforeUpdate: true,
  postRenderDistancePx: 120,
  optimisticAdded: false,
}});

console.log(JSON.stringify({{
  distinctSigs: new Set([sigIdle, sigThinking, sigTool1, sigTool2]).size,
  afterGateBannerMount,
  afterUserScrollUp,
  afterScrollBackToBottom,
  offUserSend,
  toggleOnSnap,
  offShortReply,
}}));
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=4.0,
    )
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout.strip())
    assert out["distinctSigs"] == 4
    assert out["afterGateBannerMount"] is True
    assert out["afterUserScrollUp"] is False
    assert out["afterScrollBackToBottom"] is True
    assert out["offUserSend"] == {"shouldScrollToBottom": True, "markUnseenBelow": False}
    assert out["toggleOnSnap"] == {"shouldScrollToBottom": True, "markUnseenBelow": False}
    assert out["offShortReply"] == {"shouldScrollToBottom": False, "markUnseenBelow": True}


def test_issue_334_resize_observer_and_chat_scoped_toggle_contracts():
    """#334: LiveTranscriptStage uses ResizeObserver + upward wheel/touch escape hatch; App scopes toggle to Chat View."""
    app_jsx = (FRONTEND_SRC / "App.jsx").read_text(encoding="utf-8")
    chat_jsx = (FRONTEND_SRC / "components" / "LiveTranscriptStage.jsx").read_text(encoding="utf-8")
    css = (FRONTEND_SRC / "App.css").read_text(encoding="utf-8")
    demo_assets = "\n".join(
        p.read_text(encoding="utf-8")
        for p in sorted((WORKTREE_ROOT / "docs" / "demo" / "assets").glob("*.js"))
    )

    assert "ResizeObserver" in chat_jsx
    assert "stream-scroll-content" in chat_jsx
    assert "onWheel=" in chat_jsx
    assert "onTouchMove=" in chat_jsx
    assert "buildLiveStreamSignature" in chat_jsx
    assert "overflow-anchor: none" in css
    assert ".stream-scroll-content" in css
    assert "loadAgentStageMode" in app_jsx
    assert "loadSessionAutoScroll" in app_jsx
    assert "!isRawTmux && agentStageMode === 'chat'" in app_jsx
    assert "stream-scroll-content" in demo_assets
