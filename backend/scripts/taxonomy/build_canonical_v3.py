# -*- coding: utf-8 -*-
"""生成 3 科目 -> 16 知识点 -> 91 考点规范树与 canonical_v3 规则。

只读数据库与 exam_points.yaml，输出到 docs/design 与 services/taxonomy/rules。
不写业务库，可重复执行。
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
DB = ROOT / "backend" / "data" / "question_bank.db"
YAML_PATH = ROOT / "backend" / "app" / "services" / "taxonomy" / "exam_points.yaml"
OUT_TREE = ROOT / "docs" / "design" / "题库三层规范树_v1.json"
OUT_RULES = ROOT / "backend" / "app" / "services" / "taxonomy" / "rules" / "canonical_v3.json"

# 历史上 YAML 的 7 个 point_id 与当前库不一致（改名或重挂），按业务含义固定映射。
YAML_ID_MAP = {
    22: 1084,   # 逻辑判断 -> 逻辑推理
    24: 1085,   # 定义判断 -> 定义推理
    52: 1125,   # 事务文书 -> 事务写作
    59: 1131,   # 策论文 -> 政策文
    61: 1143,   # 政治敏锐性与鉴别力 -> 政治敏锐性能够与鉴别力
    65: 1155,   # 中国特色社会主义法治理论 -> 中国特色社会主义
    73: 1156,   # 公安工作根本原则 -> 公安工作基本原则
}

_IMAGE_RE = re.compile(r"\[IMAGE:[^\]]*\]")
_TAG_RE = re.compile(r"<[^>]+>")


def clean_text(text: str | None, limit: int = 500) -> str:
    if not text:
        return ""
    s = _IMAGE_RE.sub(" ", str(text))
    s = _TAG_RE.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:limit]


def load_db():
    con = sqlite3.connect(str(DB))
    con.row_factory = sqlite3.Row
    return con


def build() -> tuple[dict, dict]:
    rules_yaml = yaml.safe_load(YAML_PATH.read_text(encoding="utf-8")) or {}
    rule_sc: dict[int, list[dict]] = {}
    for sc_id, block in (rules_yaml.get("sub_categories") or {}).items():
        rule_sc[int(sc_id)] = list(block.get("points") or [])

    con = load_db()
    subjects = [
        {"id": int(r["subject_id"]), "name": r["subject_name"]}
        for r in con.execute(
            "select subject_id, subject_name from question_subject where status=1 order by subject_id"
        )
    ]
    scs = [
        {"id": int(r["id"]), "subject_id": int(r["subject_id"]), "name": r["name"]}
        for r in con.execute(
            "select id, subject_id, name from sub_categories where status=1 order by subject_id, sort_order, id"
        )
    ]
    points = []
    for r in con.execute(
        """select point_id, point_name, subject_id, sub_category_id, parent_id,
                  level, is_fallback
           from knowledge_point
           where level=2 and status=1
           order by subject_id, sub_category_id, sort_order, point_id"""
    ):
        pid = int(r["point_id"])
        sc_id = int(r["sub_category_id"] or 0)
        by_id = {YAML_ID_MAP.get(int(p["id"]), int(p["id"])): p for p in rule_sc.get(sc_id, [])}
        rule = by_id.get(pid, {})
        # 从已标注题中取示例（优先 L2 直挂，再取 L3 子节点）
        ids = [
            int(x[0])
            for x in con.execute(
                """select question_id from question_bank
                   where status=1 and audit_status=1 and point_id=?
                   order by question_id limit 12""",
                (pid,),
            )
        ]
        if len(ids) < 12:
            ids += [
                int(x[0])
                for x in con.execute(
                    """select q.question_id from question_bank q
                       join knowledge_point kp on kp.point_id=q.point_id
                       where q.status=1 and q.audit_status=1 and kp.level=3
                         and kp.parent_id=? and q.point_id not in (select point_id from knowledge_point where level=2)
                       order by q.question_id limit ?""",
                    (pid, 12 - len(ids)),
                )
            ]
        points.append(
            {
                "id": pid,
                "name": r["point_name"],
                "subject_id": int(r["subject_id"]),
                "sub_category_id": sc_id,
                "level": 2,
                "is_fallback": int(r["is_fallback"] or 0),
                "keywords": [str(k) for k in (rule.get("keywords") or [])],
                "patterns": [str(p) for p in (rule.get("patterns") or [])],
                "exclude": [str(k) for k in (rule.get("exclude") or [])],
                "example_question_ids": ids,
            }
        )

    # 校验：91 个考点、16 个知识点、3 个科目，且 YAML 与 DB 一一对应
    if len(subjects) != 3:
        raise SystemExit(f"subject count {len(subjects)} != 3")
    if len(scs) != 16:
        raise SystemExit(f"sub_category count {len(scs)} != 16")
    if len(points) != 91:
        raise SystemExit(f"L2 count {len(points)} != 91")
    yaml_ids = {YAML_ID_MAP.get(int(p["id"]), int(p["id"])) for sc in rule_sc.values() for p in sc}
    db_ids = {p["id"] for p in points}
    if yaml_ids != db_ids:
        raise SystemExit(f"YAML/DB point ids differ: yaml-only={sorted(yaml_ids-db_ids)} db-only={sorted(db_ids-yaml_ids)}")

    tree = {
        "version": "v1",
        "generated_from": "question_bank.db + exam_points.yaml",
        "definition": "3 subjects -> 16 sub_categories (knowledge points) -> 91 level=2 points (canonical exam points); level=3 is a finer detail and never a navigation layer.",
        "subjects": subjects,
        "sub_categories": scs,
        "points": points,
    }
    rules = {
        "version": "v1",
        "definition": "canonical point rules; keywords/patterns/exclude are explainable signals, not the only classifier.",
        "subjects": {str(k): [int(x) for x in v] for k, v in (rules_yaml.get("subjects") or {}).items()},
        "points": {str(p["id"]): p for p in points},
    }
    con.close()
    return tree, rules


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    tree, rules = build()
    print(
        "subjects=%d sub_categories=%d points=%d keywords=%d"
        % (
            len(tree["subjects"]),
            len(tree["sub_categories"]),
            len(tree["points"]),
            sum(len(p["keywords"]) for p in tree["points"]),
        )
    )
    print("by_subject", {s["name"]: sum(1 for p in tree["points"] if p["subject_id"] == s["id"]) for s in tree["subjects"]})
    if args.dry_run:
        print("dry-run: not writing")
        return 0
    OUT_TREE.parent.mkdir(parents=True, exist_ok=True)
    OUT_RULES.parent.mkdir(parents=True, exist_ok=True)
    OUT_TREE.write_text(json.dumps(tree, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    OUT_RULES.write_text(json.dumps(rules, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("written", OUT_TREE, OUT_RULES)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())