#!/usr/bin/env python3
"""Excel 岗位明细导入（先支持 test_jobs.xlsx，默认 dry-run）。

用法（在 backend 目录）：
    python -m scripts.recruitment.import_job_excel --xlsx data/test_jobs.xlsx
    python -m scripts.recruitment.import_job_excel --xlsx data/test_jobs.xlsx --apply

每一行 Excel 生成一条 PolicePost，不使用 LLM。
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import pandas as pd
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models.models import PolicePost

SOURCE_PREFIX = "excel:"
DEFAULT_CATEGORY = "公安招警"
_EXCEL_HREF_RE = re.compile(
    r"""href\s*=\s*["']([^"']+?\.(?:xlsx|xls)(?:\?[^"']*)?)["']""",
    re.IGNORECASE,
)

HEADER_ALIASES = {
    "employer": ("招录单位", "招聘单位", "单位名称", "用人单位", "招录机关"),
    "job_name": ("岗位名称", "职位名称", "岗位", "职位", "招聘岗位"),
    "job_code": ("岗位代码", "职位代码", "岗位编号", "职位编号"),
    "education_req": ("学历要求", "学历", "最低学历"),
    "major_req": ("专业要求", "专业", "专业条件"),
    "political_req": ("政治面貌", "政治条件"),
    "plan_count": ("招录人数", "招聘人数", "人数", "计划人数"),
    "region": ("地区", "工作地点", "招录地区", "地点"),
    "province": ("省份", "省", "省区市"),
    "city": ("城市", "市", "地市"),
    "age_req": ("年龄要求", "年龄"),
    "sex_require": ("性别要求", "性别"),
    "grassroots_years": ("基层工作经历", "基层工作年限", "基层年限"),
    "other_req": ("其他要求", "备注", "其他条件"),
    "category": ("考试类型", "岗位类别", "招考类型", "类别"),
    "official_url": ("来源链接", "公告链接", "原文链接", "网址", "URL"),
    "registration_start": ("报名开始", "报名开始时间", "报名起始"),
    "registration_end": ("报名截止", "报名截止时间", "截止日期"),
    "fresh_grad_req": ("应届要求", "应届生要求"),
    "physical_req": ("体能要求", "体检要求", "体能/体检"),
}


def extract_excel_links(html: str, base_url: str) -> list[str]:
    """从公告 HTML 提取 Excel 附件绝对链接，供后续爬虫接入。"""
    links = []
    for match in _EXCEL_HREF_RE.finditer(html or ""):
        url = urljoin(base_url, match.group(1).strip())
        if url not in links:
            links.append(url)
    return links


def _normal_header(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "")).replace("\n", "")


def _header_map(columns: list[Any]) -> dict[str, str]:
    normalized = {_normal_header(column): str(column) for column in columns}
    result: dict[str, str] = {}
    for field, aliases in HEADER_ALIASES.items():
        for alias in aliases:
            key = _normal_header(alias)
            if key in normalized:
                result[field] = normalized[key]
                break
    return result


def _text(value: Any) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    return str(value).strip()


def _int(value: Any) -> int | None:
    text = _text(value)
    if not text or text in {"无", "不限", "不要求"}:
        return 0 if text == "无" else None
    match = re.search(r"\d+", text)
    return int(match.group()) if match else None


def _row_value(row: pd.Series, mapping: dict[str, str], field: str) -> str:
    column = mapping.get(field)
    return _text(row[column]) if column else ""


def import_workbook(
    db: Session,
    xlsx: Path,
    *,
    apply: bool = False,
) -> dict[str, Any]:
    source = f"{SOURCE_PREFIX}{xlsx.name}"
    report: dict[str, Any] = {
        "file": str(xlsx),
        "apply": apply,
        "rows": 0,
        "inserted": 0,
        "duplicates": 0,
        "skipped": 0,
        "errors": [],
        "samples": [],
    }
    frame = pd.read_excel(xlsx, dtype=str).fillna("")
    mapping = _header_map(list(frame.columns))
    required = {"employer", "job_name"}
    if not required.issubset(mapping):
        report["errors"].append(
            f"缺少必要表头: {sorted(required - set(mapping))}; 当前表头={list(frame.columns)}"
        )
        return report

    for index, row in frame.iterrows():
        report["rows"] += 1
        employer = _row_value(row, mapping, "employer")
        job_name = _row_value(row, mapping, "job_name")
        if not employer or not job_name:
            report["skipped"] += 1
            continue
        job_code = _row_value(row, mapping, "job_code") or None
        exists = (
            db.query(PolicePost)
            .filter(
                PolicePost.source == source,
                PolicePost.employer == employer,
                PolicePost.job_name == job_name,
                PolicePost.job_code == job_code,
            )
            .first()
        )
        if exists:
            report["duplicates"] += 1
            continue
        region = _row_value(row, mapping, "region")
        province = _row_value(row, mapping, "province") or region
        city = _row_value(row, mapping, "city")
        values = {
            "job_name": job_name[:200],
            "employer": employer[:200],
            "job_code": job_code[:100] if job_code else None,
            "province": province[:50] or None,
            "city": city[:50] or None,
            "category": (_row_value(row, mapping, "category") or DEFAULT_CATEGORY)[:50],
            "plan_count": _int(_row_value(row, mapping, "plan_count")),
            "education_req": _row_value(row, mapping, "education_req")[:200] or None,
            "major_req": _row_value(row, mapping, "major_req") or None,
            "political_req": _row_value(row, mapping, "political_req")[:50] or None,
            "fresh_grad_req": _row_value(row, mapping, "fresh_grad_req")[:50] or None,
            "grassroots_years": _int(_row_value(row, mapping, "grassroots_years")),
            "age_req": _row_value(row, mapping, "age_req")[:100] or None,
            "sex_require": _row_value(row, mapping, "sex_require")[:20] or None,
            "physical_req": _row_value(row, mapping, "physical_req") or None,
            "other_req": _row_value(row, mapping, "other_req") or None,
            "registration_start": _row_value(row, mapping, "registration_start")[:20] or None,
            "registration_end": _row_value(row, mapping, "registration_end")[:20] or None,
            "official_url": _row_value(row, mapping, "official_url") or None,
            "source": source,
            "parse_status": "parsed",
            "parse_confidence": 1.0,
            "status": 1,
            "evidence_json": {
                "excel_row": int(index) + 2,
                "headers": {field: column for field, column in mapping.items()},
            },
        }
        if len(report["samples"]) < 5:
            report["samples"].append(
                {"row": int(index) + 2, "job_name": job_name, "employer": employer}
            )
        if apply:
            db.add(PolicePost(**values))
            report["inserted"] += 1
    if apply and report["inserted"]:
        db.commit()
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Excel 岗位明细导入")
    parser.add_argument("--xlsx", default="data/test_jobs.xlsx")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    path = Path(args.xlsx)
    if not path.is_file():
        print(json.dumps({"error": "file_not_found", "file": str(path)}, ensure_ascii=False))
        return 2
    db = SessionLocal()
    try:
        report = import_workbook(db, path, apply=args.apply)
    finally:
        db.close()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not report["errors"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
