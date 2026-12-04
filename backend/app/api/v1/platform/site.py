"""站点公开统计 API。

为什么单独一个模块：
- 关于页需要展示「真实」的内容规模，不能写死营销数字；
- 该接口不涉及任何用户个人信息，允许未登录访问；
- 统计口径必须与列表页一致，否则会出现「页面能刷到 307 题、接口说 500 题」。

口径（2026-12-04 与列表接口对齐）：
- questions: question_bank.status=1 且 audit_status=1
- knowledge_points: knowledge_point.status IS NULL 或 =1
- news: news_article.status=1 且 review_status='published'
- papers: exam_paper.paper_type='PUBLISHED'
"""

from __future__ import annotations

import time
from datetime import datetime
from threading import Lock
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ....core.database import get_db
from ....models.models import ExamPaper, KnowledgePoint, NewsArticle, QuestionBank

router = APIRouter(prefix="/api/site", tags=["站点公开信息"])

# 单机单进程足够：5 分钟窗口内复用同一份计数，避免每次打开关于页都打 4 条 COUNT。
_CACHE_TTL_SECONDS = 300
_cache_lock = Lock()
_cache_payload: dict[str, Any] | None = None
_cache_at: float = 0.0


def reset_site_stats_cache() -> None:
    """测试与手工刷新用：清空进程内缓存。"""
    global _cache_payload, _cache_at
    with _cache_lock:
        _cache_payload = None
        _cache_at = 0.0


def _count(db: Session, model, *filters) -> int:
    query = db.query(func.count()).select_from(model)
    if filters:
        query = query.filter(*filters)
    return int(query.scalar() or 0)


def _build_payload(db: Session) -> dict[str, Any]:
    counts = {
        "questions": _count(
            db,
            QuestionBank,
            QuestionBank.status == 1,
            QuestionBank.audit_status == 1,
        ),
        "knowledge_points": _count(
            db,
            KnowledgePoint,
            or_(KnowledgePoint.status.is_(None), KnowledgePoint.status == 1),
        ),
        "news": _count(
            db,
            NewsArticle,
            NewsArticle.status == 1,
            NewsArticle.review_status == "published",
        ),
        "papers": _count(
            db,
            ExamPaper,
            ExamPaper.paper_type == "PUBLISHED",
        ),
    }
    return {
        "as_of": datetime.now().astimezone().replace(microsecond=0).isoformat(),
        "counts": counts,
    }


@router.get("/stats", summary="站点公开内容统计")
def get_site_stats(db: Session = Depends(get_db)) -> dict[str, Any]:
    """返回关于页使用的真实内容计数；失败时由前端显示 --，不返回假数据。"""
    global _cache_payload, _cache_at

    now = time.monotonic()
    with _cache_lock:
        if _cache_payload is not None and now - _cache_at < _CACHE_TTL_SECONDS:
            payload = _cache_payload
            return {"as_of": payload["as_of"], "counts": dict(payload["counts"])}

    payload = _build_payload(db)

    with _cache_lock:
        _cache_payload = payload
        _cache_at = now

    return {"as_of": payload["as_of"], "counts": dict(payload["counts"])}
