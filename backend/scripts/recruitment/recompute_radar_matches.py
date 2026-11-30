#!/usr/bin/env python3
"""重新跑一遍雷达匹配，并导出得分/诊断快照（不写业务表）。

用法（在 backend 目录）：
    .venv/Scripts/python.exe -m scripts.recruitment.recompute_radar_matches
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

from sqlalchemy import or_

from app.api.v1.content.recruitment_radar import (
    RADAR_CATEGORIES,
    RADAR_EXCLUDED_SOURCES,
    _classify_rows,
)
from app.core.database import SessionLocal
from app.models.models import PolicePost, RecruitmentInfo, UserProfile
from app.services.recruitment_match_service import (
    MATCH_VERSION,
    is_open_for_registration,
    match_job,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output",
        default="data/radar_match_snapshot.json",
        help="快照输出路径（相对 backend/）",
    )
    parser.add_argument("--limit", type=int, default=5, help="每个用户保留的样例数")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        candidates = (
            db.query(PolicePost)
            .filter(
                PolicePost.status == 1,
                PolicePost.parse_status == "parsed",
                PolicePost.category.in_(RADAR_CATEGORIES),
                or_(
                    PolicePost.source.is_(None),
                    ~PolicePost.source.in_(RADAR_EXCLUDED_SOURCES),
                ),
            )
            .all()
        )
        rec_ids = {post.recruitment_id for post in candidates if post.recruitment_id}
        rec_map = {
            rec.recruitment_id: rec
            for rec in db.query(RecruitmentInfo)
            .filter(RecruitmentInfo.recruitment_id.in_(rec_ids))
            .all()
        } if rec_ids else {}
        posts, pending, deadlines, expired = _classify_rows(candidates, rec_map)
        profiles = db.query(UserProfile).all()
        report: dict[str, object] = {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "match_version": MATCH_VERSION,
            "open_posts": len(posts),
            "pending_posts": len(pending),
            "expired_posts": expired,
            "profiles": len(profiles),
            "levels": Counter(),
            "scores": Counter(),
            "samples": [],
        }
        for profile in profiles:
            for post in posts:
                result = match_job(profile, post)
                report["levels"][result["level"]] += 1
                report["scores"][result["score"]] += 1
                if len(report["samples"]) < args.limit:
                    report["samples"].append(
                        {
                            "user_id": profile.user_id,
                            "post_id": post.post_id,
                            "job_name": post.job_name,
                            "score": result["score"],
                            "level": result["level"],
                            "reasons": result["reasons"],
                        }
                    )
    finally:
        db.close()

    report["levels"] = dict(report["levels"])
    report["scores"] = dict(sorted(report["scores"].items()))
    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "samples"}, ensure_ascii=False, indent=2))
    print(f"snapshot: {target.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
