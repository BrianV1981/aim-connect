import re
import shutil
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
DEMO_DIR = REPO_ROOT / "docs" / "demo"
README_MD = REPO_ROOT / "README.md"


def _read_demo_js_and_css(demo_dir: Path) -> tuple[str, str]:
    assets_dir = demo_dir / "assets"
    assert assets_dir.is_dir(), f"Missing {assets_dir} (run `npm run build:demo` in frontend/)"
    js_text = "\n".join(p.read_text(encoding="utf-8") for p in sorted(assets_dir.glob("*.js")))
    css_text = "\n".join(p.read_text(encoding="utf-8") for p in sorted(assets_dir.glob("*.css")))
    return js_text, css_text


def test_standalone_12_node_40_session_showcase_bundle_and_privacy_guardrails():
    """#259 / #356: Verify unified Vite React 12-node / 40-session showcase in docs/demo/ with 0 moat/PII leaks."""
    for fname in ("index.html", "manifest.json", "sw.js", "icon.svg"):
        assert (DEMO_DIR / fname).is_file(), f"Missing docs/demo/{fname}"
    assert (DEMO_DIR / "assets" / "demo-app.js").is_file()
    assert (DEMO_DIR / "assets" / "demo-mockBackend.js").is_file()
    assert (DEMO_DIR / "assets" / "demo-index.css").is_file()

    html = (DEMO_DIR / "index.html").read_text(encoding="utf-8")
    assert "./assets/demo-app.js" in html
    assert "./assets/demo-index.css" in html

    bundle_js, _ = _read_demo_js_and_css(DEMO_DIR)

    # All 12 strict-alphabetical ecosystem nodes present in mockBackend bundle
    expected_nodes = [
        "aim-auditor",
        "aim-calendar",
        "aim-connect",
        "aim-connect-workspace",
        "aim-joshua",
        "aim-ld",
        "aim-tbsoftwash",
        "aim-tbsoftwash-content",
        "aim-youtube",
        "leaddeeds-motion-vault",
        "tbsoftwash-academy",
        "tbsoftwash-ai-book",
    ]
    for node in expected_nodes:
        assert node in bundle_js, f"Missing showcase node {node}"

    # Verify mockBackend source generates 40 multi-generation history records
    mock_src = (REPO_ROOT / "frontend" / "src" / "demo" / "mockBackend.js").read_text(encoding="utf-8")
    assert "for (let i = 0; i < 40; i += 1)" in mock_src

    # Strict privacy & moat guardrails across mockBackend & compiled demo assets
    forbidden_patterns = [
        "/" + "home/kingb",
        "kingb@",
        "9800X3D",
        "brian@leaddeeds.com",
        "SWFWMD",
        "SFWMD",
        "SJRWMD",
        "Water CRM",
        "nal_classifier",
    ]
    for tok in forbidden_patterns:
        assert tok.lower() not in mock_src.lower(), f"Forbidden token {tok!r} in mockBackend.js"
        assert tok.lower() not in bundle_js.lower(), f"Forbidden token {tok!r} in docs/demo/assets"

    # Only loopback, 0.0.0.0, or RFC 5737 documentation IPs allowed in mockBackend.js
    allowed_ips = {"0.0.0.0", "127.0.0.1", "198.51.100.42", "203.0.113.88"}
    found_ips = set(re.findall(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", mock_src))
    assert found_ips.issubset(allowed_ips), f"Unexpected IPs in mockBackend.js: {found_ips - allowed_ips}"


def test_showcase_reflects_live_cockpit_features_260_through_356():
    """#283 / #356: Verify unified Vite React docs/demo/ bundle includes live v2.0.1 cockpit controls & assets."""
    icon_svg = (DEMO_DIR / "icon.svg").read_text(encoding="utf-8")
    bundle_js, bundle_css = _read_demo_js_and_css(DEMO_DIR)

    assert "neonBloom" in icon_svg
    assert "CHAT VIEW" in bundle_js and "RAW TERM" in bundle_js
    assert "CLAUDE" in bundle_js
    assert "SELECT SAVED SESSIONS TO RESTORE" in bundle_js
    assert "TMUX & BOOT" in bundle_js
    assert "EMPTY-SAVE GUARDRAIL // TMUX-RESURRECT" in bundle_js
    assert "piper:en_GB-alan-medium" in bundle_js
    assert ".hop-bottom-fab" in bundle_css
    assert ".ld-markdown-body" in bundle_css
    assert ".composer-resize-handle" in bundle_css

    for screen_name in (
        "google.webp",
        "youtube.webp",
        "leaddeeds.webp",
        "tbsoftwash.webp",
        "github-joshua.webp",
        "academy.webp",
        "github-connect.webp",
    ):
        assert (DEMO_DIR / "screens" / screen_name).is_file(), f"Missing docs/demo/screens/{screen_name}"
        assert f"./screens/{screen_name}" in bundle_js, f"Missing screen asset reference {screen_name}"


def test_showcase_pytest_ignores_gitignored_planning_artifacts_prototype(tmp_path, monkeypatch):
    """#324 (CONN-022): Tracked docs/demo/ is the sole source of truth; gitignored prototype drift never fails pytest."""
    fake_repo = tmp_path / "repo"
    fake_demo = fake_repo / "docs" / "demo"
    fake_proto = fake_repo / "planning-artifacts" / "emerald-matrix-prototype"
    shutil.copytree(DEMO_DIR, fake_demo)
    fake_proto.mkdir(parents=True)

    for fname in ("index.html", "styles.css", "app.js"):
        (fake_proto / fname).write_text("/* stale ?v=307 gitignored prototype */", encoding="utf-8")

    monkeypatch.setattr(sys.modules[__name__], "DEMO_DIR", fake_demo)
    test_standalone_12_node_40_session_showcase_bundle_and_privacy_guardrails()
    test_showcase_reflects_live_cockpit_features_260_through_356()


def test_readme_features_interactive_ecosystem_showcase_front_and_center():
    """#259/#298: Interactive A.I.M. Ecosystem Showcase must appear front-and-center at top of README.md."""
    readme = README_MD.read_text(encoding="utf-8")
    top_lines = "\n".join(readme.splitlines()[:35])
    assert "https://brianv1981.github.io/aim-connect/" in top_lines
    assert "docs/screenshots/emerald-matrix-showcase.png" in top_lines
    assert "aim-connect_homepage.png" not in readme
    assert "aim-joshua-home-android.jpg" not in readme
    assert (REPO_ROOT / "docs" / "screenshots" / "aim-connect_homepage.png").is_file()
    assert (REPO_ROOT / "docs" / "screenshots" / "emerald-matrix-showcase.png").is_file()
    assert (REPO_ROOT / ".github" / "workflows" / "pages.yml").is_file()
