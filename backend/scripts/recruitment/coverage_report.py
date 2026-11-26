#!/usr/bin/env python3
"""31 省招考来源覆盖看板（只读）。

基于 recruitment_source_status + police_post 输出每省 L1/L2/L3 状态：
- L1 配置跑通：来源有状态记录且非 blocked
- L2 采集跑通：fetched > 0（曾抓到公告链接）
- L3 数据跑通：该省有有效岗位（province=省份名）

用法：python -m scripts.recruitment.coverage_report
"""
from __future__ import annotations

import argparse
import json

from app.core.database import SessionLocal
from app.models.models import PolicePost, RecruitmentSourceStatus
from app.services.recruitment_sources import SOURCES, _batch_enabled_codes

# 来源 code → 省份名（用于 L3 岗位匹配）
CODE_TO_PROVINCE = {
    "gd": "广东", "js": "江苏", "sd": "山东", "hn": "河南", "sc": "四川",
    "bj": "北京", "tj": "天津", "heb": "河北", "sx": "山西", "nmg": "内蒙古",
    "ln": "辽宁", "jl": "吉林", "hlj": "黑龙江", "sh": "上海", "zj": "浙江",
    "ah": "安徽", "fj": "福建", "jx": "江西", "hubei": "湖北", "hunan": "湖南",
    "gx": "广西", "hainan": "海南", "cq": "重庆", "gz": "贵州", "yn": "云南",
    "xz": "西藏", "shaanxi": "陕西", "gs": "甘肃", "qh": "青海", "nx": "宁夏",
    "xj": "新疆", "bt": "新疆生产建设兵团",
}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true", help="输出 JSON 而非表格")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        status_rows = {
            row.source_key: row for row in db.query(RecruitmentSourceStatus).all()
        }
        # 每省有效岗位数（按 province 聚合）
        post_counts: dict[str, int] = {}
        for row in db.query(PolicePost.province).filter(PolicePost.status == 1).all():
            p = row[0] or ""
            post_counts[p] = post_counts.get(p, 0) + 1

        batch = _batch_enabled_codes()
        rows = []
        for source in SOURCES:
            if source.code not in CODE_TO_PROVINCE:
                continue  # 公安专项不计入 31 省口径
            status = status_rows.get(source.code)
            province = CODE_TO_PROVINCE[source.code]
            posts = post_counts.get(province, 0)
            l1 = bool(status and status.status != "blocked")
            l2 = bool(status and (status.fetched or 0) > 0)
            l3 = posts > 0
            level = "L3" if l3 else ("L2" if l2 else ("L1" if l1 else "—"))
            rows.append({
                "code": source.code,
                "province": province,
                "level": level,
                "enabled": source.enabled,
                "in_batch": source.code in batch,
                "fetched": status.fetched if status else 0,
                "inserted": status.inserted if status else 0,
                "posts": posts,
                "last_error": (status.last_error or "")[:60] if status else "",
            })

        if args.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        else:
            print(f"{'code':<10}{'省份':<10}{'级别':<6}{'批次内':<8}{'抓取':<7}{'入库':<7}{'岗位':<7}备注")
            print("-" * 80)
            for r in rows:
                flag = "✓" if r["in_batch"] else "-"
                note = r["last_error"][:20] if r["last_error"] else ""
                print(
                    f"{r['code']:<10}{r['province']:<10}{r['level']:<6}{flag:<8}"
                    f"{r['fetched']:<7}{r['inserted']:<7}{r['posts']:<7}{note}"
                )
            l3_count = len([r for r in rows if r["level"] == "L3"])
            l2_count = len([r for r in rows if r["level"] == "L2"])
            print("-" * 80)
            print(f"L3 跑通: {l3_count}/32  L2: {l2_count}/32  批次内来源: {len(batch)}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
