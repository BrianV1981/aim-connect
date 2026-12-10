import json
from pathlib import Path


WORKTREE_ROOT = Path(__file__).resolve().parents[2]


def test_security_md_includes_private_reporting_and_supported_versions():
    """#339: SECURITY.md must provide a clear vulnerability reporting contact and supported versions table."""
    sec = (WORKTREE_ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "https://github.com/BrianV1981/aim-connect/security/advisories/new" in sec
    assert "## Reporting a Vulnerability" in sec
    assert "## Supported Versions" in sec
    assert "2.0" in sec
    # Residual SPA XSS disclosure must remain candid
    assert "localStorage" in sec
    assert "Content-Security-Policy" in sec


def test_vite_scaffold_leftovers_removed_and_version_synced_to_v2():
    """#339: Vite template assets are removed; VERSION, package.json, and CHANGELOG.md align on v2.0.0."""
    for leftover in (
        WORKTREE_ROOT / "frontend" / "src" / "assets" / "hero.png",
        WORKTREE_ROOT / "frontend" / "src" / "assets" / "react.svg",
        WORKTREE_ROOT / "frontend" / "src" / "assets" / "vite.svg",
        WORKTREE_ROOT / "frontend" / "public" / "icons.svg",
    ):
        assert not leftover.exists(), f"Leftover Vite template file still exists: {leftover}"

    fe_readme = (WORKTREE_ROOT / "frontend" / "README.md").read_text(encoding="utf-8")
    assert "This template provides a minimal setup" not in fe_readme
    assert "AIM-Connect" in fe_readme

    version_txt = (WORKTREE_ROOT / "VERSION").read_text(encoding="utf-8").strip()
    assert version_txt.startswith("v2.0.")

    pkg = json.loads((WORKTREE_ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    assert pkg["version"] == version_txt.lstrip("v")

    changelog = (WORKTREE_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"## [{version_txt}]" in changelog
    assert "## [v2.0.1]" in changelog
    assert "## [v2.0.0]" in changelog
    assert "## [v1.8.0]" in changelog
