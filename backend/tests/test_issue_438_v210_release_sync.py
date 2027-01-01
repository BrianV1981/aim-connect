import json
import re
from pathlib import Path

WORKTREE_ROOT = Path(__file__).resolve().parents[2]


def test_v210_release_manifests_changelog_and_docs_parity():
    """#438: VERSION, package.json, package-lock.json, CHANGELOG.md, README.md, SECURITY.md, and demo align on v2.1.0."""
    version_txt = (WORKTREE_ROOT / "VERSION").read_text(encoding="utf-8").strip()
    assert version_txt == "v2.1.0"

    pkg = json.loads((WORKTREE_ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    assert pkg["version"] == "2.1.0"

    pkg_lock = json.loads((WORKTREE_ROOT / "frontend" / "package-lock.json").read_text(encoding="utf-8"))
    assert pkg_lock["version"] == "2.1.0"
    assert pkg_lock.get("packages", {}).get("", {}).get("version") == "2.1.0"

    changelog = (WORKTREE_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    m = re.search(r"^## \[(v\d+\.\d+\.\d+)\]", changelog, flags=re.MULTILINE)
    assert m is not None and m.group(1) == "v2.1.0"
    for needle in ("#435", "#437", "#431", "#429", "#427", "#425", "#420", "#414", "#438"):
        assert needle in changelog, f"CHANGELOG.md [v2.1.0] missing {needle!r}"

    readme = (WORKTREE_ROOT / "README.md").read_text(encoding="utf-8")
    assert "v2.1.0" in readme
    assert "./scripts/quickstart.sh" in readme
    assert "./backend/restart_server.sh" in readme
    assert "./scripts/tailscale-serve.sh" in readme
    assert "https://brianv1981.github.io/aim-connect/" in readme

    security_md = (WORKTREE_ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "2.1.x" in security_md
    assert "v2.1.0+" in security_md

    arch = (WORKTREE_ROOT / "docs" / "AGENT_ARCHITECTURE.md").read_text(encoding="utf-8")
    assert "v2.1.0" in arch

    mock_backend = (WORKTREE_ROOT / "frontend" / "src" / "demo" / "mockBackend.js").read_text(encoding="utf-8")
    assert "v2.1.0" in mock_backend
