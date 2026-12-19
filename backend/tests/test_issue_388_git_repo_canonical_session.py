import time
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
import main


@pytest.fixture
def admin_token():
    tok = "test-admin-token-388"
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 1800,
        "user": "admin",
        "role": "admin",
        "prefix": "",
    }
    yield tok
    main.VALID_API_TOKENS.pop(tok, None)


def test_repo_with_utility_session_sharing_cwd_stays_non_canonical_and_spawns_canonical(
    tmp_path, monkeypatch, admin_token
):
    """#388: A utility tmux session sharing a repo cwd must not hijack session_name or active status."""
    repo_dir = tmp_path / "baseball-mmo"
    (repo_dir / ".git").mkdir(parents=True)

    monkeypatch.setenv("AIM_PROJECT_SEARCH_PATHS", str(tmp_path))
    monkeypatch.setenv("AIM_TMUX_SETTINGS_FILE", str(tmp_path / "tmux_settings.json"))
    monkeypatch.setenv("AIM_DASHBOARD_CONFIG_FILE", str(tmp_path / "dash.json"))
    monkeypatch.setenv("AIM_TMUX_CONF", str(tmp_path / ".tmux.conf"))

    # Only the utility dev server session is alive in repo_dir; canonical 'baseball-mmo' crashed.
    mock_hierarchy = {
        "baseball-phase0-dev": {
            "windows": {
                "@1": {
                    "active": True,
                    "panes": [{"id": "%1", "cmd": "node", "active": True, "path": str(repo_dir)}],
                }
            }
        },
        "aim-connect-workspace": {
            "windows": {
                "@2": {
                    "active": True,
                    "panes": [{"id": "%2", "cmd": "python3", "active": True, "path": str(repo_dir)}],
                }
            }
        },
        "agent-1": {
            "windows": {
                "@3": {
                    "active": True,
                    "panes": [{"id": "%3", "cmd": "agy", "active": True, "path": str(repo_dir)}],
                }
            }
        },
    }

    client = TestClient(main.app)
    with patch("tmux_workspace_manager.get_active_tmux_hierarchy", return_value=mock_hierarchy):
        resp = client.get("/api/projects/repos", headers={"x-api-token": admin_token})
        assert resp.status_code == 200
        repos = resp.json()["repos"]
        assert len(repos) == 1
        repo = repos[0]
        assert repo["name"] == "baseball-mmo"
        assert repo["session_name"] == "baseball-mmo"
        assert repo["active"] is False
        assert repo["aliases"] == ["baseball-phase0-dev"]

    ok_proc = MagicMock(returncode=0, stderr="")
    with patch("routes_sessions.subprocess.run", return_value=ok_proc) as mock_run:
        spawn_resp = client.post(
            "/api/sessions",
            json={
                "name": repo["session_name"],
                "cwd": repo["path"],
                "agent": "agy",
                "resume": True,
            },
            headers={"x-api-token": admin_token},
        )
        assert spawn_resp.status_code == 200
        assert spawn_resp.json()["session"] == "baseball-mmo"
        calls = [c[0][0] for c in mock_run.call_args_list]
        assert ["tmux", "new-session", "-d", "-s", "baseball-mmo", "-c", str(repo_dir.resolve())] in calls


def test_repo_with_both_canonical_and_utility_session_prefers_canonical_and_lists_aliases(
    tmp_path, monkeypatch, admin_token
):
    """#388: When canonical session and utility session both exist, canonical wins and utility appears in aliases."""
    repo_dir = tmp_path / "my.repo"
    (repo_dir / ".git").mkdir(parents=True)

    monkeypatch.setenv("AIM_PROJECT_SEARCH_PATHS", str(tmp_path))
    monkeypatch.setenv("AIM_TMUX_SETTINGS_FILE", str(tmp_path / "tmux_settings.json"))
    monkeypatch.setenv("AIM_DASHBOARD_CONFIG_FILE", str(tmp_path / "dash.json"))
    monkeypatch.setenv("AIM_TMUX_CONF", str(tmp_path / ".tmux.conf"))

    # Utility session alone -> active=False, canonical session_name='my-repo'
    utility_only = {
        "my-dev-server": {
            "windows": {
                "@1": {
                    "active": True,
                    "panes": [{"id": "%1", "cmd": "vite", "active": True, "path": str(repo_dir)}],
                }
            }
        }
    }
    client = TestClient(main.app)
    with patch("tmux_workspace_manager.get_active_tmux_hierarchy", return_value=utility_only):
        resp = client.get("/api/projects/repos", headers={"x-api-token": admin_token})
        assert resp.status_code == 200
        repo = resp.json()["repos"][0]
        assert repo["session_name"] == "my-repo"
        assert repo["active"] is False
        assert repo["aliases"] == ["my-dev-server"]

    # Both canonical ('my-repo') and utility ('my-dev-server') -> active=True, session_name='my-repo', aliases=['my-dev-server']
    both_sessions = {
        **utility_only,
        "my-repo": {
            "windows": {
                "@2": {
                    "active": True,
                    "panes": [{"id": "%2", "cmd": "agy", "active": True, "path": str(repo_dir)}],
                }
            }
        },
    }
    with patch("tmux_workspace_manager.get_active_tmux_hierarchy", return_value=both_sessions):
        resp = client.get("/api/projects/repos", headers={"x-api-token": admin_token})
        assert resp.status_code == 200
        repo = resp.json()["repos"][0]
        assert repo["session_name"] == "my-repo"
        assert repo["active"] is True
        assert repo["aliases"] == ["my-dev-server"]
