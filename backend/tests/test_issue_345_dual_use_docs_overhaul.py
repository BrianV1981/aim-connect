import subprocess
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]


def test_dual_use_mode_a_and_mode_b_framing_across_core_docs():
    """#345: README.md, docs/README.md, AGENT_ARCHITECTURE.md, and SANDBOX_MODEL.md frame Mode A vs Mode B clearly."""
    for rel in (
        "README.md",
        "docs/README.md",
        "docs/AGENT_ARCHITECTURE.md",
        "docs/SANDBOX_MODEL.md",
    ):
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "Mode A" in text, f"{rel} missing explicit Mode A framing"
        assert "Mode B" in text, f"{rel} missing explicit Mode B framing"
        assert "AIM_ENABLE_HOSTED_MODULES" in text, f"{rel} missing AIM_ENABLE_HOSTED_MODULES toggle reference"

    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "AIM_PEER_SERVERS" in readme
    assert readme.lower().count("sovereign") == 0


def test_system_dependencies_docker_reset_and_contributor_workflow():
    """#345: System requirements, Docker auth_data reset, and contributor test/lint commands are documented."""
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    for pkg in (
        "tmux",
        "python3-venv",
        "lsof",
        "nodejs",
        "google-chrome-stable",
        "piper-tts",
        ".local/share/aim-voices/piper",
        "bubblewrap",
        "/app/auth_data",
        "requirements-test.txt",
    ):
        assert pkg in readme, f"README.md missing prerequisite/operational detail: {pkg}"

    contrib = (REPO_ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "root-level terminal access" not in contrib.lower()
    assert "security/advisories/new" in contrib
    for cmd in ("requirements-test.txt", "pytest", "npm ci", "npm test", "npm run lint"):
        assert cmd in contrib, f"CONTRIBUTING.md missing {cmd}"

    fe_readme = (REPO_ROOT / "frontend" / "README.md").read_text(encoding="utf-8")
    for cmd in ("npm test", "npm run build:demo", "npm run preview", "127.0.0.1:8000"):
        assert cmd in fe_readme, f"frontend/README.md missing {cmd}"

    ci_yml = (REPO_ROOT / ".github" / "workflows" / "test.yml").read_text(encoding="utf-8")
    assert "test_auth.py" in ci_yml


def test_tools_md_untracked_and_env_example_scrubbed():
    """#345: TOOLS.md is untracked/gitignored and .env.example drops dead NGROK/AIM_LD_SCRIPTS vars while listing runtime vars."""
    tracked = subprocess.run(
        ["git", "ls-files"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    assert "TOOLS.md" not in tracked, "TOOLS.md stub should be untracked"

    ign = subprocess.run(
        ["git", "check-ignore", "TOOLS.md"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
    )
    assert ign.returncode == 0, "TOOLS.md must be covered by .gitignore"

    env_ex = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "NGROK_AUTHTOKEN" not in env_ex
    assert "NGROK_DOMAIN" not in env_ex
    assert "AIM_LD_SCRIPTS" not in env_ex
    for expected_var in (
        "AIM_CONNECT_ROOT",
        "AIM_HOST",
        "AIM_PORT",
        "AIM_TRUSTED_PROXIES",
        "AIM_ALLOWED_ORIGINS",
        "AIM_MAX_UPLOAD_MB",
        "UPLOAD_WEBHOOK_SECRET",
        "BROWSER_BIN",
        "AIM_MAILBOX_DIR",
        "AIM_CLAUDE_HOME",
    ):
        assert expected_var in env_ex, f".env.example missing {expected_var}"


def test_docs_subdirectory_and_roadmap_changelog_drift_scrubbed():
    """#345: Verify 24-doc drift items across docs/*.md, ROADMAP.md, and CHANGELOG.md are resolved."""
    # Startup guides: no :5173 public tunneling or uvicorn --reload production anti-pattern
    for rel in ("docs/STARTUP_GUIDE_CLOUDFLARE.md", "docs/STARTUP_GUIDE_NGROK.md"):
        guide = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "5173" not in guide, f"{rel} still tunnels Vite dev server :5173"
        assert "--reload" not in guide, f"{rel} still runs uvicorn --reload in remote guide"
        assert "startup.sh" in guide

    # Multi-server & proxy guides: no personal business domain, no ws:// / wss:// switcher URLs
    for rel in ("docs/MULTI_SERVER_ARCHITECTURE.md", "docs/SELF_HOSTED_PROXY_ARCHITECTURE.md"):
        doc = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "tbsoftwash.com" not in doc, f"{rel} still leaks personal domain"
        assert "wss://" not in doc and "ws://" not in doc, f"{rel} uses rejected ws/wss URLs"

    multi = (REPO_ROOT / "docs/MULTI_SERVER_ARCHITECTURE.md").read_text(encoding="utf-8")
    assert "scope_extensions" in multi
    assert "They do not need to host the React frontend" not in multi
    assert "hot-swap your connection to Server B, the UI silently passes that same token" not in multi

    # Agent Architecture & Sandbox Model
    arch = (REPO_ROOT / "docs/AGENT_ARCHITECTURE.md").read_text(encoding="utf-8")
    assert "disableStdin" not in arch
    assert "add_user.py" not in arch
    assert "NGROK_AUTHTOKEN" not in arch
    for mod in (
        "config.py",
        "harness_registry.py",
        "pane_sessions.py",
        "tmux_workspace_manager.py",
        "routes_browser.py",
        "routes_forensics.py",
        "node_identity.py",
        "recent_sessions.py",
        "feature_flags.py",
        "sandbox_smtp.py",
        "dashboard_jwt.py",
        "restart_server.sh",
    ):
        assert mod in arch, f"docs/AGENT_ARCHITECTURE.md missing {mod}"

    sandbox = (REPO_ROOT / "docs/SANDBOX_MODEL.md").read_text(encoding="utf-8")
    assert "ws_handler.py" in sandbox
    assert "--tmpfs /tmp" in sandbox
    assert "--ro-bind-try" in sandbox
    assert "tenant_1" not in sandbox
    assert "gemini-flash-latest" not in sandbox

    # Terminal shortcuts & Wiring SOP
    shortcuts = (REPO_ROOT / "docs/TERMINAL_SHORTCUTS.md").read_text(encoding="utf-8")
    assert "STANDARD ABC" in shortcuts
    assert "HACKER KEYS" in shortcuts

    wiring = (REPO_ROOT / "docs/WIRING_NEW_CLIENTS_SOP.md").read_text(encoding="utf-8")
    assert "AIM_ENABLE_HOSTED_MODULES=true" in wiring
    assert "AIM_GATEWAY_SIGNING_SECRET" in wiring
    assert "[^a-zA-Z0-9]" in wiring

    # docs/README.md indexes every tracked docs/*.md file and drops internal jargon
    docs_readme = (REPO_ROOT / "docs/README.md").read_text(encoding="utf-8")
    assert "Joshua Matrix" not in docs_readme
    tracked_docs = subprocess.run(
        ["git", "ls-files", "docs/*.md"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    for rel_doc in sorted(tracked_docs):
        doc_name = Path(rel_doc).name
        if doc_name == "README.md":
            continue
        assert doc_name in docs_readme, f"docs/README.md does not index {doc_name}"

    # Historical/archival banners on pre-v2 design docs & article
    for hist_rel in (
        "docs/MOBILE_SCROLLING_UPGRADE.md",
        "docs/SOVEREIGN_AI_PLATFORM_VISION.md",
        "docs/aim_connect_article.md",
    ):
        hist_text = (REPO_ROOT / hist_rel).read_text(encoding="utf-8")
        assert "Historical" in hist_text or "Archival" in hist_text, f"{hist_rel} missing historical/archival callout"

    # ROADMAP.md & CHANGELOG.md cleanup
    roadmap = (REPO_ROOT / "ROADMAP.md").read_text(encoding="utf-8")
    assert "Shipped in v2.0" in roadmap
    assert "Currently, the UI is hardcoded to map 1-to-1 with a single backend" not in roadmap

    changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    v110_block = changelog.split("## [1.1.0]", 1)[1].split("## [1.0.0]", 1)[0]
    assert v110_block.count("### Fixed") == 1
    assert "## [Unreleased]\n\n## [1.0.0]" not in changelog
