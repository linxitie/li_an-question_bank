#!/usr/bin/env python3
"""招考官方来源采集（默认 dry-run）。"""
from __future__ import annotations

import argparse
import json

from app.core.database import SessionLocal
from app.services.recruitment_source_collector import (
    collect_all_recruitment_sources,
    collect_attachments_for_existing,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="每来源公告上限；0=读 RECRUITMENT_COLLECT_LIMIT 配置（默认 20）",
    )
    parser.add_argument("--apply", action="store_true")
    parser.add_argument(
        "--existing",
        action="store_true",
        help="对已入库公告补抓岗位表附件，而不是重新抓取公告列表",
    )
    parser.add_argument(
        "--source",
        default="",
        help="仅采集/补抓指定来源代码，可逗号分隔（如 bj,tj）；临时指定时不受 enabled 开关限制",
    )
    args = parser.parse_args()
    db = SessionLocal()
    try:
        if args.existing:
            result = collect_attachments_for_existing(
                db,
                source_code=args.source,
                limit=(args.limit or 20),
                dry_run=not args.apply,
            )
            payload = {"mode": "existing", "apply": args.apply, "report": result}
        else:
            source_codes = [item.strip() for item in args.source.split(",") if item.strip()]
            reports = collect_all_recruitment_sources(
                db,
                limit=(args.limit or None),
                dry_run=not args.apply,
                source_codes=source_codes or None,
            )
            payload = {"mode": "sources", "apply": args.apply, "reports": reports}
    finally:
        db.close()
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
