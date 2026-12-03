# -*- coding: utf-8 -*-
"""用最新 classifier_v4 重定位已恢复的 494 题（保持 need_review=1）。"""
from __future__ import annotations
import json, sqlite3, sys
from collections import Counter
from datetime import datetime
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND))
DB = BACKEND / "data" / "question_bank.db"
AUDIT = BACKEND.parent / "docs" / "design" / "restore_hidden_questions_v1.json"
OUT = BACKEND.parent / "docs" / "design" / "restore_hidden_reclassify_v2.json"


def main():
    from app.services.taxonomy.classifier_v4 import classify_v4
    from app.services.taxonomy import canonical

    ids = [int(x["question_id"]) for x in json.loads(AUDIT.read_text(encoding="utf-8"))["items"]]
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    bk = BACKEND / "data" / "backups" / f"question_bank_pre_reclassify_{stamp}.db"
    src = sqlite3.connect(str(DB)); dst = sqlite3.connect(str(bk))
    with dst: src.backup(dst)
    dst.close(); src.close()
    print("backup", bk)

    conn = sqlite3.connect(str(DB)); conn.row_factory = sqlite3.Row
    groups = {}
    stats = Counter(); items = []
    for i, qid in enumerate(ids, 1):
        r = conn.execute("select * from question_bank where question_id=?", (qid,)).fetchone()
        if not r:
            continue
        gid = r["group_id"]
        if gid and gid not in groups:
            g = conn.execute("select shared_content from question_groups where id=?", (gid,)).fetchone()
            groups[gid] = (g[0] if g else "") or ""
        res = classify_v4(r["question_content"], r["subject_id"], r["sub_category_id"], r["options"], groups.get(gid, ""))
        p = canonical.point(res.get("point_id"))
        if not p:
            stats["no_point"] += 1
            continue
        conn.execute(
            "update question_bank set point_id=?, sub_category_id=?, need_review=1, update_time=? where question_id=?",
            (p["id"], p["sub_category_id"], datetime.now().strftime("%Y-%m-%d %H:%M:%S"), qid),
        )
        conn.execute("delete from question_knowledge where question_id=?", (qid,))
        conn.execute("insert or ignore into question_knowledge (question_id, knowledge_point_id) values (?,?)", (qid, p["id"]))
        stats[res.get("tier") or "none"] += 1
        items.append({"question_id": qid, "point_id": p["id"], "point_name": p["name"],
                      "sub_category_id": p["sub_category_id"], "tier": res.get("tier")})
        if i % 100 == 0:
            conn.commit(); print("进度", i, "/", len(ids))
    conn.commit(); conn.close()
    OUT.write_text(json.dumps({"backup": str(bk), "count": len(items), "stats": dict(stats), "items": items},
                              ensure_ascii=False, indent=2), encoding="utf-8")
    print("done", dict(stats), OUT)


if __name__ == "__main__":
    main()
