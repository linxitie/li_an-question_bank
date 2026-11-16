"""管理端审核中心：待审核数量统计。"""

from __future__ import annotations

from datetime import datetime, time

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from ....core.database import get_db
from ....core.security import get_current_user
from ....models.models import EssayQuote, NewsArticle, RecruitmentInfo, SysUser

router = APIRouter(prefix="/api/admin/review", tags=["管理端-审核中心"])


def _require_admin(user: SysUser) -> None:
    if (user.role_level or 0) < 2:
        raise HTTPException(status_code=403, detail="仅管理员可查看审核统计")


@router.get("/pending-count", summary="待审核内容数量")
def pending_count(
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require_admin(current_user)

    news = (
        db.query(func.count(NewsArticle.news_id))
        .filter(NewsArticle.review_status == "pending")
        .scalar()
        or 0
    )
    quotes = (
        db.query(func.count(EssayQuote.quote_id))
        .filter(EssayQuote.review_status == "pending")
        .scalar()
        or 0
    )
    jobs = (
        db.query(func.count(RecruitmentInfo.recruitment_id))
        .filter(RecruitmentInfo.parse_status == "pending")
        .scalar()
        or 0
    )

    today_start = datetime.combine(datetime.now().date(), time.min)
    news_today = (
        db.query(func.count(NewsArticle.news_id))
        .filter(
            NewsArticle.review_status == "pending",
            NewsArticle.create_time >= today_start,
        )
        .scalar()
        or 0
    )
    quotes_today = (
        db.query(func.count(EssayQuote.quote_id))
        .filter(
            EssayQuote.review_status == "pending",
            EssayQuote.create_time >= today_start,
        )
        .scalar()
        or 0
    )
    jobs_today = (
        db.query(func.count(RecruitmentInfo.recruitment_id))
        .filter(
            RecruitmentInfo.parse_status == "pending",
            RecruitmentInfo.create_time >= today_start,
        )
        .scalar()
        or 0
    )

    return {
        "news": news,
        "quotes": quotes,
        "jobs": jobs,
        "total": news + quotes + jobs,
        "today_new": news_today + quotes_today + jobs_today,
    }
