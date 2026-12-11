# -*- coding: utf-8 -*-
"""徽章包导入的离线单测：不连生产库，只验证契约与寻址。"""
from __future__ import annotations

import io
import json
import zipfile

import pytest
from PIL import Image

from app.core.config import settings
from app.services import badge_pack_service as service


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (1, 1), (255, 0, 0, 255)).save(buf, format="PNG")
    return buf.getvalue()


def _pack_zip(pack_id: str = "badge-pack-test-01", version: str = "1.0.0") -> bytes:
    pack = {
        "schema_version": 1,
        "pack_id": pack_id,
        "version": version,
        "name": "测试徽章包",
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
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("pack.json", json.dumps(pack, ensure_ascii=False))
        archive.writestr("assets/first_exam.png", _png_bytes())
    return buf.getvalue()


@pytest.fixture
def pack_root(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "BADGE_PACK_DIR", str(tmp_path))
    return tmp_path


def test_import_publishes_and_maps_by_condition_code(db_session, pack_root):
    result = service.import_zip(db_session, _pack_zip(), user_id=None)
    assert result["ok"] is True
    assert result["pack_id"] == "badge-pack-test-01"
    assert result["badges"] == 1

    mapping = service.published_badge_map(db_session)
    assert mapping["first_exam"]["image_url"].endswith("/assets/first_exam.png")
    assert (
        pack_root / "badge-pack-test-01" / "1.0.0" / "assets" / "first_exam.png"
    ).is_file()


def test_duplicate_pack_version_is_rejected(db_session, pack_root):
    service.import_zip(db_session, _pack_zip(), user_id=None)
    with pytest.raises(service.BadgePackError, match="版本已存在"):
        service.import_zip(db_session, _pack_zip(), user_id=None)


def test_path_traversal_is_rejected(db_session, pack_root):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("../pack.json", "{}")
    with pytest.raises(service.BadgePackError, match="路径非法"):
        service.import_zip(db_session, buf.getvalue(), user_id=None)
