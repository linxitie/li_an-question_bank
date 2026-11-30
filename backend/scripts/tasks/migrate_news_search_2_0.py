#!/usr/bin/env python3
"""每日新闻2.0 Step3：新闻组合搜索 FTS5 索引迁移。

默认 dry-run；--apply 才创建/回填 news_fts_2_0。
不修改 news_article 正文，不删除旧 news_fts。
"""

from __future__ import annotations

import argparse

from sqlalchemy import inspect, text

from app.core.database import engine
from app.core.news_schema import ensure_news_schema

ROLLBACK_SQL = """-- 每日新闻2.0 Step3 回滚：只删除新搜索索引，不影响新闻数据
DROP TRIGGER IF EXISTS news_fts_2_0_au;
DROP TRIGGER IF EXISTS news_fts_2_0_ad;
DROP TRIGGER IF EXISTS news_fts_2_0_ai;
DROP TABLE IF EXISTS news_fts_2_0;
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--rollback-sql", action="store_true")
    args = parser.parse_args()
    if args.rollback_sql:
        print(ROLLBACK_SQL)
        return 0

    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    exists = "news_fts_2_0" in tables
    count = 0
    if exists:
        with engine.connect() as conn:
            count = conn.execute(text("SELECT COUNT(*) FROM news_fts_2_0")).scalar() or 0
    print({"apply": args.apply, "fts_2_0_exists": exists, "indexed_rows": count})
    if args.apply:
        ensure_news_schema(engine)
        with engine.connect() as conn:
            count = conn.execute(text("SELECT COUNT(*) FROM news_fts_2_0")).scalar() or 0
        print({"fts_2_0_exists": True, "indexed_rows": count})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
