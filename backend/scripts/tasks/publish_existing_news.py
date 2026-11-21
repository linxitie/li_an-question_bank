#!/usr/bin/env python3
"""新闻自动发布迁移：把历史待审新闻转为已发布。

默认 dry-run；--apply 只改 review_status/status，不动正文。
金句、招考不在本脚本范围内。
"""

from __future__ import annotations

import argparse

from app.core.database import SessionLocal
from app.models.models import NewsArticle

PENDING = ("pending", "high_risk", "needs_changes")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    db = SessionLocal()
    try:
        rows = db.query(NewsArticle).filter(NewsArticle.review_status.in_(PENDING)).all()
        print({"apply": args.apply, "pending": len(rows), "ids": [row.news_id for row in rows[:20]]})
        if args.apply:
            for row in rows:
                row.review_status = "published"
                row.status = 1
            db.commit()
            print({"published": len(rows)})
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
