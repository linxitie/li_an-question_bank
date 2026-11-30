#!/usr/bin/env python3
"""为招考核心表加唯一约束（幂等、默认 dry-run）。

- recruitment_info：对 status=1 的有效公告，url 唯一（部分唯一索引）
- police_post：对 status=1 的有效岗位，(source,employer,job_name,job_code) 唯一

重复组保留 max(id)，其余 status=0 下线（不物理删除，保留追溯）。
前置：必须用 sqlite3.backup() API 备份（R10）。
"""
from __future__ import annotations

import argparse
import json

from app.core.database import SessionLocal
from sqlalchemy import text

SQLITE_GET_DUP = """
SELECT url, COUNT(*) c, MAX(recruitment_id) keep_id
FROM recruitment_info
WHERE status=1 AND url IS NOT NULL
GROUP BY url HAVING c > 1
"""
SQLITE_GET_DUP_POSTS = """
SELECT source, employer, job_name, job_code, COUNT(*) c, MAX(post_id) keep_id
FROM police_post
WHERE status=1
GROUP BY source, employer, job_name, job_code HAVING c > 1
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="实际执行（默认 dry-run）")
    args = parser.parse_args()

    db = SessionLocal()
    report: dict = {"apply": args.apply, "announcement_dups": 0, "post_dups": 0, "indexes": []}
    try:
        dup_recs = db.execute(text(SQLITE_GET_DUP)).fetchall()
        dup_posts = db.execute(text(SQLITE_GET_DUP_POSTS)).fetchall()
        report["announcement_dups"] = len(dup_recs)
        report["post_dups"] = len(dup_posts)
        if args.apply:
            for row in dup_recs:
                db.execute(
                    text("UPDATE recruitment_info SET status=0 WHERE url=:url AND recruitment_id != :keep AND status=1"),
                    {"url": row[0], "keep": row[2]},
                )
            for row in dup_posts:
                db.execute(
                    text("""UPDATE police_post SET status=0
                            WHERE source IS :src AND employer IS :emp AND job_name IS :job
                              AND job_code IS :code AND post_id != :keep AND status=1"""),
                    {"src": row[0], "emp": row[1], "job": row[2], "code": row[3], "keep": row[5]},
                )
            db.commit()
            # 部分唯一索引：只对有效行（status=1）生效
            for ddl in (
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_recruitment_url_active "
                "ON recruitment_info(url) WHERE status=1 AND url IS NOT NULL",
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_police_post_active "
                "ON police_post(source, employer, job_name, job_code) WHERE status=1",
            ):
                db.execute(text(ddl))
                report["indexes"].append(ddl.split(" ")[5])
            db.commit()
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
