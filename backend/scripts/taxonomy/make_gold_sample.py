"""生成题库分类金标准候选表（只读，不改库）。

用途：为 400 题人工金标提供分层抽样底稿，人工只需填写
「知识点(人工确认)」「考点(人工确认)」「判定笔记」三列。
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DB = ROOT / "backend" / "data" / "question_bank.db"
OUT = ROOT / "docs" / "design" / "题目分类金标准_v1.csv"


def clean(text: str | None, limit: int = 220) -> str:
    value = re.sub(r"<[^>]+>", " ", text or "")
    value = re.sub(r"\[IMAGE:[^\]]+\]", "[图]", value)
    return re.sub(r"\s+", " ", value).strip()[:limit]


def options_text(raw: str | None, limit: int = 240) -> str:
    try:
        data = json.loads(raw or "[]")
        if isinstance(data, dict):
            data = list(data.values())
        parts = []
        for item in data:
            value = (
                item.get("value") or item.get("text") or item.get("content") or ""
                if isinstance(item, dict)
                else str(item)
            )
            parts.append(clean(value, 60))
        return " / ".join(parts)[:limit]
    except Exception:
        return clean(raw, limit)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=400)
    parser.add_argument("--seed", type=int, default=20261202)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    rows = db.execute(
        """
        select q.question_id, q.subject_id, q.question_content, q.options, q.need_review,
               s.subject_name, p.point_id, p.point_name,
               d.xingce_subcategory, d.shenlun_subcategory,
               d.gongzhuan_subcategory, d.other_subcategory
        from question_bank q
        join knowledge_point p on p.point_id = q.point_id
        join question_subject s on s.subject_id = q.subject_id
        left join question_detail_category d on d.question_id = q.question_id
        where q.status = 1 and q.audit_status = 1
          and p.status = 1 and p.level = 2 and p.is_fallback = 0
        order by q.question_id
        """
    ).fetchall()

    by_point: dict[int, list[sqlite3.Row]] = {}
    for row in rows:
        by_point.setdefault(row["point_id"], []).append(row)

    rng = random.Random(args.seed)
    picked: list[sqlite3.Row] = []
    for items in by_point.values():
        picked.extend(rng.sample(items, min(4, len(items))))
    seen = {row["question_id"] for row in picked}
    rest = [row for row in rows if row["question_id"] not in seen]
    rng.shuffle(rest)
    picked.extend(rest[: max(0, args.limit - len(picked))])
    picked = sorted(picked[: args.limit], key=lambda row: row["question_id"])

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "题号",
                "科目",
                "知识点(人工确认)",
                "考点(人工确认)",
                "当前判定考点",
                "是否待复核",
                "题干摘要",
                "选项摘要",
                "判定笔记",
            ]
        )
        for row in picked:
            kp = row["xingce_subcategory"] if row["subject_id"] == 1 else (
                row["shenlun_subcategory"] if row["subject_id"] == 2 else row["gongzhuan_subcategory"]
            )
            if not kp or kp == "无":
                kp = (
                    row["xingce_subcategory"]
                    or row["shenlun_subcategory"]
                    or row["gongzhuan_subcategory"]
                    or row["other_subcategory"]
                    or ""
                )
            writer.writerow(
                [
                    row["question_id"],
                    row["subject_name"],
                    "",
                    "",
                    row["point_name"],
                    "是" if row["need_review"] else "否",
                    clean(row["question_content"]),
                    options_text(row["options"]),
                    "",
                ]
            )

    print(
        f"visible={len(rows)} points={len(by_point)} picked={len(picked)} "
        f"need_review={sum(1 for row in picked if row['need_review'])} out={args.out}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
