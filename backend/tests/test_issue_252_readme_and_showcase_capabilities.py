from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
README = ROOT / "README.md"


def test_readme_documents_live_ui_hud_prompt_cards_amail_browser_hygiene_and_ecosystem():
    """#252: README must document the best live cockpit features and ecosystem companions shown in the showcase."""
    text = README.read_text(encoding="utf-8")
    lowered = text.lower()
    required = [
        "prompt cards",
        "update_steps",
        "checklist",
        "a-mail",
        "aim-mailbox",
        "about:blank",
        "auto-shutdown",
        "--tab <lease>",
        "aim-office",
        "aim-dash",
        "aim-cron",
        "agents.<domain>",
    ]
    for phrase in required:
        assert phrase in lowered, f"README missing showcase capability: {phrase}"
    assert "sovereign" not in lowered
    lines = text.splitlines()
    top_35 = "\n".join(lines[:35])
    assert "https://brianv1981.github.io/aim-connect/" in top_35
    assert "docs/screenshots/emerald-matrix-showcase.png" in top_35
