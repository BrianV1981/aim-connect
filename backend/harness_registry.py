"""Canonical AI CLI harness registry for AIM-Connect (#348 / CONN-EGM-003).

Stdlib-only by design: imported by both the FastAPI control plane and standalone
tmux-resurrect scripts (`scripts/aim_pane_resume.py` via `pane_sessions.py`).
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

_UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"

INTERPRETER_BINARIES: frozenset[str] = frozenset(
    {"node", "nodejs", "bun", "deno", "python", "python3"}
)


@dataclass(frozen=True)
class HarnessSpec:
    id: str
    display_name: str
    vessel_badge: str
    context_limit: int
    cmd_aliases: tuple[str, ...]
    package_markers: tuple[str, ...]
    resume_exact: list[str] | None
    resume_latest: list[str] | None
    id_flags: tuple[str, ...] = ()
    open_file_pattern: re.Pattern[str] | None = None
    screen_markers: tuple[str, ...] = ()
    resumable: bool = True
    interrupt_key: str = "Escape"


HARNESS_SPECS: dict[str, HarnessSpec] = {
    "agy": HarnessSpec(
        id="agy",
        display_name="Antigravity",
        vessel_badge="AGY",
        context_limit=1_000_000,
        cmd_aliases=("agy", "antigravity"),
        package_markers=("antigravity-cli",),
        resume_exact=["--conversation", "{id}"],
        resume_latest=["-c"],
        id_flags=("--conversation",),
        open_file_pattern=re.compile(rf"/(?:conversations|presence)/({_UUID})\.(?:db|lock)$"),
        screen_markers=("Gemini ", "Ctrl+P commands"),
    ),
    "grok": HarnessSpec(
        id="grok",
        display_name="Grok CLI",
        vessel_badge="GROK",
        context_limit=256_000,
        cmd_aliases=("grok",),
        package_markers=(),
        resume_exact=["-r", "{id}"],
        resume_latest=["-c"],
        id_flags=("-r", "--resume"),
        open_file_pattern=re.compile(r"/\.grok/sessions/[^/]+/([^/]+)/[^/]+$"),
        screen_markers=("Grok CLI", "Grok 4", "xAI"),
        interrupt_key="C-c",
    ),
    "opencode": HarnessSpec(
        id="opencode",
        display_name="OpenCode",
        vessel_badge="OC",
        context_limit=200_000,
        cmd_aliases=("opencode",),
        package_markers=("opencode-ai",),
        resume_exact=["-s", "{id}"],
        resume_latest=["-c"],
        id_flags=("-s", "--session"),
        open_file_pattern=None,
        screen_markers=("OpenCode", "ctrl+p commands"),
    ),
    "codex": HarnessSpec(
        id="codex",
        display_name="Codex CLI",
        vessel_badge="CDX",
        context_limit=200_000,
        cmd_aliases=("codex",),
        package_markers=("@openai/codex",),
        resume_exact=["resume", "{id}"],
        resume_latest=["resume", "--last"],
        id_flags=(),
        open_file_pattern=re.compile(rf"/\.codex/sessions/.*rollout-.*?({_UUID})\.jsonl$"),
        screen_markers=("Codex CLI", "openai/codex"),
    ),
    "claude": HarnessSpec(
        id="claude",
        display_name="Claude Code",
        vessel_badge="CLAUDE",
        context_limit=200_000,
        cmd_aliases=("claude", "claude-code"),
        package_markers=("@anthropic-ai/claude-code", "claude-code"),
        resume_exact=["-r", "{id}"],
        resume_latest=["-c"],
        id_flags=("-r", "--resume", "--session-id"),
        open_file_pattern=re.compile(rf"/\.claude/projects/[^/]+/({_UUID})\.jsonl$"),
        screen_markers=("Claude Code", "claude-opus-", "claude-sonnet-", "claude-haiku-"),
    ),
    "gemini": HarnessSpec(
        id="gemini",
        display_name="Gemini CLI",
        vessel_badge="GEMINI",
        context_limit=1_000_000,
        cmd_aliases=("gemini",),
        package_markers=("gemini-cli", "@google/gemini-cli"),
        resume_exact=None,
        resume_latest=["--resume", "latest"],
        id_flags=(),
        open_file_pattern=None,
        screen_markers=(),
    ),
    "aider": HarnessSpec(
        id="aider",
        display_name="Aider",
        vessel_badge="AIDER",
        context_limit=200_000,
        cmd_aliases=("aider",),
        package_markers=("aider-chat",),
        resume_exact=None,
        resume_latest=None,
        id_flags=(),
        open_file_pattern=None,
        screen_markers=(),
        resumable=False,
        interrupt_key="C-c",
    ),
}

LAUNCHABLE_AGENTS: tuple[str, ...] = tuple(HARNESS_SPECS.keys())
RESUMABLE_HARNESSES: tuple[str, ...] = tuple(
    hid for hid, spec in HARNESS_SPECS.items() if spec.resumable
)
PRIMARY_CHAT_VESSELS: frozenset[str] = frozenset(HARNESS_SPECS.keys())

HARNESS_RESUME: dict[str, dict[str, list[str] | None]] = {
    hid: {
        "exact": list(spec.resume_exact) if spec.resume_exact is not None else None,
        "latest": list(spec.resume_latest) if spec.resume_latest is not None else None,
    }
    for hid, spec in HARNESS_SPECS.items()
}

PACKAGE_MARKERS: dict[str, tuple[str, ...]] = {
    hid: spec.package_markers
    for hid, spec in HARNESS_SPECS.items()
    if spec.package_markers
}

OPEN_FILE_PATTERNS: dict[str, re.Pattern[str]] = {
    hid: spec.open_file_pattern
    for hid, spec in HARNESS_SPECS.items()
    if spec.open_file_pattern is not None
}

ID_FLAGS: dict[str, tuple[str, ...]] = {
    hid: spec.id_flags
    for hid, spec in HARNESS_SPECS.items()
    if spec.id_flags
}

VESSEL_BADGE_BY_ID: dict[str, str] = {
    hid: spec.vessel_badge for hid, spec in HARNESS_SPECS.items()
}

HARNESS_ID_BY_ALIAS: dict[str, str] = {}
for _hid, _spec in HARNESS_SPECS.items():
    HARNESS_ID_BY_ALIAS[_hid] = _hid
    HARNESS_ID_BY_ALIAS[_spec.vessel_badge.lower()] = _hid
    for _alias in _spec.cmd_aliases:
        HARNESS_ID_BY_ALIAS[_alias.lower()] = _hid


def normalize_cmd_token(token: str) -> str:
    """Normalize an executable path or argv[0] token into its canonical lowercase stem."""
    name = os.path.basename(token or "").lower()
    for suffix in (".real", ".js", ".mjs", ".cjs", ".exe"):
        if name.endswith(suffix):
            name = name[: -len(suffix)]
    if name in ("antigravity",):
        return "agy"
    if name in ("claude-code",):
        return "claude"
    return name


def detect_harness_from_argv(argv: list[str] | tuple[str, ...]) -> str | None:
    """Identify the canonical harness ID from a process argv, or None for non-agent processes."""
    if not argv:
        return None
    first = normalize_cmd_token(argv[0])
    if first in HARNESS_SPECS:
        return first
    if first in INTERPRETER_BINARIES and len(argv) > 1:
        for arg in argv[1:4]:
            if not arg or arg.startswith("-"):
                continue
            name = normalize_cmd_token(arg)
            if name in HARNESS_SPECS:
                return name
            for hid, markers in PACKAGE_MARKERS.items():
                if any(m in arg for m in markers):
                    return hid
    for hid, markers in PACKAGE_MARKERS.items():
        if any(m in argv[0] for m in markers):
            return hid
    return None


def detect_harness_from_command(command: str | None) -> str | None:
    """Match a tmux `pane_current_command` string against canonical harness aliases."""
    cmd_low = (command or "").strip().lower()
    if not cmd_low:
        return None
    norm = normalize_cmd_token(cmd_low)
    if norm in HARNESS_SPECS:
        return norm
    for spec in HARNESS_SPECS.values():
        for alias in spec.cmd_aliases:
            if alias in cmd_low:
                return spec.id
    return None


def claude_project_slug(cwd: str) -> str:
    """Convert an absolute working directory into Claude Code's ~/.claude/projects/<slug> folder name."""
    return re.sub(r"[^A-Za-z0-9]", "-", cwd or "")


def resolve_interrupt_tmux_key(vessel_or_harness: str | None, status: str = "THINKING") -> str:
    """Return the tmux send-keys token ('Escape' or 'C-c') that cancels/interrupts the given harness (#400)."""
    st = (status or "").strip().upper()
    if st == "WAITING":
        return "Escape"
    raw = (vessel_or_harness or "").strip().lower()
    hid = HARNESS_ID_BY_ALIAS.get(raw, raw)
    spec = HARNESS_SPECS.get(hid)
    if spec is not None:
        return spec.interrupt_key
    if hid in ("shell", "bash", "zsh", "sh", "service"):
        return "C-c"
    return "Escape"
