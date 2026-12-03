# -*- coding: utf-8 -*-
"""导出待复核分类队列 CSV（默认只读）。

列：题号/来源(restored|original)/科目/当前知识点/当前考点/v4 知识点/v4 考点/
v4 档位/分数/差距/题干摘要/选项数/是否有解析/来源/人工判定/人工备注。
人工判定与备注留空，供教师逐条复核后回填。
"""
from __future__ import annotations

import csv
import json
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND))
DB = BACKEND / "data" / "question_bank.db"
OUT = BACKEND.parent / "docs" / "design" / "classification_review_queue_v1.csv"
RESTORED_AUDIT = BACKEND.parent / "docs" / "design" / "restore_hidden_questions_v1.json"


def clean(text: str, limit: int = 140) -> str:
    s = re.sub(r"<[^>]+>", "", text or "")
    s = re.sub(r"\s+", " ", s).strip()
    return s[:limit]


def main():
    from app.services.taxonomy.classifier_v4 import classify_v4
    from app.services.taxonomy import canonical

    restored = set()
    if RESTORED_AUDIT.exists():
        data = json.loads(RESTORED_AUDIT.read_text(encoding="utf-8"))
        restored = {int(x["question_id"]) for x in data.get("items", [])}

    conn = sqlite3.connect(str(DB))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "select * from question_bank where status=1 and need_review=1 order by question_id"
    ).fetchall()
    groups = {}
    for r in rows:
        gid = r["group_id"]
        if gid and gid not in groups:
            g = conn.execute("select shared_content from question_groups where id=?", (gid,)).fetchone()
            groups[gid] = (g[0] if g else "") or ""

    stats = Counter()
    items = []
    for i, r in enumerate(rows, 1):
        ctx = groups.get(r["group_id"], "")
        res = classify_v4(r["question_content"], r["subject_id"], r["sub_category_id"], r["options"], ctx)
        cur = canonical.point(r["point_id"]) or {}
        pred = canonical.point(res.get("point_id")) or {}
        stats[res.get("tier") or "none"] += 1
        items.append({
            "question_id": r["question_id"],
            "origin": "restored" if r["question_id"] in restored else "original",
            "subject_id": r["subject_id"],
            "subject_name": canonical.subject_name(r["subject_id"]),
            "current_sub_category": canonical.sc_name(r["sub_category_id"]),
            "current_point": cur.get("name") or "",
            "v4_sub_category": canonical.sc_name(res.get("sub_category_id")),
            "v4_point": pred.get("name") or "",
            "v4_tier": res.get("tier") or "",
            "v4_score": res.get("score"),
            "v4_margin": res.get("margin"),
            "stem": clean(r["question_content"]),
            "options_count": len(json.loads(r["options"] or "[]") or []),
            "has_analysis": 1 if (r["answer_analysis"] or "").strip() else 0,
            "source": r["source"] or "",
            "manual_verdict": "",
            "manual_note": "",
        })
        if i % 200 == 0:
            print(f"进度 {i}/{len(rows)}")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(items[0].keys()) if items else [])
        w.writeheader()
        w.writerows(items)
    print("rows", len(items), "tiers", dict(stats))
    print("out", OUT)


if __name__ == "__main__":
    main()
