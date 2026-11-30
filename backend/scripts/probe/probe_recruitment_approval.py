#!/usr/bin/env python3
"""临时核验招考审核结果与链接质量。"""

from __future__ import annotations

import json
from urllib.parse import urlparse

from app.core.database import SessionLocal
from app.models.models import RecruitmentInfo

DEAD_HOSTS = {"www.rszk.net", "rszk.net"}


def main() -> int:
    db = SessionLocal()
    try:
        rows = db.query(RecruitmentInfo).all()
        published = [r for r in rows if r.parse_status == "published" and r.status == 1]
        dead = [r for r in published if urlparse(r.url or "").netloc.lower() in DEAD_HOSTS]
        missing = [r for r in published if not (r.url or "").startswith(("http://", "https://"))]
        print(
            json.dumps(
                {
                    "total": len(rows),
                    "published": len(published),
                    "by_parse_status": {
                        status: sum(1 for r in rows if r.parse_status == status)
                        for status in ("pending", "parsed", "published", "rejected")
                    },
                    "by_status": {
                        str(status): sum(1 for r in rows if r.status == status)
                        for status in (0, 1)
                    },
                    "dead_source_urls": len(dead),
                    "missing_or_relative_urls": len(missing),
                    "latest_published": [
                        {
                            "id": r.recruitment_id,
                            "title": r.title,
                            "url": r.url,
                            "publish_date": r.publish_date,
                        }
                        for r in sorted(
                            published,
                            key=lambda x: x.publish_date or "",
                            reverse=True,
                        )[:5]
                    ],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
