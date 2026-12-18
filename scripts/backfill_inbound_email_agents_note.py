#!/usr/bin/env python3
"""Idempotently append the short inbound-email note to existing seat AGENTS.md files (#389)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "backend"))

import main  # noqa: E402,F401
from routes_joshua_analyst import apply_inbound_email_agents_note  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--workspaces-dir",
        default=str(REPO_ROOT / "agent_workspaces"),
        help="Directory containing agent-* seat workspaces.",
    )
    args = parser.parse_args()
    root = Path(args.workspaces_dir)
    if not root.is_dir():
        print(f"Workspaces directory not found: {root}")
        return 1
    updated = 0
    scanned = 0
    for ws_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        agents_path = ws_dir / "AGENTS.md"
        if not agents_path.is_file():
            continue
        scanned += 1
        if apply_inbound_email_agents_note(ws_dir):
            updated += 1
    print(f"Scanned {scanned} workspaces; updated {updated} AGENTS.md file(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
