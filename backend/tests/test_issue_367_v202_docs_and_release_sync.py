import json
import subprocess
from pathlib import Path

WORKTREE_ROOT = Path(__file__).resolve().parents[2]


def test_v202_version_manifests_and_changelog_cover_post_v201_commits():
    """#367: VERSION, package.json, package-lock.json align on latest v2.x release and CHANGELOG.md retains v2.0.2 (#360/#362–#366)."""
    version_txt = (WORKTREE_ROOT / "VERSION").read_text(encoding="utf-8").strip()
    assert version_txt.startswith("v2.")
    expected_semver = version_txt.lstrip("v")

    pkg = json.loads((WORKTREE_ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    assert pkg["version"] == expected_semver

    pkg_lock = json.loads((WORKTREE_ROOT / "frontend" / "package-lock.json").read_text(encoding="utf-8"))
    assert pkg_lock["version"] == expected_semver
    assert pkg_lock.get("packages", {}).get("", {}).get("version") == expected_semver

    changelog = (WORKTREE_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "## [v2.0.2]" in changelog
    for needle in ("#360", "#362", "#363", "#364", "#365", "#366", "KillMode=process", "PATCH /api/sessions"):
        assert needle in changelog, f"CHANGELOG.md [v2.0.2] missing {needle!r}"


def test_tracked_docs_reflect_session_rename_cgroup_isolation_restore_timeout_and_quota_claims():
    """#367: README.md, AGENT_ARCHITECTURE.md, HEADLESS_BOOT_AND_RECOVERY.md, and .env.example document #360/#362–#366."""
    readme = (WORKTREE_ROOT / "README.md").read_text(encoding="utf-8")
    assert "⋮" in readme and "rename" in readme.lower()

    arch = (WORKTREE_ROOT / "docs" / "AGENT_ARCHITECTURE.md").read_text(encoding="utf-8")
    for needle in (
        "v2.0.2",
        "KillMode=process",
        "session_missing",
        "PATCH /api/sessions",
        "AIM_RESURRECT_RESTORE_TIMEOUT_S",
        "ql",
        "16,000",
    ):
        assert needle in arch, f"docs/AGENT_ARCHITECTURE.md missing {needle!r}"

    boot = (WORKTREE_ROOT / "docs" / "HEADLESS_BOOT_AND_RECOVERY.md").read_text(encoding="utf-8")
    for needle in ("KillMode=process", "systemd-run --user --scope", "AIM_RESURRECT_RESTORE_TIMEOUT_S"):
        assert needle in boot, f"docs/HEADLESS_BOOT_AND_RECOVERY.md missing {needle!r}"

    env_ex = (WORKTREE_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "AIM_RESURRECT_RESTORE_TIMEOUT_S" in env_ex


def test_no_legacy_ticket_or_launch_draft_notes_tracked_in_top_level_docs():
    """#367: Legacy July/August 2026 ticket/launch drafts must remain gitignored / archived and never tracked in top-level docs/."""
    tracked = set(
        subprocess.run(
            ["git", "ls-files"],
            cwd=str(WORKTREE_ROOT),
            capture_output=True,
            text=True,
            check=True,
        ).stdout.splitlines()
    )
    for rel in (
        "docs/TICKET_file_explorer_keyboard.md",
        "docs/TICKET_stale_branches_cleanup.md",
        "docs/aim_connect_launch_plan.md",
    ):
        assert rel not in tracked, f"Legacy note {rel} must not be git-tracked in top-level docs/"
    assert not any(p.startswith("docs/TICKET_") or p.startswith("docs/archive/") for p in tracked)
