"""R2 新闻检索：FTS5 trigram 优先，LIKE 回退。"""
from __future__ import annotations

from sqlalchemy import func, inspect, or_, text
from sqlalchemy.orm import Query, Session

from ..core.news_schema import CATEGORY_ALIASES
from ..models.models import NewsArticle


def _fts_available(db: Session) -> bool:
    try:
        return "news_fts" in set(inspect(db.get_bind()).get_table_names())
    except Exception:
        return False


def _like_filter(query: Query, keyword: str) -> Query:
    like = f"%{keyword}%"
    return query.filter(
        or_(
            NewsArticle.title.like(like),
            NewsArticle.summary.like(like),
            NewsArticle.content.like(like),
        )
    )


def apply_keyword(query: Query, db: Session, keyword: str | None) -> Query:
    """优先 FTS；短词/特殊语法/无 FTS 时回退 LIKE。"""
    value = (keyword or "").strip()
    if not value:
        return query
    if len(value) < 3 or not _fts_available(db):
        return _like_filter(query, value)
    try:
        ids = [
            row[0]
            for row in db.execute(
                text("SELECT news_id FROM news_fts WHERE news_fts MATCH :q"),
                {"q": value},
            ).all()
        ]
        return query.filter(NewsArticle.news_id.in_(ids))
    except Exception:
        db.rollback()
        return _like_filter(query, value)


def _fts_2_0_available(db: Session) -> bool:
    try:
        return "news_fts_2_0" in set(inspect(db.get_bind()).get_table_names())
    except Exception:
        return False


def _like_filter_2_0(query: Query, keyword: str) -> Query:
    like = f"%{keyword}%"
    return query.filter(
        or_(
            NewsArticle.title.like(like),
            NewsArticle.source.like(like),
            NewsArticle.summary.like(like),
            NewsArticle.ai_summary.like(like),
            NewsArticle.ai_exam_points.like(like),
            NewsArticle.content.like(like),
        )
    )


def apply_keyword_2_0(query: Query, db: Session, keyword: str | None) -> Query:
    """2.0 检索：来源/AI摘要/申论考点也进入 FTS；FTS 不可用时 LIKE 回退。"""
    value = (keyword or "").strip()
    if not value:
        return query
    if len(value) < 3 or not _fts_2_0_available(db):
        return _like_filter_2_0(query, value)
    try:
        ids = [
            row[0]
            for row in db.execute(
                text("SELECT news_id FROM news_fts_2_0 WHERE news_fts_2_0 MATCH :q"),
                {"q": value},
            ).all()
        ]
        return query.filter(NewsArticle.news_id.in_(ids))
    except Exception:
        db.rollback()
        return _like_filter_2_0(query, value)


def matched_fields(news: NewsArticle, keyword: str | None) -> list[str]:
    value = (keyword or "").strip()
    if not value:
        return []
    fields = {
        "title": news.title,
        "source": news.source,
        "summary": news.summary,
        "ai_summary": news.ai_summary,
        "ai_exam_points": news.ai_exam_points,
        "content": news.content,
    }
    return [name for name, text in fields.items() if value in (text or "")]


def category_counts(db: Session) -> dict:
    """新闻 2.0 分类计数：业务 6 类 + 地域。

    items 仍保留 category 字段给旧前端用，但值已切换为 business_category，
    避免“理论/公安要闻”旧类与 6 类混着展示。
    """
    rows = (
        db.query(NewsArticle.business_category, func.count(NewsArticle.news_id))
        .filter(NewsArticle.status == 1)
        .group_by(NewsArticle.business_category)
        .all()
    )
    items = []
    for category, count in rows:
        name = category or "未分类"
        items.append({
            "category": name,
            "business_category": name,
            "category_code": None,
            "count": count,
        })
    items.sort(key=lambda item: (-item["count"], item["category"]))

    region_rows = (
        db.query(NewsArticle.region, NewsArticle.region_level, func.count(NewsArticle.news_id))
        .filter(NewsArticle.status == 1)
        .group_by(NewsArticle.region, NewsArticle.region_level)
        .all()
    )
    regions = [
        {"region": name or "全国", "region_level": level or "national", "count": count}
        for name, level, count in region_rows
    ]
    regions.sort(key=lambda item: (-item["count"], item["region"]))
    return {
        "total": sum(item["count"] for item in items),
        "items": items,
        "business_categories": items,
        "regions": regions,
    }
