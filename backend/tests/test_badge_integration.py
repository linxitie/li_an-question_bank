"""徽章生成器接入单测：publish_badge 渲染适配器 + 关联/资产落库。"""
from __future__ import annotations

import base64
import hashlib

import pytest

from app.foundation import config as fcfg
from app.foundation.stores import object as object_store
from app.models.models import Achievement, AchievementBadge
from app.services import badge_integration as bi
from app.services import media_service as ms

PNG = b"\x89PNG\r\n\x1a\n" + b"badge-test" * 32
_SHA = hashlib.sha256(PNG).hexdigest()


def test_badge_kind_maps_to_png():
    # content_type_for("badge", "x.png") 应返回 image/png 而不抛 MediaValidationError
    assert ms.content_type_for("badge", "achievement_1_tier1.png") == "image/png"


def test_achievement_badge_create_and_query(db_session):
    # fixture 已 Base.metadata.create_all 建全部表（含 achievement_badge）
    row = AchievementBadge(achievement_id=1, tier=1, media_asset_id="a" * 32)
    db_session.add(row)
    db_session.commit()
    got = db_session.query(AchievementBadge).filter_by(achievement_id=1, tier=1).one()
    assert got.media_asset_id == "a" * 32


# ---- publish_badge 渲染适配器 ----


@pytest.fixture
def badge_db(db_session, tmp_path, monkeypatch):
    """在 db_session 基础上把对象存储指到临时目录，让 store_bytes 真正落盘。"""
    monkeypatch.setattr(fcfg, "OBJECT_STORE_ROOT", str(tmp_path / "objects"))
    monkeypatch.setattr(ms.settings, "FOUNDATION_ENABLED", True)
    object_store.reset_object_store()
    yield db_session, tmp_path / "objects"
    object_store.reset_object_store()


class _FakeResponse:
    def __init__(self, body, status_code=200, content_type="application/json"):
        self.status_code = status_code
        self.headers = {"content-type": content_type}
        self._body = body

    def json(self):
        return self._body


def _fake_post(url, **kwargs):
    return _FakeResponse(
        {
            "code": 0,
            "data": {
                "pngBase64": base64.b64encode(PNG).decode(),
                "sha256": _SHA,
                "width": 64,
                "height": 64,
                "elapsedMs": 5,
            },
        }
    )


def _make_achievement(db) -> Achievement:
    ach = Achievement(
        category="坚持",
        name="测试成就",
        icon="🏅",
        condition_desc="连续打卡 7 天",
        reward_coins=0,
        trigger_type="streak",
        condition_code="streak_7",
        threshold=7,
    )
    db.add(ach)
    db.commit()
    db.refresh(ach)
    return ach


def test_publish_badge_creates_badge_and_media(badge_db, monkeypatch):
    db, objects_root = badge_db
    ach = _make_achievement(db)
    monkeypatch.setattr(bi.httpx, "post", _fake_post)

    result = bi.publish_badge(db, ach.achievement_id, snapshot_id="snap-123", actor_user_id=7)

    assert result["badge_image_url"].startswith("/api/media/")
    assert result["achievement_id"] == ach.achievement_id

    link = (
        db.query(AchievementBadge)
        .filter_by(achievement_id=ach.achievement_id, tier=1)
        .one()
    )
    assert link.media_asset_id == result["media_asset_id"]
    assert link.generator_snapshot_id == "snap-123"
    assert link.badge_version == 1

    asset = ms.get_asset(db, result["media_asset_id"])
    assert asset.kind == "badge"
    assert asset.sha256 == _SHA
    assert (objects_root / asset.sha256[:2] / asset.sha256).read_bytes() == PNG


def test_publish_badge_republish_increments_version(badge_db, monkeypatch):
    db, _ = badge_db
    ach = _make_achievement(db)
    monkeypatch.setattr(bi.httpx, "post", _fake_post)

    first = bi.publish_badge(db, ach.achievement_id, snapshot_id="snap-1", actor_user_id=7)
    second = bi.publish_badge(db, ach.achievement_id, snapshot_id="snap-2", actor_user_id=7)

    links = (
        db.query(AchievementBadge)
        .filter_by(achievement_id=ach.achievement_id, tier=1)
        .all()
    )
    assert len(links) == 1
    assert links[0].badge_version == 2
    assert links[0].media_asset_id == second["media_asset_id"]
    assert links[0].generator_snapshot_id == "snap-2"


def test_publish_badge_achievement_not_found(badge_db):
    db, _ = badge_db
    with pytest.raises(bi.BadgeRenderError) as excinfo:
        bi.publish_badge(db, 999999, snapshot_id="snap-x", actor_user_id=7)
    assert excinfo.value.code == "BADGE_NOT_FOUND"


# ---- publish_badge 导入本地图片分支（P1） ----


_IMAGE_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk"
    "+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


def test_publish_badge_by_image(badge_db):
    db, objects_root = badge_db
    ach = _make_achievement(db)
    png_bytes = base64.b64decode(_IMAGE_PNG_B64)
    image_base64 = base64.b64encode(png_bytes).decode()

    result = bi.publish_badge(
        db, ach.achievement_id,
        image_base64=image_base64, image_name="b.png", actor_user_id=7,
    )

    assert result["badge_image_url"].startswith("/api/media/")
    assert result["achievement_id"] == ach.achievement_id

    link = (
        db.query(AchievementBadge)
        .filter_by(achievement_id=ach.achievement_id, tier=1)
        .one()
    )
    assert link.media_asset_id == result["media_asset_id"]
    assert link.generator_snapshot_id is None
    assert link.badge_version == 1

    asset = ms.get_asset(db, result["media_asset_id"])
    assert asset.kind == "badge"
    assert asset.sha256 == hashlib.sha256(png_bytes).hexdigest()
    assert (objects_root / asset.sha256[:2] / asset.sha256).read_bytes() == png_bytes


def test_publish_badge_both_sources_rejected(badge_db):
    db, _ = badge_db
    ach = _make_achievement(db)
    with pytest.raises(bi.BadgeRenderError) as excinfo:
        bi.publish_badge(
            db, ach.achievement_id,
            snapshot_id="snap-x", image_base64=_IMAGE_PNG_B64,
            image_name="b.png", actor_user_id=7,
        )
    assert excinfo.value.code == "BADGE_SPEC_INVALID"


def test_publish_badge_invalid_image(badge_db):
    db, _ = badge_db
    ach = _make_achievement(db)
    with pytest.raises(bi.BadgeRenderError) as excinfo:
        bi.publish_badge(
            db, ach.achievement_id,
            image_base64="not-base64!!", image_name="b.png", actor_user_id=7,
        )
    assert excinfo.value.code == "BADGE_SPEC_INVALID"


# ---- 发布端点 + 列表 badge_image_url（Task 5+6） ----


def test_publish_endpoint_requires_admin(client, auth_headers):
    # 非 admin（student）调发布端点 → 403（_require_admin 先于任何发布动作）
    r = client.post(
        "/api/achievements/1/badge",
        json={"snapshot_id": "snap-x"},
        headers=auth_headers,
    )
    assert r.status_code == 403


def test_publish_endpoint_ok(client, admin_headers, badge_db, monkeypatch):
    db, _ = badge_db
    ach = _make_achievement(db)
    monkeypatch.setattr(bi.httpx, "post", _fake_post)

    r = client.post(
        f"/api/achievements/{ach.achievement_id}/badge",
        json={"snapshot_id": "snap-ok"},
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["achievement_id"] == ach.achievement_id
    assert data["badge_image_url"].startswith("/api/media/")


def test_list_returns_badge_image_url(client, auth_headers, badge_db, monkeypatch):
    db, _ = badge_db
    published = _make_achievement(db)
    unpublished = _make_achievement(db)
    monkeypatch.setattr(bi.httpx, "post", _fake_post)
    bi.publish_badge(db, published.achievement_id, snapshot_id="snap-list",
                     actor_user_id=published.achievement_id)

    r = client.get("/api/achievements", headers=auth_headers)
    assert r.status_code == 200, r.text
    items = {
        it["achievement_id"]: it
        for group in r.json()["categories"].values()
        for it in group
    }
    assert items[published.achievement_id]["badge_image_url"] is not None
    assert items[published.achievement_id]["badge_image_url"].startswith("/api/media/")
    assert items[unpublished.achievement_id]["badge_image_url"] is None
