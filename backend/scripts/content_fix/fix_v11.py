#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""v11 内容清洗（R2）：剥离混入题干/解析的试卷分节说明。

背景（实测）：PDF 按页抽取时把「二、言语理解与表达：本部分包括……请根据题目
要求……最恰当的答案。」整段粘在题干尾部或解析开头；这类文字属于试卷版式，
不属于题目本身，会误导做题与复盘。

本脚本只做**可判定的删除**：
  · 固定句式的分节说明（科目名 + 本部分包括…… + 请根据题目要求……）；
  · 行尾孤立的「给具体单位型」等解析残留；
不重写任何数字、公式、选项与答案 —— 无法判定的缺陷留给「内容修复中心」人工处理。

用法：
  python scripts/content_fix/fix_v11.py            # 只扫描，输出报告
  python scripts/content_fix/fix_v11.py --apply    # 备份后写库
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "data" / "question_bank.db"
BACKUP_DIR = ROOT / "data" / "backups"

SECTION_NAMES = "言语理解与表达|数量关系|判断推理|资料分析|常识判断|知觉速度与准确性|科学推理|公安专业科目|申论"
# 完整分节说明：科目标题 + 本部分包括…… + 请根据题目要求……
PRELUDE_RE = re.compile(
    r"\s*[一二三四五六七八九十]+\s*、\s*(?:" + SECTION_NAMES + r")\s*[:：]"
    r"\s*本部分包括[^。]{0,80}。?\s*请根据题目要求[^。]{0,80}。?",
)
# 只有标题 + 一句说明的短变体（例如「二、数量关系：在这部分试题中……」）


def clean(text: str) -> tuple[str, list[str]]:
    """只删除固定句式的分节说明；不做空白归一化，避免无意义改动。"""
    if not text:
        return text, []
    out = PRELUDE_RE.sub(" ", text)
    hits = ["prelude"] if out != text else []
    if hits:
        out = re.sub(r"[ \t]{2,}", " ", out).strip()
    return out, hits


def backup() -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    dst = BACKUP_DIR / f"question_bank_pre_v11fix_{datetime.now():%Y%m%d_%H%M%S}.db"
    src = sqlite3.connect(str(DB))
    out = sqlite3.connect(str(dst))
    with out:
        src.backup(out)
    src.close()
    out.close()
    return dst


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="写库（默认只扫描）")
    ap.add_argument("--report", default=str(ROOT / "data" / "audit" / "v11_content_fix.json"))
    args = ap.parse_args()

    con = sqlite3.connect(str(DB))
    rows = con.execute(
        "select question_id, subject_id, question_content, answer_analysis from question_bank"
    ).fetchall()

    changes = []
    for qid, subject_id, stem, analysis in rows:
        new_stem, stem_hits = clean(stem or "")
        new_analysis, ana_hits = clean(analysis or "")
        if new_stem != (stem or "") or new_analysis != (analysis or ""):
            changes.append({
                "question_id": qid,
                "subject_id": subject_id,
                "stem_hits": stem_hits,
                "analysis_hits": ana_hits,
                "stem_before": (stem or "")[-160:],
                "stem_after": new_stem[-160:],
                "analysis_before": (analysis or "")[:160],
                "analysis_after": new_analysis[:160],
                "_new_stem": new_stem,
                "_new_analysis": new_analysis,
            })

    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "applied": bool(args.apply),
        "scanned": len(rows),
        "changed": len(changes),
        "stem_changed": sum(1 for c in changes if c["stem_hits"]),
        "analysis_changed": sum(1 for c in changes if c["analysis_hits"]),
        "items": [{k: v for k, v in c.items() if not k.startswith("_")} for c in changes],
    }
    Path(args.report).parent.mkdir(parents=True, exist_ok=True)
    Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"scanned={len(rows)} changed={len(changes)} "
          f"stem={report['stem_changed']} analysis={report['analysis_changed']}")

    if args.apply and changes:
        bak = backup()
        print("backup:", bak)
        with con:
            con.executemany(
                "update question_bank set question_content=?, answer_analysis=? where question_id=?",
                [(c["_new_stem"], c["_new_analysis"], c["question_id"]) for c in changes],
            )
        print("applied", len(changes))
    con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())