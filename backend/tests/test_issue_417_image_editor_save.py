"""TDD suite for #417: POST /api/file/image/save (overwrite & save-as-copy)."""

import base64
import time

import pytest
from fastapi.testclient import TestClient

import main
import routes_files

# Minimal valid raster signatures for testing
PNG_BYTES_V1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00"
    b"\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)
PNG_BYTES_V2 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc`\xf8\xcf\x00\x00\x02\x02\x01\x00"
    b"\x0f\x8e\x1a\x8e\x00\x00\x00\x00IEND\xaeB`\x82"
)
JPEG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
WEBP_BYTES = b"RIFF\x18\x00\x00\x00WEBPVP8 \x0c\x00\x00\x00\x30\x01\x00\x9d\x01\x2a\x01\x00\x01\x00"


def _to_data_url(raw: bytes, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"


@pytest.fixture
def client():
    return TestClient(main.app)


@pytest.fixture
def admin_token():
    tok = "test-admin-token-417"
    main.VALID_API_TOKENS[tok] = {
        "expires": time.time() + 1800,
        "user": "admin",
        "role": "admin",
        "prefix": "",
    }
    yield tok
    main.VALID_API_TOKENS.pop(tok, None)


def test_image_save_overwrite_and_copy_workflow(client, admin_token, tmp_path, monkeypatch):
    """#417: Overwrite replaces target atomically; copy writes non-colliding sibling copies."""
    fake_home = tmp_path / "home"
    shots_dir = fake_home / "shots"
    shots_dir.mkdir(parents=True)
    img_path = shots_dir / "roof.png"
    img_path.write_bytes(PNG_BYTES_V1)

    monkeypatch.setattr(routes_files, "HOME_DIR", str(fake_home))
    monkeypatch.setattr(routes_files, "AIM_CONNECT_ROOT", str(shots_dir))

    # Unauthenticated request rejected
    r_unauth = client.post(
        "/api/file/image/save",
        json={"path": str(img_path), "image_base64": _to_data_url(PNG_BYTES_V2, "image/png"), "mode": "overwrite"},
    )
    assert r_unauth.status_code in (401, 403)

    # Save as copy (first copy -> roof_copy.png)
    r_copy1 = client.post(
        "/api/file/image/save",
        headers={"x-api-token": admin_token},
        json={"path": str(img_path), "image_base64": _to_data_url(PNG_BYTES_V2, "image/png"), "mode": "copy"},
    )
    assert r_copy1.status_code == 200
    d_copy1 = r_copy1.json()
    assert d_copy1["mode"] == "copy"
    assert d_copy1["filename"] == "roof_copy.png"
    assert (shots_dir / "roof_copy.png").read_bytes() == PNG_BYTES_V2
    # Original untouched by copy
    assert img_path.read_bytes() == PNG_BYTES_V1

    # Save as copy again -> roof_copy_2.png
    r_copy2 = client.post(
        "/api/file/image/save",
        headers={"x-api-token": admin_token},
        json={"path": str(img_path), "image_base64": _to_data_url(PNG_BYTES_V2, "image/png"), "mode": "copy"},
    )
    assert r_copy2.status_code == 200
    assert r_copy2.json()["filename"] == "roof_copy_2.png"

    # Overwrite original in place
    r_over = client.post(
        "/api/file/image/save",
        headers={"x-api-token": admin_token},
        json={"path": str(img_path), "image_base64": _to_data_url(PNG_BYTES_V2, "image/png"), "mode": "overwrite"},
    )
    assert r_over.status_code == 200
    d_over = r_over.json()
    assert d_over["mode"] == "overwrite"
    assert d_over["path"] == str(img_path)
    assert d_over["size_bytes"] == len(PNG_BYTES_V2)
    assert img_path.read_bytes() == PNG_BYTES_V2


def test_image_save_jpeg_webp_and_svg_copy_conversion(client, admin_token, tmp_path, monkeypatch):
    """#417: Preserves .jpg/.webp extensions, blocks SVG overwrite with PNG, allows SVG save-as-copy PNG."""
    fake_home = tmp_path / "home"
    media_dir = fake_home / "media"
    media_dir.mkdir(parents=True)
    jpg_path = media_dir / "photo.jpg"
    jpg_path.write_bytes(JPEG_BYTES)
    webp_path = media_dir / "banner.webp"
    webp_path.write_bytes(WEBP_BYTES)
    svg_path = media_dir / "diagram.svg"
    svg_path.write_text("<svg xmlns='http://www.w3.org/2000/svg'></svg>", encoding="utf-8")

    monkeypatch.setattr(routes_files, "HOME_DIR", str(fake_home))
    monkeypatch.setattr(routes_files, "AIM_CONNECT_ROOT", str(media_dir))

    # JPEG overwrite with JPEG bytes succeeds
    r_jpg = client.post(
        "/api/file/image/save",
        headers={"x-api-token": admin_token},
        json={"path": str(jpg_path), "image_base64": _to_data_url(JPEG_BYTES, "image/jpeg"), "mode": "overwrite"},
    )
    assert r_jpg.status_code == 200
    assert r_jpg.json()["mime_type"] == "image/jpeg"

    # JPEG overwrite with mismatched PNG bytes rejected (400)
    r_mismatch = client.post(
        "/api/file/image/save",
        headers={"x-api-token": admin_token},
        json={"path": str(jpg_path), "image_base64": _to_data_url(PNG_BYTES_V1, "image/png"), "mode": "overwrite"},
    )
    assert r_mismatch.status_code == 400

    # WebP copy preserves .webp extension
    r_webp = client.post(
        "/api/file/image/save",
        headers={"x-api-token": admin_token},
        json={"path": str(webp_path), "image_base64": _to_data_url(WEBP_BYTES, "image/webp"), "mode": "copy"},
    )
    assert r_webp.status_code == 200
    assert r_webp.json()["filename"] == "banner_copy.webp"

    # SVG direct overwrite rejected (415), but Save as copy writes diagram_copy.png
    r_svg_over = client.post(
        "/api/file/image/save",
        headers={"x-api-token": admin_token},
        json={"path": str(svg_path), "image_base64": _to_data_url(PNG_BYTES_V1, "image/png"), "mode": "overwrite"},
    )
    assert r_svg_over.status_code == 415

    r_svg_copy = client.post(
        "/api/file/image/save",
        headers={"x-api-token": admin_token},
        json={"path": str(svg_path), "image_base64": _to_data_url(PNG_BYTES_V1, "image/png"), "mode": "copy"},
    )
    assert r_svg_copy.status_code == 200
    assert r_svg_copy.json()["filename"] == "diagram_copy.png"
    assert (media_dir / "diagram_copy.png").read_bytes() == PNG_BYTES_V1


def test_image_save_rejects_non_image_payload_and_protected_paths(client, admin_token, tmp_path, monkeypatch):
    """#417: Rejects spoofed non-image bytes, non-image target extensions, and protected ~/.ssh paths."""
    fake_home = tmp_path / "home"
    proj_dir = fake_home / "proj"
    proj_dir.mkdir(parents=True)
    ssh_dir = fake_home / ".ssh"
    ssh_dir.mkdir(parents=True)

    img_path = proj_dir / "shot.png"
    img_path.write_bytes(PNG_BYTES_V1)
    txt_path = proj_dir / "notes.txt"
    txt_path.write_text("hello", encoding="utf-8")
    ssh_img = ssh_dir / "key.png"
    ssh_img.write_bytes(PNG_BYTES_V1)

    monkeypatch.setattr(routes_files, "HOME_DIR", str(fake_home))
    monkeypatch.setattr(routes_files, "AIM_CONNECT_ROOT", str(proj_dir))

    # Non-image payload masquerading as image/png rejected
    bad_b64 = _to_data_url(b"<script>alert(1)</script>", "image/png")
    r_bad = client.post(
        "/api/file/image/save",
        headers={"x-api-token": admin_token},
        json={"path": str(img_path), "image_base64": bad_b64, "mode": "overwrite"},
    )
    assert r_bad.status_code == 400
    assert img_path.read_bytes() == PNG_BYTES_V1

    # Non-image target extension rejected
    r_txt = client.post(
        "/api/file/image/save",
        headers={"x-api-token": admin_token},
        json={"path": str(txt_path), "image_base64": _to_data_url(PNG_BYTES_V2, "image/png"), "mode": "overwrite"},
    )
    assert r_txt.status_code == 415

    # Protected directory rejected
    r_ssh = client.post(
        "/api/file/image/save",
        headers={"x-api-token": admin_token},
        json={"path": str(ssh_img), "image_base64": _to_data_url(PNG_BYTES_V2, "image/png"), "mode": "overwrite"},
    )
    assert r_ssh.status_code == 403
