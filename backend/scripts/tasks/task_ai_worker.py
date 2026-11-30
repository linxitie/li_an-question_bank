"""任务脚本：独立处理新闻摘要队列。

默认 dry-run，只列出待处理队列；加 --apply 才调用大模型。
本脚本不抓取新闻，不依赖 APScheduler。
"""

from __future__ import annotations

import argparse
import json

from app.core.database import SessionLocal
from app.services.news_summary_queue import run_summary_queue


def main() -> int:
    parser = argparse.ArgumentParser(description="独立处理新闻 AI 摘要队列")
    parser.add_argument("--limit", type=int, default=5, help="本轮最多处理条数")
    parser.add_argument("--apply", action="store_true", help="调用大模型并写入摘要")
    parser.add_argument("--dry-run", action="store_true", help="只列出队列（默认）")
    args = parser.parse_args()
    if args.apply and args.dry_run:
        parser.error("--apply 与 --dry-run 不能同时使用")

    db = SessionLocal()
    try:
        report = run_summary_queue(
            db,
            limit=max(1, args.limit),
            dry_run=not args.apply,
        )
    finally:
        db.close()

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
