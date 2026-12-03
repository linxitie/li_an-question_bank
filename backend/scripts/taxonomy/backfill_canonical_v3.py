#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Canonical v3 backfill (P2).

默认 dry-run：只读，输出 3459 道可见题的归类计划。
--apply：sqlite3.backup 后分批写 question_bank / question_knowledge / 审计表。
--revert：按批次审计还原 point_id 与 sub_category_id。

规则：
  1) 已有 active L2 -> 保留；补 sub_category_id。
  2) active L3 且 parent 为 active L2 -> 归到 parent L2（L3 不再作为导航考点）。
  3) 无 point / fallback / 失效 L3 -> classifier_v3 分类；review/blocked 仍落 best，
     need_review=1，学生端不显示“未分类”。
  4) 无任何信号 -> 按 sub_category 的第一考点，再按科目兜底；标记 fallback。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Tuple

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent
sys.path.insert(0, str(BACKEND))

from app.services.taxonomy import canonical  # noqa: E402
from app.services.taxonomy.classifier_v3 import default_classifier  # noqa: E402

DB_DEFAULT = BACKEND / "data" / "question_bank.db"
AUDIT_DDL = """
CREATE TABLE IF NOT EXISTS question_classify_audit (
  audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
  batch_id TEXT NOT NULL,
  question_id INTEGER NOT NULL,
  old_point_id INTEGER,
  new_point_id INTEGER,
  old_sub_category_id INTEGER,
  new_sub_category_id INTEGER,
  old_need_review INTEGER,
  new_need_review INTEGER,
  score REAL DEFAULT 0,
  margin REAL DEFAULT 0,
  tier TEXT NOT NULL,
  reason TEXT,
  source TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
)
"""
AUDIT_INDEX = "CREATE INDEX IF NOT EXISTS ix_qca_batch ON question_classify_audit(batch_id, question_id)"


def _options_text(raw) -> Optional[str]:
    if raw is None:
        return None
    if isinstance(raw, str):
        return raw
    try:
        return json.dumps(raw, ensure_ascii=False)
    except Exception:
        return str(raw)


def _point_map(con: sqlite3.Connection) -> Dict[int, dict]:
    rows = con.execute(
        "select point_id,point_name as name,subject_id,parent_id,level,sub_category_id,status,is_fallback "
        "from knowledge_point"
    )
    return {
        int(r[0]): {
            "id": int(r[0]), "name": r[1], "subject_id": int(r[2] or 0),
            "parent_id": int(r[3] or 0), "level": int(r[4] or 0),
            "sub_category_id": int(r[5] or 0) if r[5] else None,
            "status": int(r[6] or 0), "is_fallback": int(r[7] or 0),
        }
        for r in rows
    }


def _choose_fallback(cands: List[dict], subject_id: int, sub_category_id: Optional[int]) -> Optional[dict]:
    if sub_category_id:
        for p in cands:
            if int(p.get("sub_category_id") or 0) == int(sub_category_id):
                return p
    # 行测/申论/公专的保守兜底；仅用于“无任何文本信号”的极端题，并强制复核。
    by_name = {p.get("name"): p for p in cands}
    preferred = {1: "法律常识", 2: "归纳概括", 3: "法学基础理论"}.get(subject_id)
    if preferred and preferred in by_name:
        return by_name[preferred]
    return cands[0] if cands else None


def build_plan(con: sqlite3.Connection, limit: Optional[int] = None) -> List[dict]:
    con.row_factory = sqlite3.Row
    points = _point_map(con)
    groups = {int(r[0]): (r[1] or "") for r in con.execute("select id, shared_content from question_groups")}
    sql = """
      select q.question_id,q.subject_id,q.type_id,q.question_content,q.options,q.group_id,
             q.point_id,q.sub_category_id,q.need_review,q.xingce_subcategory,
             k.level as k_level,k.parent_id as k_parent,k.status as k_status,k.is_fallback as k_fallback,
             k.sub_category_id as k_sc
      from question_bank q
      left join knowledge_point k on q.point_id=k.point_id
      where q.status=1 and q.audit_status=1
      order by q.question_id
    """
    if limit:
        sql += " limit ?"
        rows = con.execute(sql, (int(limit),)).fetchall()
    else:
        rows = con.execute(sql).fetchall()
    clf = default_classifier()
    plan: List[dict] = []
    for r in rows:
        qid = int(r["question_id"])
        subject_id = int(r["subject_id"] or 1)
        old_pid = int(r["point_id"] or 0) or None
        old_sc = int(r["sub_category_id"] or 0) or None
        old_need = int(r["need_review"] or 0)
        cur = points.get(old_pid) if old_pid else None
        target: Optional[dict] = None
        source = "keep"
        tier = "keep"
        score = margin = 0.0
        reason = ""

        # A. 已在 active canonical L2
        if cur and cur["level"] == 2 and cur["status"] == 1 and not cur["is_fallback"] and cur["sub_category_id"]:
            target = cur
            source = "keep-l2"
        # B. active L3 且父级是 active L2 -> 归并到父级
        elif cur and cur["level"] == 3 and cur["status"] == 1 and cur["parent_id"]:
            parent = points.get(int(cur["parent_id"]))
            if parent and parent["level"] == 2 and parent["status"] == 1 and not parent["is_fallback"] and parent["sub_category_id"]:
                target = parent
                source = "l3-parent"
                tier = "structural"
        # C. 其余（无 point / fallback / 失效层级 / 孤儿 L3）分类
        if target is None:
            ctx = groups.get(int(r["group_id"] or 0), "")
            d = clf.classify(
                r["question_content"] or "",
                subject_id,
                old_sc,
                _options_text(r["options"]),
                ctx,
            )
            source = "classifier"
            tier = d.get("tier") or "blocked"
            score = float(d.get("score") or 0.0)
            margin = float(d.get("margin") or 0.0)
            reason = d.get("reason") or ""
            pid = d.get("point_id")
            if pid:
                target = points.get(int(pid))
            if target is None:
                cands = canonical.by_subject(subject_id)
                fb = _choose_fallback(cands, subject_id, old_sc)
                if fb is None:
                    raise RuntimeError(f"no fallback point for subject={subject_id}")
                target = points[int(fb["id"])]
                tier = "fallback"
                reason = json.dumps({"fallback": True, "old": old_pid}, ensure_ascii=False)
                source = "fallback"

        assert target is not None and target["level"] == 2 and target["status"] == 1
        new_pid = int(target["id"])
        new_sc = int(target["sub_category_id"] or 0) or None
        new_need = old_need if source in ("keep-l2", "l3-parent") else 1
        changed = (new_pid != old_pid) or (new_sc != old_sc) or (new_need != old_need)
        if not changed:
            continue
        plan.append({
            "question_id": qid, "subject_id": subject_id,
            "old_point_id": old_pid, "new_point_id": new_pid,
            "old_sub_category_id": old_sc, "new_sub_category_id": new_sc,
            "old_need_review": old_need, "new_need_review": new_need,
            "old_name": cur["name"] if cur else None,
            "new_name": target["name"],
            "tier": tier, "source": source, "score": score, "margin": margin,
            "reason": reason,
        })
    return plan


def _summary(plan: List[dict]) -> dict:
    return {
        "changes": len(plan),
        "by_source": dict(Counter(x["source"] for x in plan)),
        "by_tier": dict(Counter(x["tier"] for x in plan)),
        "by_subject": dict(Counter(x["subject_id"] for x in plan)),
        "to_points": Counter(x["new_name"] for x in plan).most_common(20),
        "samples": [
            {k: x[k] for k in ("question_id", "subject_id", "old_name", "new_name", "tier", "source", "score")}
            for x in plan[:20]
        ],
    }


def apply_plan(con: sqlite3.Connection, plan: List[dict], batch_id: str) -> None:
    con.execute(AUDIT_DDL)
    con.execute(AUDIT_INDEX)
    con.commit()
    for start in range(0, len(plan), 200):
        chunk = plan[start:start + 200]
        for x in chunk:
            con.execute(
                "update question_bank set point_id=?, sub_category_id=?, need_review=? where question_id=?",
                (x["new_point_id"], x["new_sub_category_id"], x["new_need_review"], x["question_id"]),
            )
            con.execute("delete from question_knowledge where question_id=?", (x["question_id"],))
            con.execute(
                "insert into question_knowledge(question_id, knowledge_point_id) values (?,?)",
                (x["question_id"], x["new_point_id"]),
            )
            con.execute(
                "insert into question_classify_audit"
                "(batch_id,question_id,old_point_id,new_point_id,old_sub_category_id,new_sub_category_id,"
                " old_need_review,new_need_review,score,margin,tier,reason,source) "
                "values (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (batch_id, x["question_id"], x["old_point_id"], x["new_point_id"],
                 x["old_sub_category_id"], x["new_sub_category_id"], x["old_need_review"],
                 x["new_need_review"], x["score"], x["margin"], x["tier"], x["reason"], x["source"]),
            )
        con.commit()
        print(f"  committed {min(start + 200, len(plan))}/{len(plan)}")


def revert(con: sqlite3.Connection, batch_id: str) -> int:
    rows = con.execute(
        "select question_id, old_point_id, old_sub_category_id, old_need_review "
        "from question_classify_audit where batch_id=? order by audit_id",
        (batch_id,),
    ).fetchall()
    for qid, op, osc, onr in rows:
        con.execute(
            "update question_bank set point_id=?, sub_category_id=?, need_review=? where question_id=?",
            (op, osc, onr, qid),
        )
        con.execute("delete from question_knowledge where question_id=?", (qid,))
        if op:
            con.execute("insert or ignore into question_knowledge(question_id, knowledge_point_id) values (?,?)", (qid, op))
    con.commit()
    return len(rows)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(DB_DEFAULT))
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--revert", metavar="BATCH_ID")
    ap.add_argument("--batch-id", default=f"canonical-v3-{time.strftime('%Y%m%d-%H%M%S')}")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    db = Path(args.db)
    if not db.exists():
        raise SystemExit(f"db not found: {db}")

    con = sqlite3.connect(str(db))
    if args.revert:
        n = revert(con, args.revert)
        print(json.dumps({"reverted": n, "batch_id": args.revert}, ensure_ascii=False))
        return 0

    plan = build_plan(con, args.limit or None)
    summary = _summary(plan)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if not args.apply:
        print("\n[dry-run] no writes. use --apply to write.")
        return 0

    backup = db.parent / "backups" / f"{db.stem}_pre_backfill_{time.strftime('%Y%m%d_%H%M%S')}.db"
    backup.parent.mkdir(parents=True, exist_ok=True)
    dst = sqlite3.connect(str(backup))
    con.backup(dst)
    dst.close()
    print(f"backup: {backup}")

    apply_plan(con, plan, args.batch_id)
    # 写后核对
    bad = con.execute(
        """select count(*) from question_bank q left join knowledge_point k on q.point_id=k.point_id
           where q.status=1 and q.audit_status=1 and
             (q.point_id is null or q.point_id=0 or k.level<>2 or k.status<>1 or k.is_fallback=1)"""
    ).fetchone()[0]
    nullsc = con.execute(
        """select count(*) from question_bank q left join knowledge_point k on q.point_id=k.point_id
           where q.status=1 and q.audit_status=1 and (q.sub_category_id is null or q.sub_category_id=0)"""
    ).fetchone()[0]
    print(json.dumps({"batch_id": args.batch_id, "changes": len(plan), "bad_point": bad,
                      "null_sub_category": nullsc, "backup": str(backup)}, ensure_ascii=False))
    return 0 if bad == 0 and nullsc == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())