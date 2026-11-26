#!/usr/bin/env python3
"""招考数据治理（幂等、默认 dry-run）。

1) 将 source_key='rszk' 的死链公告下线（status=0），而不是物理删除——保留追溯凭证（R9 精神）。
2) 将 province 为广东地市名的岗位回填 province='广东'，原地市移入 city。

用法：
    python -m scripts.recruitment.normalize_data            # dry-run 预览
    python -m scripts.recruitment.normalize_data --apply    # 实际执行
    python -m scripts.recruitment.normalize_data --rollback # 回滚（需 --apply 确认）
前置：执行前必须用 sqlite3.backup() API 备份（R10）。
"""
from __future__ import annotations

import argparse
from datetime import datetime

from app.core.database import SessionLocal
from app.models.models import PolicePost, RecruitmentInfo

# 广东省 21 地市（province 字段被误填为地市名的值）
GUANGDONG_CITIES = {
    "广州", "深圳", "珠海", "汕头", "佛山", "韶关", "河源", "梅州", "惠州",
    "汕尾", "东莞", "中山", "江门", "阳江", "湛江", "茂名", "肇庆", "清远",
    "潮州", "揭阳", "云浮",
}
DEAD_SOURCE_KEY = "rszk"


def normalize(db, *, apply: bool) -> dict:
    report: dict = {
        "apply": apply,
        "dead_announcements": 0,
        "posts_normalized": 0,
        "samples": [],
    }

    # 1) 死链公告下线（status=0，保留行与 url 供追溯）
    dead = db.query(RecruitmentInfo).filter(
        RecruitmentInfo.source_key == DEAD_SOURCE_KEY,
        RecruitmentInfo.status == 1,
    ).count()
    report["dead_announcements"] = dead
    if apply and dead:
        db.query(RecruitmentInfo).filter(
            RecruitmentInfo.source_key == DEAD_SOURCE_KEY,
            RecruitmentInfo.status == 1,
        ).update({RecruitmentInfo.status: 0}, synchronize_session=False)

    # 2) 广东地市 → province=广东、city=原地市
    posts = db.query(PolicePost).filter(
        PolicePost.province.in_(GUANGDONG_CITIES)
    ).all()
    report["posts_normalized"] = len(posts)
    for p in posts[:5]:
        report["samples"].append(
            {"post_id": p.post_id, "province": p.province, "city": p.city}
        )
    if apply:
        for p in posts:
            old_city = p.city or ""
            # 原地市存入 city（若 city 已有更具体值则保留，避免覆盖区县信息）
            if not old_city or old_city == p.province:
                p.city = p.province
            p.province = "广东"
        # 回填 affected_at 类字段若存在则更新
        db.commit()

    if not apply:
        db.rollback()
    return report


def rollback(db) -> dict:
    """回滚：把 province=广东 且 city∈广东地市的岗位还原为省=地市、city 置空。"""
    restored = 0
    posts = db.query(PolicePost).filter(
        PolicePost.province == "广东",
        PolicePost.city.in_(GUANGDONG_CITIES),
    ).all()
    for p in posts:
        p.province = p.city
        p.city = ""
        restored += 1
    # 死链公告恢复上线
    dead = db.query(RecruitmentInfo).filter(
        RecruitmentInfo.source_key == DEAD_SOURCE_KEY,
        RecruitmentInfo.status == 0,
    ).count()
    db.query(RecruitmentInfo).filter(
        RecruitmentInfo.source_key == DEAD_SOURCE_KEY,
        RecruitmentInfo.status == 0,
    ).update({RecruitmentInfo.status: 1}, synchronize_session=False)
    db.commit()
    return {"posts_restored": restored, "dead_restored": dead}


def main() -> int:
    import json

    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="实际执行（默认 dry-run）")
    parser.add_argument("--rollback", action="store_true", help="回滚到治理前状态")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        if args.rollback:
            if not args.apply:
                print(json.dumps({"error": "rollback 需同时传 --apply 确认"}, ensure_ascii=False))
                return 1
            result = rollback(db)
        else:
            result = normalize(db, apply=args.apply)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
