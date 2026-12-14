import os
import re


def test_subbar_stage_toggle_shows_destination_view_and_centers_tools_row():
    """Verify #383: Chat view displays 'RAW TERM' switch button, Raw term displays 'CHAT VIEW', and .subbar-tools-row centers on open space."""
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    app_jsx_path = os.path.join(repo_root, "frontend", "src", "App.jsx")
    app_css_path = os.path.join(repo_root, "frontend", "src", "App.css")

    with open(app_jsx_path, "r", encoding="utf-8") as fh:
        app_jsx = fh.read()
    with open(app_css_path, "r", encoding="utf-8") as fh:
        app_css = fh.read()

    # 1. Button label & icon show destination view (RAW TERM when in chat, CHAT VIEW when in pty)
    assert "agentStageMode === 'chat' ? 'RAW TERM' : 'CHAT VIEW'" in app_jsx
    assert "agentStageMode === 'chat' ? 'terminal' : 'message'" in app_jsx
    assert "agentStageMode === 'chat' ? 'CHAT VIEW' : 'RAW TERM'" not in app_jsx

    # 2. .node-subbar does not force space-between right-alignment, and .subbar-tools-row centers via margin: 0 auto
    subbar_match = re.search(r"\.node-subbar\s*\{([^}]*)\}", app_css, re.DOTALL)
    assert subbar_match is not None
    subbar_body = subbar_match.group(1)
    assert "space-between" not in subbar_body

    tools_match = re.search(r"\.subbar-tools-row\s*\{([^}]*)\}", app_css, re.DOTALL)
    assert tools_match is not None
    tools_body = tools_match.group(1)
    assert "margin: 0 auto" in tools_body or "margin-inline: auto" in tools_body
