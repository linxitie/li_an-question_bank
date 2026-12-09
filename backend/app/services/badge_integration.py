"""徽章生成器接入：调生成器渲染 -> 落 media_assets -> 写 achievement_badge 关联。

依赖：
- 生成器渲染接口 POST {BADGE_RENDER_URL}/api/render/badge（Task 1）
- media_service.store_bytes 落对象存储（Task 2 已加 kind="badge"）
- AchievementBadge 关联表（Task 3 已加）
"""
from __future__ import annotations

import base64
import hashlib
import logging
import time
from datetime import datetime

import httpx
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.models import Achievement, AchievementBadge
from app.services import media_service as ms

logger = logging.getLogger(__name__)


class BadgeRenderError(Exception):
    """渲染失败，携带错误码。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def publish_badge(
    db: Session,
    achievement_id: int,
    *,
    snapshot_id: str | None = None,
    image_base64: str | None = None,
    image_name: str | None = None,
    actor_user_id: int | None = None,
) -> dict:
    """发布成就徽章图：快照渲染（snapshot_id）或导入本地图片（image_base64），二选一。"""
    ach = db.get(Achievement, achievement_id)
    if ach is None:
        raise BadgeRenderError("BADGE_NOT_FOUND", f"成就 {achievement_id} 不存在")

    has_snap = bool(snapshot_id)
    has_img = bool(image_base64)
    if has_snap == has_img:  # 同为真或同为假
        raise BadgeRenderError(
            "BADGE_SPEC_INVALID", "snapshot_id 与 image_base64 必须二选一"
        )

    trace_id = hashlib.sha1(
        f"{achievement_id}:{snapshot_id or 'imported-image'}:{time.time_ns()}".encode()
    ).hexdigest()[:16]

    if has_snap:
        # ---- 现有渲染分支不变：httpx 调 /api/render/badge → png bytes ----
        t0 = time.monotonic()
        try:
            headers = (
                {"Authorization": f"Bearer {settings.BADGE_RENDER_TOKEN}"}
                if settings.BADGE_RENDER_TOKEN
                else {}
            )
            r = httpx.post(
                f"{settings.BADGE_RENDER_URL}/api/render/badge",
                json={"snapshotId": snapshot_id, "size": 2048, "traceId": trace_id},
                headers=headers,
                timeout=settings.BADGE_RENDER_TIMEOUT_MS / 1000,
            )
        except Exception as exc:  # 连接失败/超时
            elapsed = int((time.monotonic() - t0) * 1000)
            logger.error(
                "徽章渲染上游不可达 traceId=%s achievement=%s err=%s elapsed=%s",
                trace_id, achievement_id, exc, elapsed,
            )
            raise BadgeRenderError("BADGE_UPSTREAM_FAILED", "渲染服务不可达") from exc
        elapsed = int((time.monotonic() - t0) * 1000)
        body = (
            r.json()
            if r.headers.get("content-type", "").startswith("application/json")
            else {}
        )
        if r.status_code != 200 or body.get("code") not in (0, None):
            code = body.get("code") or "BADGE_RENDER_FAILED"
            logger.error(
                "徽章渲染失败 traceId=%s achievement=%s code=%s http=%s elapsed=%s",
                trace_id, achievement_id, code, r.status_code, elapsed,
            )
            raise BadgeRenderError(code, body.get("msg") or "渲染失败")
        png = base64.b64decode(body["data"]["pngBase64"])
        name = f"achievement_{achievement_id}_tier1.png"
        sha256 = body["data"]["sha256"]
    else:
        # ---- 新增导入分支：base64 图片 → 校验 → 落库 ----
        try:
            png = base64.b64decode(image_base64, validate=True)
        except Exception:
            raise BadgeRenderError("BADGE_SPEC_INVALID", "image_base64 不是合法 base64")
        if len(png) > 5 * 1024 * 1024:
            raise BadgeRenderError("BADGE_SPEC_INVALID", "图片超过 5MB")
        ext = (
            "." + (image_name or "").rsplit(".", 1)[-1].lower()
            if image_name and "." in image_name
            else ".png"
        )
        if ext not in (".png", ".jpg", ".jpeg", ".webp") or not ms.image_magic_ok(
            ext, png
        ):
            raise BadgeRenderError("BADGE_SPEC_INVALID", "图片格式不支持或内容损坏")
        name = image_name or f"achievement_{achievement_id}_tier1.png"
        sha256 = hashlib.sha256(png).hexdigest()

    # ---- 两分支共用尾部：store_bytes + achievement_badge 写/更新 ----
    asset = ms.store_bytes(
        db,
        png,
        kind="badge",
        original_name=name,
        created_by=actor_user_id,
        trace_id=trace_id,
        dedupe_key=f"badge:{achievement_id}:{sha256}",
    )
    link = (
        db.query(AchievementBadge)
        .filter_by(achievement_id=achievement_id, tier=1)
        .one_or_none()
    )
    if link:
        link.media_asset_id = asset.asset_id
        link.generator_snapshot_id = snapshot_id
        link.badge_version += 1
        link.updated_at = datetime.now()
    else:
        db.add(
            AchievementBadge(
                achievement_id=achievement_id,
                tier=1,
                media_asset_id=asset.asset_id,
                generator_snapshot_id=snapshot_id,
            )
        )
    db.commit()
    return {
        "achievement_id": achievement_id,
        "tier": 1,
        "media_asset_id": asset.asset_id,
        "badge_image_url": f"/api/media/{asset.asset_id}",
    }
