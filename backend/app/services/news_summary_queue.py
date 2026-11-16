"""数据库驱动的新闻摘要队列。

抓取只把新闻写成 summary_status=processing；
本模块由独立 worker 或调度器调用，逐条生成摘要。
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Callable

from sqlalchemy.orm import Session

from ..models.models import NewsArticle
from .news_ai_service import process_one_news

logger = logging.getLogger(__name__)


def pending_summary_query(db: Session, limit: int = 5):
    """返回可由 worker 处理的新闻；不含已发布/已删除新闻。"""
    size = max(1, min(limit, 50))
    return (
        db.query(NewsArticle)
        .filter(
            NewsArticle.summary_status.in_(("pending", "processing")),
            NewsArticle.review_status.in_(("pending", "high_risk", "needs_changes")),
            NewsArticle.status == 0,
            NewsArticle.deleted_at.is_(None),
        )
        .order_by(NewsArticle.news_id)
        .limit(size)
    )


def run_summary_queue(
    db: Session,
    *,
    limit: int = 5,
    dry_run: bool = True,
    client: Callable[[str], str] | None = None,
) -> dict[str, Any]:
    """处理一小批摘要。dry_run 只返回队列，不调用大模型。"""
    rows = pending_summary_query(db, limit=limit).all()
    report: dict[str, Any] = {
        "dry_run": dry_run,
        "total": len(rows),
        "processed": 0,
        "failed": 0,
        "items": [
            {
                "news_id": row.news_id,
                "title": row.title[:80],
                "summary_status": row.summary_status,
            }
            for row in rows
        ],
        "errors": [],
    }
    if dry_run:
        return report

    for row in rows:
        news_id = row.news_id
        # 先标记 processing 并提交，worker 崩溃后下一轮仍可重试。
        row.summary_status = "processing"
        row.summary_updated_at = datetime.now()
        db.commit()

        try:
            result = process_one_news(db, row, client=client)
            report["processed"] += 1
            report["items"].append(result)
        except Exception as exc:  # noqa: BLE001 - 单条失败不能中断整批
            db.rollback()
            failed = db.query(NewsArticle).filter(NewsArticle.news_id == news_id).first()
            if failed is not None:
                failed.summary_status = "failed"
                failed.summary_error = str(exc)[:500]
                failed.summary_updated_at = datetime.now()
                db.commit()
            report["failed"] += 1
            report["errors"].append(f"news {news_id}: {exc}")
            logger.warning("news summary failed news_id=%s: %s", news_id, exc)

    return report
