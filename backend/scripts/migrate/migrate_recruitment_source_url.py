#!/usr/bin/env python3
"""为 recruitment_info 增加规范化官网链接字段（幂等，默认 dry-run）。"""

from __future__ import annotations

import argparse

from sqlalchemy import inspect, text

from app.core.database import engine


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    columns = {col["name"] for col in inspect(engine).get_columns("recruitment_info")}
    missing = "source_url" not in columns
    print({"apply": args.apply, "missing": ["source_url"] if missing else []})
    if args.apply:
        with engine.begin() as conn:
            if missing:
                conn.execute(text("ALTER TABLE recruitment_info ADD COLUMN source_url VARCHAR(500)"))
            result = conn.execute(
                text(
                    "UPDATE recruitment_info SET source_url = url "
                    "WHERE (source_url IS NULL OR source_url = '') AND url IS NOT NULL"
                )
            )
            print({"updated": result.rowcount, "added": missing})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
