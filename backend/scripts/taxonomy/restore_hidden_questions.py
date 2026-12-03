# -*- coding: utf-8 -*-
"""恢复被隐藏但内容有效的题目。

背景：question_bank 有 1108 条 status=0。按归一化题干前 180 字比对，
614 条与已显示题重复（继续隐藏），494 条唯一且内容有效（应恢复显示）。

默认 dry-run。--apply 会先 sqlite3.backup，再逐题：
  1) status=1、audit_status=1
  2) classifier_v4 重新定位知识点/考点
  3) need_review：auto=0，review/blocked=1
  4) 同步 question_knowledge
并输出 docs/design/restore_hidden_questions_v1.json 审计。
"""
from __future__ import annotations

import argparse
import json
import sys
import re
import sqlite3
from collections import Counter
from datetime import datetime
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND))
DB_PATH = BACKEND / "data" / "question_bank.db"
BACKUP_DIR = BACKEND / "data" / "backups"
REPORT = BACKEND.parent / "docs" / "design" / "restore_hidden_questions_v1.json"


def norm_stem(text: str) -> str:
    s = re.sub(r"<[^>]+>", "", text or "")
    s = re.sub(r"\s+", "", s)
    return s[:180]


def load_rows(conn: sqlite3.Connection):
    conn.row_factory = sqlite3.Row
    visible = {norm_stem(r["question_content"]) for r in conn.execute(
        "select question_content from question_bank where status=1"
    )}
    hidden = conn.execute(
        "select * from question_bank where status=0 order by question_id"
    ).fetchall()
    dup = [r for r in hidden if norm_stem(r["question_content"]) in visible]
    uniq = [r for r in hidden if norm_stem(r["question_content"]) not in visible]
    return dup, uniq


def backup() -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = BACKUP_DIR / f"question_bank_pre_restore_{stamp}.db"
    src = sqlite3.connect(str(DB_PATH))
    dst = sqlite3.connect(str(dest))
    with dst:
        src.backup(dst)
    dst.close()
    src.close()
    return dest


def fallback_point(subject_id: int, sc_id: int | None):
    from app.services.taxonomy import canonical

    if sc_id:
        pts = canonical.children_of_subcategory(int(sc_id))
        if pts:
            return pts[0]
    pts = canonical.by_subject(int(subject_id or 1))
    return pts[0] if pts else None


def classify_row(conn, row, group_cache):
    from app.services.taxonomy.classifier_v4 import classify_v4
    from app.services.taxonomy import canonical

    ctx = ""
    gid = row["group_id"]
    if gid:
        if gid not in group_cache:
            g = conn.execute(
                "select shared_content from question_groups where id=?", (gid,)
            ).fetchone()
            group_cache[gid] = (g[0] if g else "") or ""
        ctx = group_cache[gid]
    res = classify_v4(
        row["question_content"], row["subject_id"], row["sub_category_id"],
        row["options"], ctx,
    )
    if not res.get("point_id"):
        p = fallback_point(row["subject_id"], row["sub_category_id"])
        if p:
            res = {"point_id": p["id"], "name": p["name"],
                   "sub_category_id": p["sub_category_id"],
                   "subject_id": row["subject_id"], "tier": "review",
                   "score": 0.0, "margin": 0.0, "reason": '{"fallback":true}'}
    p = canonical.point(res.get("point_id"))
    if p:
        res["name"] = p["name"]
        res["sub_category_id"] = p["sub_category_id"]
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    dup, uniq = load_rows(conn)
    if args.limit:
        uniq = uniq[: args.limit]
    print(f"status=0 总数={len(dup) + len(uniq) if not args.limit else 'limit'} 重复={len(dup)} 待恢复={len(uniq)}")
    print("待恢复样例:", [r["question_id"] for r in uniq[:15]])

    if not args.apply:
        for r in uniq[:10]:
            res = classify_row(conn, r, {})
            print(r["question_id"], res["tier"], res["sub_category_id"], res["name"])
        return

    bk = backup()
    print("备份:", bk)
    group_cache = {}
    stats = Counter()
    items = []
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        for i, row in enumerate(uniq, 1):
            res = classify_row(conn, row, group_cache)
            tier = res.get("tier") or "review"
            # 恢复题一律进入人工复核队列：v4 尚未达到 99%，可见与待复核分开
            need_review = 1
            conn.execute(
                "update question_bank set status=1, audit_status=1, point_id=?, "
                "sub_category_id=?, need_review=?, update_time=? where question_id=?",
                (res["point_id"], res["sub_category_id"], need_review, now, row["question_id"]),
            )
            conn.execute("delete from question_knowledge where question_id=?", (row["question_id"],))
            conn.execute(
                "insert or ignore into question_knowledge (question_id, knowledge_point_id) values (?,?)",
                (row["question_id"], res["point_id"]),
            )
            stats[tier] += 1
            stats[f"subject_{row['subject_id']}"] += 1
            items.append({
                "question_id": row["question_id"], "subject_id": row["subject_id"],
                "point_id": res["point_id"], "point_name": res["name"],
                "sub_category_id": res["sub_category_id"], "tier": tier,
                "score": res.get("score"), "reason": res.get("reason"),
            })
            if i % 100 == 0:
                conn.commit()
                print(f"进度 {i}/{len(uniq)}")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    report = {
        "batch": "restore-hidden-v1",
        "applied_at": now,
        "backup": str(bk),
        "duplicates_hidden": len(dup),
        "restored": len(uniq),
        "stats": dict(stats),
        "items": items,
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("完成:", dict(stats))
    print("审计:", REPORT)


if __name__ == "__main__":
    main()
