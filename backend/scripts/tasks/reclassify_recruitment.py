#!/usr/bin/env python3
"""按首页八类重新分类招考信息；非招考内容隐藏但不删除。"""

from __future__ import annotations

import argparse
from collections import Counter

from app.core.database import SessionLocal
from app.models.models import RecruitmentInfo
from app.services.recruitment_classifier import CATEGORIES, classify_recruitment


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    db = SessionLocal()
    changed = 0
    hidden = 0
    errors = 0
    before = Counter()
    after = Counter()
    samples: list[str] = []
    try:
        rows = db.query(RecruitmentInfo).order_by(RecruitmentInfo.recruitment_id).all()
        for rec in rows:
            before[rec.category or "未分类"] += 1
            category = classify_recruitment(rec.title or "", rec.content or "")
            if category is None:
                hidden += 1
                if len(samples) < 20:
                    samples.append(f"{rec.recruitment_id}\t{rec.title[:100]}")
                if args.apply:
                    changed += int(rec.status != 0) + int(rec.parse_status != "rejected")
                    rec.status = 0
                    rec.parse_status = "rejected"
                continue
            after[category] += 1
            if rec.category != category:
                if args.apply:
                    rec.category = category
                changed += 1
        if args.apply:
            db.commit()
    except Exception:
        db.rollback()
        errors += 1
        raise
    finally:
        db.close()

    print({"apply": args.apply, "changed": changed, "hidden": hidden, "errors": errors})
    print("before", dict(before))
    print("after", dict(after))
    print("hidden_samples:")
    for line in samples:
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
