import json
import sqlite3
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main
import routes_files
import routes_forensics
import routes_sessions
import tmux_workspace_manager as twm
from workspace_mode import (
    clear_workspace_mode_cache,
    compute_vessel_context_tier,
    detect_workspace_os_mode,
)


@pytest.fixture(autouse=True)
def _reset_vessel_cache():
    clear_workspace_mode_cache()
    yield
    clear_workspace_mode_cache()


@pytest.fixture
def admin_token():
    tok = "v" * 64
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 3600,
        "user": "operator",
        "role": "admin",
        "prefix": "",
    }
    yield tok
    main.VALID_API_TOKENS.pop(tok, None)


def _create_vessel_seat(seat_dir: Path, *, gen_number: int = 3, handoff_armed: int = 0, tokens_est: int = 184_000):
    (seat_dir / "config").mkdir(parents=True, exist_ok=True)
    (seat_dir / "memory-wiki" / "pages").mkdir(parents=True, exist_ok=True)
    (seat_dir / "VESSEL.md").write_text("# Vessel Capability Card\n", encoding="utf-8")
    (seat_dir / "profile.md").write_text("# Operator Profile\n", encoding="utf-8")
    (seat_dir / "AGENTS.md").write_text("# Vessel Persona\n", encoding="utf-8")
    (seat_dir / "HANDOFF.md").write_text("# Auto-Managed Working Memory\n", encoding="utf-8")
    (seat_dir / "memory-wiki" / "index.md").write_text("# Index\n", encoding="utf-8")
    (seat_dir / "memory-wiki" / "log.md").write_text("# Log\n", encoding="utf-8")
    (seat_dir / "memory-wiki" / "pages" / "clients.md").write_text("# Clients\n", encoding="utf-8")
    (seat_dir / "memory-wiki" / "pages" / "pricing.md").write_text("# Pricing\n", encoding="utf-8")
    (seat_dir / "config" / "vessel.json").write_text(
        json.dumps(
            {
                "mode": "vessel",
                "vessel_name": "Concierge Vessel",
                "template": "concierge",
                "model_context_window": 1_000_000,
                "handoff_warn_tokens": 300_000,
                "handoff_cliff_tokens": 500_000,
                "two_tier_autonomy": True,
            }
        ),
        encoding="utf-8",
    )

    conn = sqlite3.connect(str(seat_dir / "conversations.db"))
    try:
        conn.execute(
            """
            CREATE TABLE threads (
                thread_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                updated_at REAL NOT NULL,
                message_count INTEGER NOT NULL DEFAULT 0,
                gen_number INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'ACTIVE',
                tokens_est INTEGER NOT NULL DEFAULT 0,
                last_prompt_tokens INTEGER NOT NULL DEFAULT 0,
                handoff_armed INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        conn.execute(
            "INSERT INTO threads VALUES (?, ?, ?, ?, ?, 'SEALED', ?, ?, 0)",
            ("gen-1", "Main Stream", 100.0, 28, 1, 310_000, 305_000),
        )
        conn.execute(
            "INSERT INTO threads VALUES (?, ?, ?, ?, ?, 'ACTIVE', ?, ?, ?)",
            ("gen-cur", "Main Stream", 200.0, 19, gen_number, tokens_est, tokens_est, handoff_armed),
        )
        conn.commit()
    finally:
        conn.close()


def test_detect_workspace_os_mode_distinguishes_vessel_joshua_and_standard(tmp_path):
    """#440: Verify detection across config/vessel.json, CONFIG.json mode=vessel, tmux override, developer joshua, and standard."""
    plain = tmp_path / "plain-app"
    plain.mkdir()
    p_res = detect_workspace_os_mode(plain)
    assert p_res["os_mode"] == "standard"
    assert p_res["controlled_memory"] is False
    assert p_res["vessel_meta"] is None

    # tmux @aim_os_mode=vessel override works even on plain dir
    override_res = detect_workspace_os_mode(plain, tmux_os_mode="vessel")
    assert override_res["os_mode"] == "joshua-vessel"
    assert override_res["controlled_memory"] is True
    assert override_res["default_harness"] == "opencode"

    # Full developer aim-joshua repo
    dev = tmp_path / "dev-joshua"
    (dev / "joshua_os" / ".aim_core").mkdir(parents=True)
    (dev / "AGENTS.md").write_text("# Dev\n", encoding="utf-8")
    d_res = detect_workspace_os_mode(dev)
    assert d_res["os_mode"] == "joshua"
    assert d_res["controlled_memory"] is False
    assert d_res["requires_manual_handoff"] is True
    assert d_res["requires_manual_wiki"] is True

    # CONFIG.json mode="vessel" without config/vessel.json
    core_vessel = tmp_path / "core-vessel"
    (core_vessel / "joshua_os" / ".aim_core").mkdir(parents=True)
    (core_vessel / "joshua_os" / ".aim_core" / "CONFIG.json").write_text(
        json.dumps({"mode": "vessel"}),
        encoding="utf-8",
    )
    cv_res = detect_workspace_os_mode(core_vessel)
    assert cv_res["os_mode"] == "joshua-vessel"
    assert cv_res["controlled_memory"] is True

    # Full Vessel seat with conversations.db GEN #3 + 2 wiki pages
    seat = tmp_path / "concierge-seat"
    _create_vessel_seat(seat, gen_number=3, handoff_armed=1, tokens_est=312_000)
    v_res = detect_workspace_os_mode(seat)
    assert v_res["os_mode"] == "joshua-vessel"
    assert v_res["controlled_memory"] is True
    assert v_res["requires_manual_handoff"] is False
    assert v_res["default_harness"] == "opencode"
    meta = v_res["vessel_meta"]
    assert meta["template"] == "concierge"
    assert meta["gen_number"] == 3
    assert meta["handoff_armed"] is True
    assert meta["message_count"] == 19
    assert meta["db_tokens"] == 312_000
    assert meta["wiki_page_count"] == 2
    assert meta["default_provider"] == "deepseek"

    # Rollover to GEN #4 invalidates mtime cache cleanly
    conn = sqlite3.connect(str(seat / "conversations.db"))
    try:
        conn.execute("UPDATE threads SET status = 'SEALED' WHERE thread_id = 'gen-cur'")
        conn.execute(
            "INSERT INTO threads VALUES ('gen-4', 'Main Stream', 300.0, 2, 4, 'ACTIVE', 8000, 8000, 0)"
        )
        conn.commit()
    finally:
        conn.close()
    # Bump mtime deterministically in case filesystem granularity is coarse
    db_file = seat / "conversations.db"
    st = db_file.stat()
    import os as _os

    _os.utime(db_file, (st.st_atime + 2, st.st_mtime + 2))

    v_res_after = detect_workspace_os_mode(seat)
    assert v_res_after["vessel_meta"]["gen_number"] == 4
    assert v_res_after["vessel_meta"]["handoff_armed"] is False


def test_detect_workspace_os_mode_rejects_symlinks_and_computes_tiers(tmp_path):
    """#440: Symlinked config/vessel.json or conversations.db must be ignored safely."""
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps({"mode": "vessel", "template": "analyst"}), encoding="utf-8")

    spoofed = tmp_path / "spoofed-dir"
    (spoofed / "config").mkdir(parents=True)
    (spoofed / "config" / "vessel.json").symlink_to(outside)

    res = detect_workspace_os_mode(spoofed)
    assert res["os_mode"] == "standard"

    assert compute_vessel_context_tier(120_000) == "normal"
    assert compute_vessel_context_tier(120_000, handoff_armed=True) == "warning"
    assert compute_vessel_context_tier(305_000) == "warning"
    assert compute_vessel_context_tier(500_000) == "critical"


def test_workspace_context_and_slash_commands_adapt_for_joshua_vessel(tmp_path, monkeypatch, admin_token):
    """#440: /api/workspace/context surfaces VESSEL.md & profile.md (no worktrees) and /slash-commands filters /aim-handoff & /aim-memory-wiki."""
    seat = tmp_path / "concierge-seat"
    _create_vessel_seat(seat, gen_number=2)
    # Even if a stray workspace/issue-99 dir exists, Vessel seats suppress developer worktrees
    (seat / "workspace" / "issue-99").mkdir(parents=True)

    dev_repo = tmp_path / "dev-repo"
    (dev_repo / "joshua_os").mkdir(parents=True)
    (dev_repo / "AGENTS.md").write_text("# Dev\n", encoding="utf-8")
    (dev_repo / "HANDOFF.md").write_text("# Handoff\n", encoding="utf-8")
    (dev_repo / "workspace" / "issue-42").mkdir(parents=True)

    # Mock global skill directory containing developer handoff/wiki/gitops skills + general skill
    fake_skills = tmp_path / "global-skills"
    for sk in ("aim-handoff", "aim-memory-wiki", "aim-gitops", "aim-projects", "aim-calc"):
        sdir = fake_skills / sk
        sdir.mkdir(parents=True)
        (sdir / "SKILL.md").write_text(f"---\nname: {sk}\ndescription: {sk} skill\n---\n", encoding="utf-8")

    monkeypatch.setattr(
        routes_files,
        "_resolve_session_cwd",
        lambda session="", explicit_path="": str(seat if session == "vessel-seat" else dev_repo),
    )
    monkeypatch.setattr(
        routes_forensics,
        "_resolve_session_cwd",
        lambda session="", *a, **kw: str(seat if session == "vessel-seat" else dev_repo),
    )
    monkeypatch.setattr(routes_forensics, "_skill_dirs_for_vessel", lambda vessel, cwd: [str(fake_skills)])

    client = TestClient(main.app)
    headers = {"X-API-Token": admin_token}

    # 1. Vessel workspace context
    r_ctx = client.get("/api/workspace/context?session=vessel-seat", headers=headers)
    assert r_ctx.status_code == 200
    body = r_ctx.json()
    assert body["os_mode"] == "joshua-vessel"
    assert body["controlled_memory"] is True
    assert body["vessel_meta"]["gen_number"] == 2
    assert body["worktrees"] == []
    labels = [b["label"] for b in body["brain_files"] if b["exists"]]
    assert "VESSEL.md" in labels
    assert "profile.md" in labels
    assert labels.index("VESSEL.md") < labels.index("HANDOFF.md")

    # Developer workspace context still exposes worktrees and omits VESSEL.md
    r_dev_ctx = client.get("/api/workspace/context?session=dev-repo", headers=headers)
    assert r_dev_ctx.status_code == 200
    dev_body = r_dev_ctx.json()
    assert dev_body["os_mode"] == "joshua"
    assert len(dev_body["worktrees"]) == 1
    assert "VESSEL.md" not in [b["label"] for b in dev_body["brain_files"]]

    # 2. Slash commands filter developer handoff/wiki/gitops skills on Vessel seat only
    r_slash_vessel = client.get("/api/sessions/vessel-seat/slash-commands?vessel=opencode", headers=headers)
    assert r_slash_vessel.status_code == 200
    v_cmds = {c["cmd"] for c in r_slash_vessel.json()["commands"]}
    assert r_slash_vessel.json()["os_mode"] == "joshua-vessel"
    assert "/aim-calc" in v_cmds
    for forbidden in ("/aim-handoff", "/aim-memory-wiki", "/aim-gitops", "/aim-projects"):
        assert forbidden not in v_cmds

    r_slash_dev = client.get("/api/sessions/dev-repo/slash-commands?vessel=opencode", headers=headers)
    assert r_slash_dev.status_code == 200
    d_cmds = {c["cmd"] for c in r_slash_dev.json()["commands"]}
    assert "/aim-handoff" in d_cmds
    assert "/aim-memory-wiki" in d_cmds


def test_discover_git_repos_and_fleet_telemetry_expose_vessel_metadata(tmp_path, monkeypatch):
    """#440: discover_git_repos marks Vessel seats with default_harness=opencode and collect_fleet_telemetry reads GEN #N."""
    seat = tmp_path / "my-concierge"
    _create_vessel_seat(seat, gen_number=5, handoff_armed=0, tokens_est=245_000)

    monkeypatch.setattr(twm, "get_active_tmux_hierarchy", lambda: {})
    repos = twm.discover_git_repos(search_roots=[tmp_path], home_dir=str(tmp_path))
    assert len(repos) == 1
    assert repos[0]["name"] == "my-concierge"
    assert repos[0]["os_mode"] == "joshua-vessel"
    assert repos[0]["default_harness"] == "opencode"
    assert repos[0]["vessel_template"] == "concierge"

    class DummyRes:
        def __init__(self, returncode, stdout=""):
            self.returncode = returncode
            self.stdout = stdout

    def fake_run(cmd, **kwargs):
        if cmd[:3] == ["tmux", "list-panes", "-a"]:
            line = f"my-concierge@@@0@@@main@@@0@@@opencode@@@{seat}@@@4242@@@1@@@1700000000@@@0@@@"
            return DummyRes(0, line + "\n")
        if cmd[:2] == ["tmux", "capture-pane"]:
            return DummyRes(0, "OpenCode TUI ready\n")
        return DummyRes(1, "")

    monkeypatch.setattr(routes_sessions.subprocess, "run", fake_run)
    monkeypatch.setattr(routes_sessions, "_read_browser_leases_telemetry", lambda sessions: ({}, {}))
    monkeypatch.setattr(routes_sessions, "_resolve_agy_brain_tokens_by_workspace", lambda **kw: ({}, {}))
    routes_sessions._PANE_TELEMETRY_CACHE.clear()
    routes_sessions._FLEET_SNAPSHOT_CACHE["ts"] = 0.0
    routes_sessions._FLEET_SNAPSHOT_CACHE["fresh_ts"] = 0.0

    fleet, _ = routes_sessions._collect_fleet_telemetry_uncached(
        ["my-concierge"],
        {"my-concierge"},
        ("my-concierge",),
        now=time.time(),
        force_fresh=True,
        is_real_subprocess=False,
        store_cache=False,
    )
    assert len(fleet) == 1
    item = fleet[0]
    assert item["os_mode"] == "joshua-vessel"
    assert item["controlled_memory"] is True
    assert item["vessel"] == "opencode"
    assert item["tokens_used"] == 245_000
    assert item["tokens_limit"] == 1_000_000
    assert item["tier"] == "normal"
    assert item["vessel_meta"]["gen_number"] == 5
    assert item["vessel_meta"]["template"] == "concierge"
