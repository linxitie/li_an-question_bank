# -*- coding: utf-8 -*-
"""管理员徽章包导入/下架（P3B）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from ....core.database import get_db
from ....core.security import get_current_admin
from ....models.models import BadgePack, SysOperationLog, SysUser
from ....services import badge_pack_service as service

router = APIRouter(prefix="/api/admin/badge-packs", tags=["管理员端-徽章包"])


def _log(db: Session, user: SysUser, desc: str, result: str) -> None:
    db.add(
        SysOperationLog(
            user_id=user.user_id,
            user_name=user.username,
            user_role=user.user_type,
            operation_type="徽章包",
            module_name="徽章包管理",
            operation_desc=desc[:500],
            request_method="POST",
            response_result=result[:500],
        )
    )


@router.get("", summary="全部徽章包（含下架）")
async def list_packs(
    current_user: SysUser = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    rows = db.query(BadgePack).order_by(BadgePack.published_at.desc()).all()
    return {
        "total": len(rows),
        "items": [
            {
                "pack_id": row.pack_id,
                "version": row.version,
                "name": row.name,
                "owner": row.owner,
                "status": row.status,
                "badges": len((row.manifest or {}).get("badges") or []),
                "sha256": row.sha256,
                "published_at": row.published_at.isoformat() if row.published_at else None,
            }
            for row in rows
        ],
    }


@router.post("/import", summary="导入徽章 zip（pack.json + assets/）")
async def import_pack(
    file: UploadFile = File(...),
    current_user: SysUser = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    if not (file.filename or "").lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="只接收 .zip")
    data = await file.read(service.MAX_TOTAL_BYTES + 1)
    try:
        result = service.import_zip(db, data, current_user.user_id)
    except service.BadgePackError as exc:
        _log(db, current_user, f"导入徽章包失败：{file.filename}", str(exc))
        db.commit()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _log(db, current_user, f"导入徽章包 {result['pack_id']} v{result['version']}", "success")
    db.commit()
    return result


@router.post("/{pack_id}/{version}/revoke", summary="下架一个徽章包版本")
async def revoke_pack(
    pack_id: str,
    version: str,
    current_user: SysUser = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    row = (
        db.query(BadgePack)
        .filter(BadgePack.pack_id == pack_id, BadgePack.version == version)
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="徽章包不存在")
    row.status = "revoked"
    _log(db, current_user, f"下架徽章包 {pack_id} v{version}", "success")
    db.commit()
    return {"ok": True, "pack_id": pack_id, "version": version, "status": "revoked"}
