# -*- coding: utf-8 -*-
"""徽章包公开读取与图片服务（P3B）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ....core.database import get_db
from ....core.security import get_current_user
from ....models.models import BadgePack, SysUser
from ....services import badge_pack_service as service

router = APIRouter(prefix="/api/badge-packs", tags=["徽章包"])


@router.get("", summary="已发布徽章包列表")
async def list_packs(
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(BadgePack)
        .filter(BadgePack.status == "published")
        .order_by(BadgePack.published_at.desc())
        .all()
    )
    return {
        "total": len(rows),
        "items": [
            {
                "pack_id": row.pack_id,
                "version": row.version,
                "name": row.name,
                "owner": row.owner,
                "badges": len((row.manifest or {}).get("badges") or []),
                "published_at": row.published_at.isoformat() if row.published_at else None,
                "sha256": row.sha256,
            }
            for row in rows
        ],
    }


@router.get("/assets/{pack_id}/{version}/{rel:path}", summary="徽章图片")
async def get_asset(pack_id: str, version: str, rel: str):
    try:
        path = service.asset_path(pack_id, version, rel)
    except service.BadgePackError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return FileResponse(
        path,
        media_type="image/webp" if path.suffix.lower() == ".webp" else "image/png",
        headers={"Cache-Control": "public, max-age=86400"},
    )
