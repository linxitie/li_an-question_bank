"""任务脚本：独立抓取金句候选。

默认 dry-run；确认后加 --apply。
本脚本只抓取入库，不调用 AI，不依赖 APScheduler。
"""

from __future__ import annotations

import argparse
import json

from app.core.database import SessionLocal
from app.services.quote_external_collector import collect_external_quotes


def main() -> int:
    parser = argparse.ArgumentParser(description="独立抓取每日金句")
    parser.add_argument(
        "--limit",
        type=int,
        default=3,
        help="每个外部来源最多文章数（不是全局总数）",
    )
    parser.add_argument("--apply", action="store_true", help="真实写入数据库")
    parser.add_argument("--dry-run", action="store_true", help="只扫描不写入（默认）")
    args = parser.parse_args()
    if args.apply and args.dry_run:
        parser.error("--apply 与 --dry-run 不能同时使用")

    db = SessionLocal()
    try:
        reports = collect_external_quotes(
            db,
            dry_run=not args.apply,
            max_articles=max(1, args.limit),
        )
    finally:
        db.close()

    print(
        json.dumps(
            {
                "apply": args.apply,
                "sources": [
                    {
                        "source": report.get("source"),
                        "links": report.get("links"),
                        "inserted": report.get("inserted"),
                        "duplicates": report.get("duplicates"),
                        "errors": len(report.get("errors") or []),
                    }
                    for report in reports
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
