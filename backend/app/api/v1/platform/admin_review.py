"""管理端审核中心：待审核数量统计。"""

from __future__ import annotations

import json
from datetime import datetime, time, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from ....core.database import get_db
from ....core.security import get_current_user
from ....services.quote_enrich_service import enrich_exam_points
from ....models.models import (
    ContentSource,
    EssayQuote,
    NewsArticle,
    NewsReview,
    QuoteReview,
    RecruitmentInfo,
    SysUser,
)

router = APIRouter(prefix="/api/admin/review", tags=["管理端-审核中心"])
router_v1 = APIRouter(prefix="/api/v1/admin/review", tags=["管理端-审核中心"])


def _require_admin(user: SysUser) -> None:
    if (user.role_level or 0) < 2:
        raise HTTPException(status_code=403, detail="仅管理员可查看审核统计")


def _parse_points(value: str | None) -> list[str]:
    try:
        data = json.loads(value or "[]")
        return [str(item) for item in data if str(item).strip()][:3] if isinstance(data, list) else []
    except (TypeError, ValueError):
        return [item.strip() for item in (value or "").split(",") if item.strip()][:3]


@router.get("/pending-count", summary="待审核内容数量")
def pending_count(
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require_admin(current_user)

    # 新闻抓取后自动发布，不进入人工审核队列。
    news = 0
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
    news_today = 0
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


def _pending_totals(db: Session) -> tuple[int, int, int]:
    # 新闻自动发布，审核中心只统计金句和招考。
    news = 0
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
    return news, quotes, jobs


def _daily_counts(db: Session, model, column, start: datetime) -> dict[str, int]:
    rows = (
        db.query(func.date(column), func.count())
        .filter(column >= start)
        .group_by(func.date(column))
        .all()
    )
    return {str(day): count for day, count in rows if day}


@router_v1.get("/stats", summary="审核中心统计")
def review_stats(
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require_admin(current_user)
    today = datetime.now().date()
    days = [today - timedelta(days=offset) for offset in range(6, -1, -1)]
    start = datetime.combine(days[0], time.min)
    added: dict[str, int] = {day.isoformat(): 0 for day in days}
    reviewed: dict[str, int] = {day.isoformat(): 0 for day in days}

    for model, column in (
        (NewsArticle, NewsArticle.create_time),
        (EssayQuote, EssayQuote.create_time),
        (RecruitmentInfo, RecruitmentInfo.create_time),
    ):
        for day, count in _daily_counts(db, model, column, start).items():
            if day in added:
                added[day] += count
    for model, column in (
        (NewsReview, NewsReview.created_at),
        (QuoteReview, QuoteReview.created_at),
    ):
        for day, count in _daily_counts(db, model, column, start).items():
            if day in reviewed:
                reviewed[day] += count

    news, quotes, jobs = _pending_totals(db)
    total = news + quotes + jobs
    today_start = datetime.combine(today, time.min)
    reviewed_today = (
        db.query(func.count(NewsReview.review_id))
        .filter(NewsReview.created_at >= today_start)
        .scalar()
        or 0
    ) + (
        db.query(func.count(QuoteReview.review_id))
        .filter(QuoteReview.created_at >= today_start)
        .scalar()
        or 0
    )
    today_new = (
        # 新闻自动发布，不计入待办新增。
        0
    ) + (
        db.query(func.count(EssayQuote.quote_id))
        .filter(EssayQuote.review_status == "pending", EssayQuote.create_time >= today_start)
        .scalar()
        or 0
    ) + (
        db.query(func.count(RecruitmentInfo.recruitment_id))
        .filter(
            RecruitmentInfo.parse_status == "pending",
            RecruitmentInfo.create_time >= today_start,
        )
        .scalar()
        or 0
    )

    return {
        "today_new": today_new,
        "trend": [
            {
                "date": day.isoformat(),
                "label": day.strftime("%m-%d"),
                "added": added[day.isoformat()],
                "reviewed": reviewed[day.isoformat()],
            }
            for day in days
        ],
        "pending_ratio": {"news": news, "quotes": quotes, "jobs": jobs, "total": total},
        "performance": {
            "reviewed_today": reviewed_today,
            "remaining": total,
            "estimated_minutes": total * 2,
        },
    }


@router_v1.get("/items", summary="审核中心待审列表")
def review_items(
    type: str = Query("all", description="all/news/quote/job"),
    min_ai_score: float = Query(0, ge=0, le=100),
    limit: int = Query(20, ge=1, le=100),
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require_admin(current_user)
    items: list[dict] = []

    if type == "news":
        # 新闻抓取后自动发布，不再进入审核列表。
        return {"total": 0, "items": []}

    if type in ("all", "quote"):
        for quote in (
            db.query(EssayQuote)
            .filter(EssayQuote.review_status == "pending")
            .order_by(EssayQuote.create_time.desc())
            .limit(limit)
            .all()
        ):
            source_record = (
                db.query(ContentSource)
                .filter(
                    ContentSource.content_type == "quote",
                    ContentSource.content_id == quote.quote_id,
                )
                .first()
            )
            items.append(
                {
                    "type": "quote",
                    "id": quote.quote_id,
                    "title": (quote.content or "")[:100],
                    "summary": quote.content or "",
                    "summary_status": "completed",
                    "source": quote.source or "",
                    "url": source_record.url if source_record else "",
                    "content": quote.content or "",
                    "translation": quote.translation or "",
                    "explanation": quote.explanation or "",
                    "category": quote.category or "",
                    "exam_points": _parse_points(quote.exam_points),
                    "ai_score": round(quote.quality_score) if quote.quality_score is not None else None,
                    "created_at": quote.create_time.isoformat() if quote.create_time else "",
                }
            )

    if type in ("all", "job"):
        for job in (
            db.query(RecruitmentInfo)
            .filter(RecruitmentInfo.parse_status == "pending")
            .order_by(RecruitmentInfo.create_time.desc())
            .limit(limit)
            .all()
        ):
            items.append(
                {
                    "type": "job",
                    "id": job.recruitment_id,
                    "title": job.title,
                    "summary": (job.content or "")[:200],
                    "summary_status": "completed",
                    "source": job.source_name or job.organization or "",
                    "url": job.source_url or job.url or "",
                    "content": job.content or "",
                    "category": job.category or "",
                    "organization": job.organization or "",
                    "region": job.region or "",
                    "registration_start": job.registration_start or "",
                    "registration_end": job.registration_end or job.deadline or "",
                    "deadline": job.deadline or "",
                    "exam_points": [],
                    "ai_score": round(job.parse_confidence * 100) if job.parse_confidence is not None else None,
                    "created_at": job.create_time.isoformat() if job.create_time else "",
                }
            )

    if min_ai_score > 0:
        items = [
            item
            for item in items
            if item["ai_score"] is not None and item["ai_score"] >= min_ai_score
        ]
    items.sort(key=lambda item: item["created_at"], reverse=True)
    return {"total": len(items), "items": items[:limit]}


@router_v1.post("/quotes/{quote_id}/exam-points", summary="审核中心现算金句申论考点")
def generate_quote_exam_points(
    quote_id: int,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """管理员在审核中心点按钮现算考点；现代金句与古籍金句均可使用。"""
    _require_admin(current_user)
    quote = db.query(EssayQuote).filter(EssayQuote.quote_id == quote_id).first()
    if not quote:
        raise HTTPException(status_code=404, detail="金句不存在")
    try:
        points = enrich_exam_points(
            quote.content or "",
            quote.category or "",
            quote.source or "",
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"考点生成失败：{exc}")
    except Exception:
        # 不回显 LLM 响应原文，避免把生成内容/敏感输入写进日志或响应。
        raise HTTPException(status_code=502, detail="考点生成失败，请稍后重试")
    quote.exam_points = json.dumps(points, ensure_ascii=False)
    db.commit()
    return {"exam_points": points}

