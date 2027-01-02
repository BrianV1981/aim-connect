from pathlib import Path

WORKTREE_ROOT = Path(__file__).resolve().parents[2]


def test_clean_desktop_login_to_resume_is_recommended_across_ui_and_docs():
    """#439: BrowserPane, User Guide data, docs/USER_GUIDE.md, and README.md recommend Clean Desktop Login -> Resume for Passkeys/SSO/2FA."""
    pane_src = (WORKTREE_ROOT / "frontend" / "src" / "components" / "BrowserPane.jsx").read_text(encoding="utf-8")
    assert "Recommended for Passkeys, Google / SSO & 2FA" in pane_src
    assert "CLEAN DESKTOP LOGIN" in pane_src
    assert "SAVE COOKIES & RESUME CO-PILOT" in pane_src

    guide_js = (WORKTREE_ROOT / "frontend" / "src" / "userGuideData.js").read_text(encoding="utf-8")
    assert "CLEAN LOGIN / CLEAN DESKTOP LOGIN (Recommended)" in guide_js
    assert "SAVE COOKIES & RESUME CO-PILOT" in guide_js
    assert "'passkey'" in guide_js
    assert "'clean desktop login'" in guide_js

    guide_md = (WORKTREE_ROOT / "docs" / "USER_GUIDE.md").read_text(encoding="utf-8")
    assert "CLEAN DESKTOP LOGIN" in guide_md
    assert "Recommended for Passkeys" in guide_md
    assert "SAVE COOKIES & RESUME CO-PILOT" in guide_md

    readme = (WORKTREE_ROOT / "README.md").read_text(encoding="utf-8")
    assert "CLEAN DESKTOP LOGIN" in readme
    assert "SAVE COOKIES & RESUME CO-PILOT" in readme
    assert "recommended for Passkeys" in readme
