#!/usr/bin/env python3
"""回填历史公告的报名起止时间，并清理公告标题物化出的伪岗位。

默认 dry-run；加 --apply 才写库。安排在任何一次采集完成后运行即可。
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime

from app.core.database import SessionLocal
from app.services.recruitment_deadline import extract_registration_window, format_datetime
from app.models.models import PolicePost, RecruitmentInfo


def _published(value: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat((value or "").strip()[:10])
    except ValueError:
        return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--limit", type=int, default=0, help="0 表示全部")
    args = parser.parse_args()

    db = SessionLocal()
    filled = 0
    demoted = 0
    post_filled = 0
    examples: list[dict[str, object]] = []
    try:
        query = db.query(RecruitmentInfo).filter(
            RecruitmentInfo.status == 1,
            RecruitmentInfo.registration_end.is_(None),
        )
        if args.limit:
            query = query.limit(args.limit)
        rows = query.all()
        for rec in rows:
            window = extract_registration_window(
                f"{rec.title or ''}\n{rec.content or ''}", published_at=_published(rec.publish_date)
            )
            if window is None or window.end is None:
                continue
            start = format_datetime(window.start)
            end = format_datetime(window.end)
            if args.apply:
                rec.registration_start = start or None
                rec.registration_end = end or None
                for post in (
                    db.query(PolicePost)
                    .filter(
                        PolicePost.recruitment_id == rec.recruitment_id,
                        PolicePost.registration_end.is_(None),
                    )
                    .all()
                ):
                    post.registration_end = end
                    post_filled += 1
            filled += 1
            if len(examples) < 12:
                examples.append(
                    {
                        "recruitment_id": rec.recruitment_id,
                        "title": (rec.title or "")[:48],
                        "start": start,
                        "end": end,
                        "evidence": window.evidence[:120],
                    }
                )
        # 公告标题物化出的伪岗位没有岗位明细，不能当成可匹配岗位。
        candidates = (
            db.query(PolicePost)
            .filter(
                PolicePost.source == "recruitment_info",
                PolicePost.parse_status == "parsed",
            )
            .all()
        )
        for post in candidates:
            rec = db.get(RecruitmentInfo, post.recruitment_id) if post.recruitment_id else None
            has_conditions = any(
                (post.education_req, post.major_req, post.plan_count, post.age_req)
            )
            if rec and not has_conditions and (post.job_name or "") == (rec.title or ""):
                if args.apply:
                    post.parse_status = "announcement_only"
                demoted += 1
        if args.apply:
            db.commit()
    finally:
        db.close()
    print(
        json.dumps(
            {
                "apply": args.apply,
                "announcements_scanned": len(rows),
                "deadlines_filled": filled,
                "posts_deadline_filled": post_filled,
                "pseudo_posts_demoted": demoted,
                "examples": examples,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
