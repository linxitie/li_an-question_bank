#!/usr/bin/env python3
"""警考雷达 2.0 Mock 演示数据。

默认 dry-run；--apply 写入 3 条带 mock_radar_2.0 来源的警考岗位。
不新增/修改用户资格卡；匹配结果由当前登录用户的 user_profile 生成。
"""

from __future__ import annotations

import argparse

from app.core.database import SessionLocal
from app.models.models import PolicePost

SOURCE = "mock_radar_2.0"

MOCK_POSTS = (
    {
        "job_name": "派出所数据警务岗位",
        "employer": "广州市公安局某分局",
        "province": "广东省",
        "city": "广州市",
        "category": "公安联考",
        "education_req": "本科及以上",
        "major_req": "数据警务技术",
        "political_req": "不限",
        "fresh_grad_req": "应届毕业生",
        "sex_require": "女",
        "age_req": "30周岁以下",
        "grassroots_years": None,
        "physical_req": "无",
        "plan_count": 2,
    },
    {
        "job_name": "法制支队执法岗位",
        "employer": "深圳市公安局某分局",
        "province": "广东省",
        "city": "深圳市",
        "category": "省考",
        "education_req": "本科及以上",
        "major_req": "法学类",
        "political_req": "不限",
        "fresh_grad_req": "应届毕业生",
        "sex_require": "女",
        "age_req": "30周岁以下",
        "grassroots_years": None,
        "physical_req": "无",
        "plan_count": 1,
    },
    {
        "job_name": "政治部综合岗位",
        "employer": "佛山市公安局某分局",
        "province": "广东省",
        "city": "佛山市",
        "category": "公安联考",
        "education_req": "本科及以上",
        "major_req": "数据警务技术",
        "political_req": "中共党员",
        "fresh_grad_req": "应届毕业生",
        "sex_require": "女",
        "age_req": "30周岁以下",
        "grassroots_years": None,
        "physical_req": "无",
        "plan_count": 1,
    },
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    db = SessionLocal()
    inserted = 0
    try:
        for values in MOCK_POSTS:
            exists = (
                db.query(PolicePost)
                .filter(
                    PolicePost.source == SOURCE,
                    PolicePost.job_name == values["job_name"],
                )
                .first()
            )
            if exists:
                continue
            inserted += 1
            if args.apply:
                db.add(
                    PolicePost(
                        **values,
                        source=SOURCE,
                        parse_status="parsed",
                        parse_confidence=1.0,
                        status=1,
                    )
                )
        if args.apply:
            db.commit()
        print({"apply": args.apply, "would_insert": inserted, "source": SOURCE})
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
