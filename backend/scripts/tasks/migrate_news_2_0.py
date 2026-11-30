#!/usr/bin/env python3
"""每日新闻 2.0 Step1 数据库字段迁移。

默认 dry-run；--apply 才执行幂等 ALTER。不会 DROP 表或清空数据。
"""

from __future__ import annotations

import argparse

from sqlalchemy import inspect

from app.core.database import engine
from app.core.news_schema import NEWS_COLUMNS, ensure_news_schema

ROLLBACK_SQL = """-- 每日新闻2.0 Step1 回滚（只删除新增字段；不恢复任何正文/审核数据）
DROP INDEX IF EXISTS idx_news_region;
DROP INDEX IF EXISTS idx_news_business_category;
ALTER TABLE news_article DROP COLUMN read_count;
ALTER TABLE news_article DROP COLUMN region_level;
ALTER TABLE news_article DROP COLUMN region;
ALTER TABLE news_article DROP COLUMN business_category;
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
    existing = {col["name"] for col in inspector.get_columns("news_article")}
    missing = [(name, ddl) for name, ddl in NEWS_COLUMNS if name not in existing]
    print({"apply": args.apply, "existing": sorted(existing), "missing": [name for name, _ in missing]})
    for name, ddl in missing:
        print(f'ALTER TABLE news_article ADD COLUMN "{name}" {ddl};')

    if args.apply:
        ensure_news_schema(engine)
        after = {col["name"] for col in inspect(engine).get_columns("news_article")}
        print({"added": sorted(after - existing), "total_columns": len(after)})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
