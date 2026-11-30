"""管理端招考审核 API。"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ....core.database import get_db
from ....core.security import get_current_user
from ....models.models import RecruitmentInfo, SysUser
from ....services.obsidian_review_sync import sync_job_review

router = APIRouter(prefix="/api/admin/jobs", tags=["管理端-招考"])


class JobReviewRequest(BaseModel):
    action: Literal["approve", "reject"]
    reason: str = ""


def _require_admin(user: SysUser) -> None:
    if (user.role_level or 0) < 2:
        raise HTTPException(status_code=403, detail="仅管理员可审核招考信息")


@router.post("/{job_id}/review", summary="审核招考信息")
def review_job(
    job_id: int,
    body: JobReviewRequest,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require_admin(current_user)
    job = db.query(RecruitmentInfo).filter(RecruitmentInfo.recruitment_id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="招考信息不存在")
    if job.parse_status not in ("pending", "published", "rejected"):
        raise HTTPException(status_code=400, detail="当前招考状态不可审核")
    if body.action == "reject" and not body.reason.strip():
        raise HTTPException(status_code=400, detail="拒绝原因不能为空")

    job.parse_status = "published" if body.action == "approve" else "rejected"
    job.status = 1 if body.action == "approve" else 0
    db.commit()
    db.refresh(job)
    sync_job_review(job.recruitment_id, job.parse_status)
    return {
        "recruitment_id": job.recruitment_id,
        "parse_status": job.parse_status,
        "status": job.status,
    }
