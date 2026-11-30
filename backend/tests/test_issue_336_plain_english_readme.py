import subprocess
from pathlib import Path
from PIL import Image


WORKTREE_ROOT = Path(__file__).resolve().parents[2]
README_MD = WORKTREE_ROOT / "README.md"
QUICKSTART_SH = WORKTREE_ROOT / "scripts" / "quickstart.sh"
RESTORE_GIF = WORKTREE_ROOT / "docs" / "screenshots" / "safe-boot-restore.gif"


def test_readme_first_screen_is_plain_english_with_three_command_quickstart():
    """#336: First screen states what AIM-Connect does in plain English with a 3-command quick start and 0 AI jargon bloat."""
    readme = README_MD.read_text(encoding="utf-8")
    lines = readme.splitlines()
    top_35 = "\n".join(lines[:35])
    top_65 = "\n".join(lines[:65])

    # Showcase remains front-and-center in top 35 lines (#259/#298 contract)
    assert "https://brianv1981.github.io/aim-connect/" in top_35
    assert "docs/screenshots/emerald-matrix-showcase.png" in top_35

    # Plain-English value prop + 3-command quickstart + reboot->restore GIF in opening screen
    assert "safe to expose to the internet" in top_35.lower()
    assert "after a reboot" in top_35.lower()
    assert "./scripts/quickstart.sh" in top_65
    assert "./startup.sh" in top_65
    assert "docs/screenshots/safe-boot-restore.gif" in top_65

    # Strip AI-generated "Sovereign" repetition and stale -c UI labels
    assert readme.lower().count("sovereign") == 0
    assert "RESTORE -C" not in readme
    assert "RESUME -C" not in readme


def test_safe_boot_restore_gif_is_valid_multiframe_animation():
    """#336: docs/screenshots/safe-boot-restore.gif must exist, stay lightweight (<250 KB), and contain >=3 frames."""
    assert RESTORE_GIF.is_file(), "Missing docs/screenshots/safe-boot-restore.gif"
    size_bytes = RESTORE_GIF.stat().st_size
    assert 4_000 < size_bytes < 250_000, f"Unexpected GIF size: {size_bytes}"
    with Image.open(RESTORE_GIF) as im:
        assert im.format == "GIF"
        assert getattr(im, "n_frames", 1) >= 4
        assert im.size[0] >= 720


def test_quickstart_script_dry_check_and_permissions(tmp_path):
    """#336: scripts/quickstart.sh must be executable and validate prerequisites cleanly in --check mode."""
    assert QUICKSTART_SH.is_file(), "Missing scripts/quickstart.sh"
    assert QUICKSTART_SH.stat().st_mode & 0o111, "scripts/quickstart.sh must be executable"
    proc = subprocess.run(
        ["bash", str(QUICKSTART_SH), "--check"],
        cwd=str(WORKTREE_ROOT),
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert proc.returncode == 0, proc.stderr
    assert "ready" in proc.stdout.lower() or "ok" in proc.stdout.lower()
