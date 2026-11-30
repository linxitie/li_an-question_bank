#!/usr/bin/env python3
"""把已审核的招考公告物化为雷达岗位（真实数据库数据，默认 dry-run）。

只同步公安、政法、公务员、事业单位相关分类；不读取 Mock 或本地 JSON。
"""

from __future__ import annotations

import argparse
import json

from app.core.database import SessionLocal
from app.models.models import PolicePost, RecruitmentInfo

RADAR_CATEGORIES = (
    "公安招警",
    "公安联考",
    "国考省考",
    "省考",
    "国考",
    "事业单位",
    "政法",
    "公务员",
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    db = SessionLocal()
    inserted = 0
    try:
        rows = (
            db.query(RecruitmentInfo)
            .filter(
                RecruitmentInfo.parse_status == "published",
                RecruitmentInfo.status == 1,
                RecruitmentInfo.category.in_(RADAR_CATEGORIES),
            )
            .order_by(RecruitmentInfo.publish_date.desc(), RecruitmentInfo.recruitment_id.desc())
            .all()
        )
        for rec in rows:
            exists = (
                db.query(PolicePost)
                .filter(PolicePost.recruitment_id == rec.recruitment_id)
                .first()
            )
            if exists:
                continue
            inserted += 1
            if args.apply:
                db.add(
                    PolicePost(
                        recruitment_id=rec.recruitment_id,
                        job_name=(rec.title or "")[:200],
                        employer=(rec.organization or "")[:200],
                        province=(rec.region or "")[:50],
                        city=(rec.region or "")[:50],
                        category=(rec.category or "")[:50],
                        official_url=rec.source_url or rec.url or None,
                        source="recruitment_info",
                        # 公告标题不是岗位名称，不能作为可匹配岗位进入雷达。
                        parse_status="announcement_only",
                        parse_confidence=0.5,
                        status=1,
                        registration_start=rec.registration_start or None,
                        registration_end=rec.registration_end or rec.deadline or None,
                        evidence_json=json.dumps(
                            {"recruitment_id": rec.recruitment_id, "title": rec.title},
                            ensure_ascii=False,
                        ),
                    )
                )
        if args.apply:
            db.commit()
        print({"apply": args.apply, "candidates": len(rows), "would_insert": inserted})
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
