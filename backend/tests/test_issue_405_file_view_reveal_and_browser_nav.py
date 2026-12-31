"""TDD suite for #405: /api/file/view, /view-ticket, /reveal, /rename, /duplicate, & Mode A file:// nav."""

import os
import time
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

import main
import routes_browser
import routes_files


@pytest.fixture
def client():
    return TestClient(main.app)


@pytest.fixture
def admin_token():
    tok = "test-admin-token-405"
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 1800,
        "user": "admin",
        "role": "admin",
        "prefix": "",
    }
    yield tok
    main.VALID_API_TOKENS.pop(tok, None)


def test_file_view_ticket_and_directory_code_html_sandboxing(client, admin_token, tmp_path, monkeypatch):
    """#405: /api/file/view-ticket + /api/file/view render folders, escaped code, sandboxed HTML, & reject secrets/traversal."""
    fake_home = tmp_path / "home"
    proj_dir = fake_home / "demo-proj"
    sub_dir = proj_dir / "nested"
    sub_dir.mkdir(parents=True)
    (fake_home / ".ssh").mkdir(parents=True)
    (fake_home / ".ssh" / "id_rsa").write_text("PRIVATE", encoding="utf-8")

    code_file = proj_dir / "app.py"
    code_file.write_text("print('<script>alert(1)</script>')\n", encoding="utf-8")
    html_file = sub_dir / "preview.html"
    html_file.write_text("<html><body><h1>Preview</h1></body></html>", encoding="utf-8")

    monkeypatch.setattr(routes_files, "HOME_DIR", str(fake_home))
    monkeypatch.setattr(routes_files, "AIM_CONNECT_ROOT", str(proj_dir))

    # Unauthenticated view / ticket rejected
    assert client.post("/api/file/view-ticket", json={"path": str(proj_dir)}).status_code in (401, 403)
    assert client.get(f"/api/file/view?path={code_file}").status_code in (401, 403)

    # Mint view ticket for proj_dir
    r_tick = client.post(
        "/api/file/view-ticket",
        headers={"x-api-token": admin_token},
        json={"path": str(proj_dir)},
    )
    assert r_tick.status_code == 200
    vt = r_tick.json()["ticket"]
    assert vt

    # Directory listing works with ?vt= without x-api-token header
    r_dir = client.get(f"/api/file/view?path={proj_dir}&vt={vt}")
    assert r_dir.status_code == 200
    assert "text/html" in r_dir.headers["content-type"]
    assert "app.py" in r_dir.text
    assert "nested" in r_dir.text
    assert f"vt={vt}" in r_dir.text

    # Child code file rendered safely escaped
    r_code = client.get(f"/api/file/view?path={code_file}&vt={vt}")
    assert r_code.status_code == 200
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in r_code.text
    assert "<script>alert(1)</script>" not in r_code.text

    # Raw mode returns plain text
    r_raw = client.get(f"/api/file/view?path={code_file}&vt={vt}&raw=1")
    assert r_raw.status_code == 200
    assert "text/plain" in r_raw.headers["content-type"]
    assert "print('<script>alert(1)</script>')" in r_raw.text

    # HTML preview uses opaque sandbox CSP so local HTML cannot read app origin
    r_html = client.get(f"/api/file/view?path={html_file}&vt={vt}")
    assert r_html.status_code == 200
    assert "sandbox" in r_html.headers.get("content-security-policy", "").lower()
    assert "<h1>Preview</h1>" in r_html.text

    # Protected ~/.ssh remains blocked even with valid ticket
    r_ssh = client.get(f"/api/file/view?path={fake_home / '.ssh' / 'id_rsa'}&vt={vt}")
    assert r_ssh.status_code == 403

    # Ticket scoped to nested/ cannot access sibling app.py outside its scope
    r_sub_tick = client.post(
        "/api/file/view-ticket",
        headers={"x-api-token": admin_token},
        json={"path": str(sub_dir)},
    )
    sub_vt = r_sub_tick.json()["ticket"]
    r_out_scope = client.get(f"/api/file/view?path={code_file}&vt={sub_vt}")
    assert r_out_scope.status_code == 403


def test_file_reveal_rename_and_duplicate_endpoints(client, admin_token, tmp_path, monkeypatch):
    """#405: /api/file/reveal, /api/file/rename, and /api/file/duplicate enforce admin + secure_path."""
    fake_home = tmp_path / "home"
    proj_dir = fake_home / "demo-proj"
    proj_dir.mkdir(parents=True)
    target = proj_dir / "notes.md"
    target.write_text("# Hello", encoding="utf-8")

    monkeypatch.setattr(routes_files, "HOME_DIR", str(fake_home))
    monkeypatch.setattr(routes_files, "AIM_CONNECT_ROOT", str(proj_dir))

    # Reveal resolves Linux + file:// + optional wslpath Windows path
    fake_wsl = MagicMock(returncode=0, stdout="\\\\wsl.localhost\\Ubuntu\\home\\u\\demo-proj\\notes.md\n", stderr="")
    with patch("routes_files.shutil.which", side_effect=lambda cmd: f"/usr/bin/{cmd}" if cmd in ("wslpath", "explorer.exe") else None), \
         patch("routes_files.subprocess.run", return_value=fake_wsl):
        r_rev = client.post(
            "/api/file/reveal",
            headers={"x-api-token": admin_token},
            json={"path": str(target)},
        )
    assert r_rev.status_code == 200
    d_rev = r_rev.json()
    assert d_rev["linux_path"] == str(target)
    assert d_rev["windows_path"].endswith("notes.md")
    assert d_rev["file_uri"] == f"file://{target}"

    # Duplicate creates notes_copy.md
    r_dup = client.post(
        "/api/file/duplicate",
        headers={"x-api-token": admin_token},
        json={"path": str(target)},
    )
    assert r_dup.status_code == 200
    dup_path = r_dup.json()["path"]
    assert os.path.basename(dup_path) == "notes_copy.md"
    assert os.path.isfile(dup_path)

    # Rename rejects traversal / slash
    r_bad_ren = client.post(
        "/api/file/rename",
        headers={"x-api-token": admin_token},
        json={"path": str(target), "new_name": "../evil.md"},
    )
    assert r_bad_ren.status_code == 400

    # Rename conflict returns 409
    r_conf = client.post(
        "/api/file/rename",
        headers={"x-api-token": admin_token},
        json={"path": str(target), "new_name": "notes_copy.md"},
    )
    assert r_conf.status_code == 409

    # Valid rename moves notes.md -> renamed.md
    r_ren = client.post(
        "/api/file/rename",
        headers={"x-api-token": admin_token},
        json={"path": str(target), "new_name": "renamed.md"},
    )
    assert r_ren.status_code == 200
    assert r_ren.json()["new_path"] == str(proj_dir / "renamed.md")
    assert os.path.isfile(proj_dir / "renamed.md")
    assert not target.exists()


def test_browser_normalize_nav_url_safe_file_urls_mode_a_vs_mode_b(tmp_path, monkeypatch):
    """#405: Co-Pilot Browser permits safe file:// inside Mode A secure_path roots, blocks secrets/etc and Mode B."""
    fake_home = tmp_path / "home"
    proj_dir = fake_home / "demo-proj"
    proj_dir.mkdir(parents=True)
    safe_file = proj_dir / "index.html"
    safe_file.write_text("<h1>Hi</h1>", encoding="utf-8")
    (fake_home / ".ssh").mkdir(parents=True)
    ssh_key = fake_home / ".ssh" / "id_rsa"
    ssh_key.write_text("SECRET", encoding="utf-8")

    monkeypatch.setattr(routes_files, "HOME_DIR", str(fake_home))
    monkeypatch.setattr(routes_files, "AIM_CONNECT_ROOT", str(proj_dir))
    monkeypatch.setenv("AIM_ENABLE_HOSTED_MODULES", "false")

    assert routes_browser._normalize_nav_url(f"file://{safe_file}") == f"file://{safe_file}"
    assert routes_browser._normalize_nav_url(f"file://{proj_dir}") == f"file://{proj_dir}"

    with pytest.raises(ValueError):
        routes_browser._normalize_nav_url("file:///etc/passwd")
    with pytest.raises(ValueError):
        routes_browser._normalize_nav_url(f"file://{ssh_key}")
    with pytest.raises(ValueError):
        routes_browser._normalize_nav_url("javascript:alert(1)")

    monkeypatch.setenv("AIM_ENABLE_HOSTED_MODULES", "true")
    with pytest.raises(ValueError):
        routes_browser._normalize_nav_url(f"file://{safe_file}")


def test_file_reveal_launches_wsl_explorer_from_systemd_even_with_hosted_modules(client, admin_token, tmp_path, monkeypatch):
    """#433: /api/file/reveal launches Windows 11 explorer.exe via discovered WSL_INTEROP even when AIM_ENABLE_HOSTED_MODULES=true and PATH lacks /mnt/c/Windows."""
    fake_home = tmp_path / "home"
    proj_dir = fake_home / "My Project"
    proj_dir.mkdir(parents=True)
    target = proj_dir / "notes with spaces.md"
    target.write_text("# Hello", encoding="utf-8")

    monkeypatch.setattr(routes_files, "HOME_DIR", str(fake_home))
    monkeypatch.setattr(routes_files, "AIM_CONNECT_ROOT", str(proj_dir))
    monkeypatch.setenv("AIM_ENABLE_HOSTED_MODULES", "true")
    monkeypatch.delenv("AIM_CONNECT_TEST", raising=False)
    monkeypatch.delenv("AIM_ALLOW_HOST_REVEAL", raising=False)
    monkeypatch.delenv("WSL_INTEROP", raising=False)

    win_file = r"\\wsl.localhost\Ubuntu\home\u\My Project\notes with spaces.md"
    win_dir = r"\\wsl.localhost\Ubuntu\home\u\My Project"
    popen_calls = []

    def fake_popen(cmd, **kwargs):
        popen_calls.append((cmd, kwargs))
        return MagicMock()

    real_isdir = os.path.isdir
    with patch("routes_files._resolve_windows_path", side_effect=lambda p: win_file if p == str(target) else win_dir), \
         patch("routes_files._find_wsl_explorer_binary", return_value="/mnt/c/Windows/explorer.exe"), \
         patch("routes_files._discover_wsl_interop_socket", return_value="/run/WSL/2_interop"), \
         patch("routes_files.os.path.isdir", side_effect=lambda p: True if p == "/mnt/c" else real_isdir(p)), \
         patch("routes_files.subprocess.Popen", side_effect=fake_popen):
        # 1. File reveal uses split ["/select,", win_path] so spaces work cleanly
        r_file = client.post("/api/file/reveal", headers={"x-api-token": admin_token}, json={"path": str(target)})
        assert r_file.status_code == 200
        d_file = r_file.json()
        assert d_file["revealed"] is True
        assert d_file["method"] == "explorer.exe"
        assert d_file["windows_path"] == win_file

        # 2. Directory reveal opens the folder directly
        r_dir = client.post("/api/file/reveal", headers={"x-api-token": admin_token}, json={"path": str(proj_dir)})
        assert r_dir.status_code == 200
        assert r_dir.json()["revealed"] is True
        assert r_dir.json()["method"] == "explorer.exe"

    assert len(popen_calls) == 2
    assert popen_calls[0][0] == ["/mnt/c/Windows/explorer.exe", "/select,", win_file]
    assert popen_calls[0][1]["env"]["WSL_INTEROP"] == "/run/WSL/2_interop"
    assert popen_calls[0][1]["cwd"] == "/mnt/c"
    assert popen_calls[1][0] == ["/mnt/c/Windows/explorer.exe", win_dir]


def test_file_reveal_native_linux_dbus_and_xdg_open_fallback_and_headless_guard(client, admin_token, tmp_path, monkeypatch):
    """#433: Native Linux prefers dbus-send FileManager1.ShowItems, falls back to xdg-open, and stays paths_only when headless or opted out."""
    fake_home = tmp_path / "home"
    proj_dir = fake_home / "demo-proj"
    proj_dir.mkdir(parents=True)
    target = proj_dir / "app.py"
    target.write_text("print(1)\n", encoding="utf-8")

    monkeypatch.setattr(routes_files, "HOME_DIR", str(fake_home))
    monkeypatch.setattr(routes_files, "AIM_CONNECT_ROOT", str(proj_dir))
    monkeypatch.delenv("AIM_CONNECT_TEST", raising=False)
    monkeypatch.delenv("AIM_ALLOW_HOST_REVEAL", raising=False)

    # 1. Native Linux with dbus-send FileManager1.ShowItems succeeding
    with patch("routes_files._resolve_windows_path", return_value=""), \
         patch("routes_files._find_wsl_explorer_binary", return_value=""), \
         patch("routes_files._build_host_file_manager_env", return_value={"DISPLAY": ":0"}), \
         patch("routes_files.shutil.which", side_effect=lambda c: f"/usr/bin/{c}" if c in ("dbus-send", "xdg-open") else None), \
         patch("routes_files.subprocess.run", return_value=MagicMock(returncode=0)) as mock_dbus:
        r_dbus = client.post("/api/file/reveal", headers={"x-api-token": admin_token}, json={"path": str(target)})
        assert r_dbus.status_code == 200
        assert r_dbus.json()["revealed"] is True
        assert r_dbus.json()["method"] == "dbus-filemanager"
        assert "org.freedesktop.FileManager1.ShowItems" in mock_dbus.call_args[0][0]

    # 2. Native Linux fallback to xdg-open when dbus-send fails
    with patch("routes_files._resolve_windows_path", return_value=""), \
         patch("routes_files._find_wsl_explorer_binary", return_value=""), \
         patch("routes_files._build_host_file_manager_env", return_value={"WAYLAND_DISPLAY": "wayland-0"}), \
         patch("routes_files.shutil.which", side_effect=lambda c: f"/usr/bin/{c}" if c in ("dbus-send", "xdg-open") else None), \
         patch("routes_files.subprocess.run", return_value=MagicMock(returncode=1)), \
         patch("routes_files.subprocess.Popen") as mock_xdg:
        r_xdg = client.post("/api/file/reveal", headers={"x-api-token": admin_token}, json={"path": str(target)})
        assert r_xdg.status_code == 200
        assert r_xdg.json()["revealed"] is True
        assert r_xdg.json()["method"] == "xdg-open"
        assert mock_xdg.call_args[0][0] == ["/usr/bin/xdg-open", str(proj_dir)]

    # 3. Headless cloud host (no explorer.exe, no DISPLAY/WAYLAND_DISPLAY) -> paths_only
    with patch("routes_files._resolve_windows_path", return_value=""), \
         patch("routes_files._find_wsl_explorer_binary", return_value=""), \
         patch("routes_files._build_host_file_manager_env", return_value={}):
        r_hl = client.post("/api/file/reveal", headers={"x-api-token": admin_token}, json={"path": str(target)})
        assert r_hl.status_code == 200
        assert r_hl.json()["revealed"] is False
        assert r_hl.json()["method"] == "paths_only"

    # 4. Explicit AIM_ALLOW_HOST_REVEAL=false opt-out blocks launch
    monkeypatch.setenv("AIM_ALLOW_HOST_REVEAL", "false")
    with patch("routes_files._resolve_windows_path", return_value=r"\\wsl.localhost\Ubuntu\home\u\demo-proj\app.py"), \
         patch("routes_files.subprocess.Popen") as mock_blocked:
        r_opt = client.post("/api/file/reveal", headers={"x-api-token": admin_token}, json={"path": str(target)})
        assert r_opt.status_code == 200
        assert r_opt.json()["revealed"] is False
        assert r_opt.json()["method"] == "paths_only"
        mock_blocked.assert_not_called()
