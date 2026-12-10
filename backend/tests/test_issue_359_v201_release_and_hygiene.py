import json
import re
import subprocess
from pathlib import Path

import opencode_providers


REPO_ROOT = Path(__file__).resolve().parents[2]


def test_conn_004_version_manifests_match_latest_changelog_heading():
    """#359 (CONN-004): VERSION, frontend/package.json, and frontend/package-lock.json must match top CHANGELOG.md release."""
    changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    m = re.search(r"^## \[(v\d+\.\d+\.\d+)\]", changelog, flags=re.MULTILINE)
    assert m is not None, "CHANGELOG.md missing ## [vX.Y.Z] heading"
    expected_v_tag = m.group(1)  # e.g. v2.0.1
    expected_semver = expected_v_tag.lstrip("v")  # e.g. 2.0.1

    version_txt = (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
    assert version_txt == expected_v_tag and version_txt.startswith("v2.")

    pkg = json.loads((REPO_ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    assert pkg["version"] == expected_semver

    pkg_lock = json.loads((REPO_ROOT / "frontend" / "package-lock.json").read_text(encoding="utf-8"))
    assert pkg_lock["version"] == expected_semver
    assert pkg_lock.get("packages", {}).get("", {}).get("version") == expected_semver


def test_conn_024_no_personal_operator_email_or_dead_opencode_setenv_helper():
    """#359 (CONN-024): No tracked file contains operator personal @gmail.com literal or dead bwrap setenv helper."""
    forbidden_email = "brianv1981" + "@" + "gmail.com"
    forbidden_helper = "opencode_bwrap_" + "setenv"
    assert not hasattr(opencode_providers, forbidden_helper)

    tracked = subprocess.run(
        ["git", "ls-files"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()

    violations = []
    for rel in tracked:
        if rel.endswith((".png", ".jpg", ".jpeg", ".gif", ".ico", ".svg", ".webp")):
            continue
        p = REPO_ROOT / rel
        if not p.is_file():
            continue
        txt = p.read_text(encoding="utf-8", errors="ignore")
        if forbidden_email in txt.lower():
            violations.append(f"{rel} contains personal operator email")
        if forbidden_helper in txt:
            violations.append(f"{rel} references dead helper {forbidden_helper}")

    assert not violations, "CONN-024 violations:\n" + "\n".join(violations)
