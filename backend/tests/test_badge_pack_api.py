# -*- coding: utf-8 -*-
"""徽章包导入/下架接口的角色与状态测试。"""
from __future__ import annotations

import io
import json
import zipfile

from PIL import Image

from app.core.config import settings


def _pack_zip() -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (1, 1), (0, 128, 255, 255)).save(buf, format="PNG")
    image = buf.getvalue()
    pack = {
        "schema_version": 1,
        "pack_id": "badge-pack-api-01",
        "version": "1.0.0",
        "name": "接口测试徽章包",
        "owner": "tester",
        "published_at": "2026-12-10T20:00:00+08:00",
        "badges": [
            {
                "badge_key": "first_exam",
                "name": "首次开考",
                "tier": "bronze",
                "image": "assets/first_exam.png",
            }
        ],
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("pack.json", json.dumps(pack, ensure_ascii=False))
        archive.writestr("assets/first_exam.png", image)
    return out.getvalue()


def _upload(client, headers):
    return client.post(
        "/api/admin/badge-packs/import",
        headers=headers,
        files={"file": ("pack.zip", _pack_zip(), "application/zip")},
    )


def test_list_requires_login(client):
    response = client.get("/api/badge-packs")
    assert response.status_code == 401


def test_public_list_is_empty(client, auth_headers):
    response = client.get("/api/badge-packs", headers=auth_headers)
    assert response.status_code == 200
    assert response.json()["total"] == 0


def test_import_requires_admin(client, auth_headers):
    response = _upload(client, auth_headers)
    assert response.status_code == 403


def test_admin_import_then_public_list_and_asset(
    client, admin_headers, auth_headers, tmp_path, monkeypatch
):
    monkeypatch.setattr(settings, "BADGE_PACK_DIR", str(tmp_path))
    response = _upload(client, admin_headers)
    assert response.status_code == 200, response.text
    assert response.json()["pack_id"] == "badge-pack-api-01"

    listed = client.get("/api/badge-packs", headers=auth_headers).json()
    assert listed["total"] == 1
    assert listed["items"][0]["badges"] == 1

    asset = client.get(
        "/api/badge-packs/assets/badge-pack-api-01/1.0.0/assets/first_exam.png"
    )
    assert asset.status_code == 200
    assert asset.headers["content-type"].startswith("image/")


def test_revoke_hides_pack(client, admin_headers, auth_headers, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "BADGE_PACK_DIR", str(tmp_path))
    assert _upload(client, admin_headers).status_code == 200

    response = client.post(
        "/api/admin/badge-packs/badge-pack-api-01/1.0.0/revoke",
        headers=admin_headers,
    )
    assert response.status_code == 200
    assert client.get("/api/badge-packs", headers=auth_headers).json()["total"] == 0
