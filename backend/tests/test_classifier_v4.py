# -*- coding: utf-8 -*-
"""分类器 v4 回归：高置信样例（真实题库 + 人工判定）。"""
import sqlite3
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.services.taxonomy.classifier_v4 import classify_v4  # noqa: E402

DB = BACKEND / "data" / "question_bank.db"

CASES = [
    # qid, 期望考点名, 期望 sub_category_id
    (1542, "习近平新时代中国特色社会主义思想", 1),
    (4600, "习近平新时代中国特色社会主义思想", 1),
    (4865, "党的二十大精神", 1),
    (4988, "党的二十大精神", 1),
    (4997, "马克思主义基本原理", 1),
    (4721, "党和国家方针政策", 1),
    (4890, "逻辑填空", 3),
    (4495, "经济常识", 2),
    (4389, "文化常识", 2),
    (4879, "文化常识", 2),
    (4529, "逻辑填空", 3),
    (4899, "逻辑填空", 3),
    (4514, "数学运算", 4),
    (4925, "数学运算", 4),
    (4750, "科技常识", 2),
    (4506, "科技常识", 2),
    (4768, "片段阅读", 3),
    (4441, "类比推理", 5),
    (4747, "马克思主义基本原理", 1),
    (4411, "数学运算", 4),
    (4919, "片段阅读", 3),
    (4426, "语句表达", 3),
    (4440, "类比推理", 5),
    (4400, "数学运算", 4),
    (4846, "统计术语", 6),
    (4935, "图形推理", 5),
    (5056, "图形推理", 5),
    (4444, "类比推理", 5),
    (4955, "类比推理", 5),
    (4474, "统计术语", 6),
    (4717, "统计术语", 6),
    (4484, "统计术语", 6),
    (4594, "速算技巧", 6),
    (4619, "科技常识", 2),
    (4769, "文化常识", 2),
    (4691, "类比推理", 5),
    # 回归：政治题不得被「工程/规律性/不属于」误推到数学/图形/定义
    (4383, "习近平新时代中国特色社会主义思想", 1),
    (4983, "习近平新时代中国特色社会主义思想", 1),
    (4986, "党的二十大精神", 1),
    (4989, "党的二十大精神", 1),
    # 回归：文化题不得被「书籍」误推到常识，也不得被冒号推到类比
    (4729, "文化常识", 2),
    (4872, "文化常识", 2),
    # 回归：文章脉络->片段阅读、满减->数学运算、合议庭->刑事执法、借警服->职业纪律
    (4778, "片段阅读", 3),
    (5046, "数学运算", 4),
    (2880, "刑事执法基础知识", 14),
    (4368, "人民警察职业纪律", 1),
]


def _load(qid):
    conn = sqlite3.connect(str(DB))
    conn.row_factory = sqlite3.Row
    row = conn.execute("select * from question_bank where question_id=?", (qid,)).fetchone()
    ctx = ""
    if row["group_id"]:
        g = conn.execute(
            "select shared_content from question_groups where id=?", (row["group_id"],)
        ).fetchone()
        ctx = (g[0] if g else "") or ""
    conn.close()
    return row, ctx


@pytest.mark.parametrize("qid,expected_name,expected_sc", CASES)
def test_v4_high_confidence_cases(qid, expected_name, expected_sc):
    row, ctx = _load(qid)
    res = classify_v4(
        row["question_content"], row["subject_id"], row["sub_category_id"],
        row["options"], ctx,
    )
    assert res["name"] == expected_name, f"{qid} -> {res['name']} != {expected_name}"
    assert res["sub_category_id"] == expected_sc
    assert res["tier"] in ("auto", "review"), f"{qid} blocked"


def test_v4_colon_not_analogy():
    row, ctx = _load(3015)
    res = classify_v4(
        row["question_content"], row["subject_id"], row["sub_category_id"],
        row["options"], ctx,
    )
    assert res["name"] != "类比推理", f"3015 被冒号规则误判: {res}"


def test_v4_real_colon_analogy():
    row, ctx = _load(2242)
    res = classify_v4(
        row["question_content"], row["subject_id"], row["sub_category_id"],
        row["options"], ctx,
    )
    assert res["name"] == "类比推理", f"2242 -> {res}"
