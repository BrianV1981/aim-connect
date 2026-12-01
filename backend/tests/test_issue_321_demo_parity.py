"""#321 / #356: The unified GitHub Pages React demo (docs/demo) preserves #318 Fleet scroll memory and #320 RECENT."""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEMO = REPO_ROOT / "docs" / "demo"


def _bundle_js() -> str:
    return "\n".join(
        p.read_text(encoding="utf-8") for p in sorted((DEMO / "assets").glob("*.js"))
    )


def test_demo_bundle_preserves_fleet_scroll_memory_and_recent_sessions():
    bundle = _bundle_js()
    # Real FleetSidebar + fleetScrollMemory (`aim-fleet-scroll-top`) compiled into demo bundle
    assert "aim-fleet-scroll-top" in bundle
    # Real #320 /api/recent-sessions + Settings limit selector compiled into demo bundle & mockBackend
    assert "/api/recent-sessions" in bundle
    assert "Recent Sessions to Keep" in bundle
