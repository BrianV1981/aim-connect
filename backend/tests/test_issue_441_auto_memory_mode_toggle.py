import json
import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main
import routes_sessions
from workspace_mode import (
    WorkspaceModeError,
    clear_workspace_mode_cache,
    detect_workspace_os_mode,
    execute_workspace_mode_cli,
    is_upstream_aim_joshua_repo,
)


@pytest.fixture(autouse=True)
def _reset_mode_caches():
    clear_workspace_mode_cache()
    yield
    clear_workspace_mode_cache()


@pytest.fixture
def admin_token():
    tok = "m" * 64
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 3600,
        "user": "operator",
        "role": "admin",
        "prefix": "",
    }
    yield tok
    main.VALID_API_TOKENS.pop(tok, None)


def _install_fake_aim_mode_launcher(repo_dir: Path) -> Path:
    """Create an executable `./aim` launcher implementing `aim-joshua#215` `mode {status|toggle|auto|developer} --json`."""
    (repo_dir / "joshua_os" / ".aim_core").mkdir(parents=True, exist_ok=True)
    (repo_dir / "memory-wiki" / "pages").mkdir(parents=True, exist_ok=True)
    (repo_dir / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
    (repo_dir / "HANDOFF.md").write_text("# Handoff\n", encoding="utf-8")
    script = repo_dir / "aim"
    script.write_text(
        """#!/usr/bin/env python3
import json, pathlib, sys

root = pathlib.Path(__file__).resolve().parent
args = sys.argv[1:]
if not args or args[0] != "mode":
    sys.exit(2)

action = args[1] if len(args) > 1 and not args[1].startswith("--") else "status"
tpl = "personal"
if "--template" in args:
    idx = args.index("--template")
    if idx + 1 < len(args):
        tpl = args[idx + 1]

vcfg = root / "config" / "vessel.json"
prev_vessel = vcfg.is_file()
prev_mode = "vessel" if prev_vessel else "developer"

if action == "status":
    cur_vessel = prev_vessel
elif action == "toggle":
    cur_vessel = not prev_vessel
elif action in ("auto", "vessel", "easy", "on"):
    cur_vessel = True
elif action in ("developer", "dev", "standard", "off"):
    cur_vessel = False
else:
    print(json.dumps({"ok": False, "error": f"bad action {action}"}))
    sys.exit(2)

if cur_vessel and not vcfg.is_file():
    (root / "config").mkdir(parents=True, exist_ok=True)
    vcfg.write_text(json.dumps({
        "mode": "vessel",
        "vessel_name": f"{root.name} Vessel",
        "template": tpl,
        "model_context_window": 1000000,
        "handoff_warn_tokens": 300000,
        "handoff_cliff_tokens": 500000,
        "two_tier_autonomy": True,
    }), encoding="utf-8")
    (root / "VESSEL.md").write_text("# Vessel Card\\n", encoding="utf-8")
    (root / "profile.md").write_text("# Profile\\n", encoding="utf-8")
elif not cur_vessel and vcfg.is_file():
    vcfg.unlink()
    for fn in ("VESSEL.md", "profile.md"):
        p = root / fn
        if p.exists():
            p.unlink()

print(json.dumps({
    "ok": True,
    "changed": prev_vessel != cur_vessel,
    "previous_mode": prev_mode,
    "mode": "vessel" if cur_vessel else "developer",
    "auto_memory": cur_vessel,
    "mode_label": "Auto Memory Mode" if cur_vessel else "Developer GitOps Mode",
    "template": tpl if cur_vessel else None,
    "vessel_name": f"{root.name} Vessel" if cur_vessel else None,
    "workspace_dir": str(root),
    "is_upstream_kernel": False,
    "has_developer_snapshot": True,
    "has_conversations_db": cur_vessel,
    "has_memory_wiki": True,
}))
""",
        encoding="utf-8",
    )
    os.chmod(script, 0o755)
    return script


def test_is_upstream_aim_joshua_repo_and_kernel_lock(tmp_path):
    """#441: Upstream aim-joshua kernel repo is flagged is_upstream_kernel=True and refused on mode toggle."""
    upstream_by_name = tmp_path / "aim-joshua"
    _install_fake_aim_mode_launcher(upstream_by_name)
    assert is_upstream_aim_joshua_repo(upstream_by_name) is True

    det = detect_workspace_os_mode(upstream_by_name)
    assert det["os_mode"] == "joshua"
    assert det["is_joshua_enabled"] is True
    assert det["is_upstream_kernel"] is True

    with pytest.raises(WorkspaceModeError) as exc_info:
        execute_workspace_mode_cli(upstream_by_name, action="auto")
    assert exc_info.value.status_code == 409
    assert exc_info.value.payload.get("is_upstream_kernel") is True

    # Also detects renamed clone via pyproject.toml name = "aim-joshua"
    renamed_kernel = tmp_path / "kernel-checkout"
    _install_fake_aim_mode_launcher(renamed_kernel)
    (renamed_kernel / "pyproject.toml").write_text('[project]\nname = "aim-joshua"\nversion = "1.12.0"\n', encoding="utf-8")
    assert is_upstream_aim_joshua_repo(renamed_kernel) is True


def test_session_mode_api_roundtrip_developer_to_auto_and_back(tmp_path, monkeypatch, admin_token):
    """#441: GET/POST /api/sessions/{name}/mode round-trips developer <-> vessel via './aim mode --json' and invalidates caches."""
    consumer = tmp_path / "my-product"
    _install_fake_aim_mode_launcher(consumer)

    upstream = tmp_path / "aim-joshua"
    _install_fake_aim_mode_launcher(upstream)

    class DummyRes:
        def __init__(self, returncode, stdout="", stderr=""):
            self.returncode = returncode
            self.stdout = stdout
            self.stderr = stderr

    real_run = routes_sessions.subprocess.run
    unset_calls = []

    def fake_tmux_run(cmd, **kwargs):
        if isinstance(cmd, list) and cmd and cmd[0] == "tmux":
            if cmd[:3] == ["tmux", "list-panes", "-t"]:
                target = cmd[3]
                if target == "=my-product":
                    return DummyRes(0, f"{consumer}@@@opencode\n")
                if target == "=aim-joshua":
                    return DummyRes(0, f"{upstream}@@@agy\n")
                return DummyRes(1, "", "can't find session")
            if cmd[:3] == ["tmux", "set-option", "-t"]:
                unset_calls.append(cmd)
                return DummyRes(0, "")
        return real_run(cmd, **kwargs)

    monkeypatch.setattr(routes_sessions.subprocess, "run", fake_tmux_run)

    client = TestClient(main.app)
    headers = {"X-API-Token": admin_token}

    # 1. Initial status: Developer GitOps Mode
    r_status = client.get("/api/sessions/my-product/mode", headers=headers)
    assert r_status.status_code == 200
    st_body = r_status.json()
    assert st_body["ok"] is True
    assert st_body["mode"] == "developer"
    assert st_body["auto_memory"] is False
    assert st_body["os_mode"] == "joshua"

    # 2. Switch to Auto Memory Mode (`target="auto"`, `template="concierge"`)
    r_on = client.post(
        "/api/sessions/my-product/mode",
        headers=headers,
        json={"target": "auto", "template": "concierge"},
    )
    assert r_on.status_code == 200
    on_body = r_on.json()
    assert on_body["ok"] is True
    assert on_body["changed"] is True
    assert on_body["previous_mode"] == "developer"
    assert on_body["mode"] == "vessel"
    assert on_body["auto_memory"] is True
    assert on_body["os_mode"] == "joshua-vessel"
    assert on_body["controlled_memory"] is True
    assert on_body["template"] == "concierge"
    assert on_body["vessel_meta"]["template"] == "concierge"
    assert any("@aim_os_mode" in c for c in unset_calls)

    # Zero-subprocess static detector immediately sees Auto Memory Mode
    det_now = detect_workspace_os_mode(consumer)
    assert det_now["os_mode"] == "joshua-vessel"
    assert det_now["is_joshua_enabled"] is True

    # 3. Switch back to Developer GitOps Mode (`target="developer"`)
    r_off = client.post(
        "/api/sessions/my-product/mode",
        headers=headers,
        json={"target": "developer"},
    )
    assert r_off.status_code == 200
    off_body = r_off.json()
    assert off_body["ok"] is True
    assert off_body["changed"] is True
    assert off_body["previous_mode"] == "vessel"
    assert off_body["mode"] == "developer"
    assert off_body["auto_memory"] is False
    assert off_body["os_mode"] == "joshua"
    assert off_body["controlled_memory"] is False

    # 4. Upstream aim-joshua kernel session refuses toggle with 409
    r_kernel = client.post(
        "/api/sessions/aim-joshua/mode",
        headers=headers,
        json={"target": "toggle"},
    )
    assert r_kernel.status_code == 409
    assert "aim-joshua" in r_kernel.json()["detail"]

    # 5. Protected system session refuses toggle with 400
    r_sys = client.post(
        "/api/sessions/aim-connect-workspace/mode",
        headers=headers,
        json={"target": "toggle"},
    )
    assert r_sys.status_code == 400
