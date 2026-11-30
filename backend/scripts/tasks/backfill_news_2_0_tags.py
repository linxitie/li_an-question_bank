#!/usr/bin/env python3
"""每日新闻2.0 Step2：历史新闻业务分类/地域回填。

默认 dry-run；--apply 只更新三个标签字段，不改正文和审核状态。
优先使用规则和已有 AI 实体；无法判断时保留空值，不伪造标签。
"""

from __future__ import annotations

import argparse
import json
from collections import Counter

from app.core.database import SessionLocal
from app.models.models import NewsArticle
from app.services.news_taxonomy import (
    BUSINESS_CATEGORIES,
    clean_region,
    fallback_business,
    infer_region,
    normalize_region_level,
)

OLD_CATEGORY_MAP = {
    "政策": "政策文件",
    "理论": "政策文件",
    "时政": "重大会议",
    "党史": "重大会议",
    "公安要闻": "公安要闻",
    "英模事迹": "英模事迹",
}


def _entities(news: NewsArticle) -> list[dict]:
    try:
        value = json.loads(news.ai_entities or "[]")
        return value if isinstance(value, list) else []
    except (TypeError, ValueError):
        return []


def resolve(news: NewsArticle) -> tuple[str | None, str | None, str | None]:
    business = news.business_category if news.business_category in BUSINESS_CATEGORIES else None
    business = business or fallback_business(news) or OLD_CATEGORY_MAP.get(news.category or "")
    region, level = infer_region(news, _entities(news))
    region = clean_region(news.region or region)
    level = normalize_region_level(news.region_level) or level
    return business, region or None, level or None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()
    db = SessionLocal()
    changed = 0
    unresolved = 0
    businesses: Counter[str] = Counter()
    regions: Counter[str] = Counter()
    samples: list[str] = []
    try:
        query = db.query(NewsArticle).order_by(NewsArticle.news_id)
        if args.limit > 0:
            query = query.limit(args.limit)
        for news in query.all():
            business, region, level = resolve(news)
            if business:
                businesses[business] += 1
            if region:
                regions[f"{region}/{level or ''}"] += 1
            if not business and not region:
                unresolved += 1
                if len(samples) < 20:
                    samples.append(f"{news.news_id}\t{news.title[:100]}")
            updates = {}
            if business and news.business_category != business:
                updates["business_category"] = business
            if region and news.region != region:
                updates["region"] = region
            if level and news.region_level != level:
                updates["region_level"] = level
            if not updates:
                continue
            changed += 1
            if args.apply:
                for key, value in updates.items():
                    setattr(news, key, value)
        if args.apply:
            db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
    print(
        {
            "apply": args.apply,
            "changed": changed,
            "unresolved": unresolved,
            "business": dict(businesses),
            "regions": dict(regions),
        }
    )
    print("unresolved_samples:")
    for line in samples:
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
