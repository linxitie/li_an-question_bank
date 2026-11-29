# -*- coding: utf-8 -*-
"""广西卷（GZ-2018-GX）补答案后的回归：现在必须**可考且答案齐全**。

背景：2026-11-27 该卷因 10 道判断题「解析错位」被停用。同日按人工核对结论
（题干 ↔ 官方 PDF 解析块内容比对，不看题号）补齐答案与解析，重新开考。
本用例锁住这个最终状态，防止又退回"错位/缺答案/停考"。

断言：
  G1 卷内 96 题、96 题有答案、缺口 0
  G2 exam_open=1 且学生 can_enter=true
  G3 18 道判断题都有 A/B 选项且答案是 A/B
  G4 10 道曾错位的题，其**解析话题与题干一致**（抽查标志性关键词）
  G5 其它 4 套公开卷不受影响，仍可考
"""
import io
import os
import sqlite3
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import requests

# 本脚本位于 backend/tests/e2e/ → parents[3] 是仓库根；DB 用绝对路径，不依赖 cwd
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
DB = os.path.join(ROOT, "backend", "data", "question_bank.db")
API = "http://127.0.0.1:8001"
PAPER = 12

res = []


def check(tag, desc, ok, note=""):
    res.append(bool(ok))
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
c.row_factory = sqlite3.Row

# ---- G1：答案齐全 ----
rel = c.execute("select count(*) from paper_question_relation where paper_id=?", (PAPER,)).fetchone()[0]
filled = c.execute(
    "select count(*) from paper_question_relation r join question_bank q "
    "on q.question_id=r.question_id where r.paper_id=? "
    "and q.answer is not null and trim(q.answer)!=''", (PAPER,)).fetchone()[0]
check("G1", "卷内 96 题且答案全覆盖", rel == 96 and filled == 96,
      f"题数={rel} 有答案={filled} 缺={rel - filled}")

# ---- G2：已开考 + 学生可进（走接口）----
j = requests.post(f"{API}/api/auth/login",
                  data={"username": "202516001", "password": "test123456"}, timeout=20).json()
h = {"Authorization": "Bearer " + j["access_token"]}
s = requests.get(f"{API}/api/exams/{PAPER}/session", headers=h, timeout=20).json()
open_flag = c.execute("select exam_open from exam_paper where paper_id=?", (PAPER,)).fetchone()[0]
check("G2", "已开考且学生可进入", open_flag == 1 and s.get("can_enter") is True,
      f"exam_open={open_flag} can_enter={s.get('can_enter')} q={s.get('question_count')}")

# ---- G3：18 道判断题选项与答案 ----
judges = c.execute(
    "select r.question_order, q.question_id, q.options, q.answer "
    "from paper_question_relation r join question_bank q on q.question_id=r.question_id "
    "where r.paper_id=? and r.question_order between 79 and 96 order by r.question_order",
    (PAPER,)).fetchall()
bad = [(r["question_order"], r["answer"]) for r in judges
       if not (r["options"] and "正确" in r["options"] and "错误" in r["options"])
       or (r["answer"] or "").strip() not in ("A", "B")]
check("G3", "18 道判断题均有 A(正确)/B(错误) 选项与 A/B 答案", len(judges) == 18 and not bad,
      f"题数={len(judges)} 违规={bad[:4]}")

# ---- G4：曾错位的 10 题，解析话题必须与题干一致（抽查标志词）----
# 这些标志词来自官方 PDF 对应块的正文；错位时解析里根本不会出现。
MARKERS = {
    484: ["交通事故", "围观"],      # Q87 题干：交通事故、围观群众
    485: ["证人"],                  # Q88 题干：拒绝作证的证人
    488: ["通知"],                  # Q91 题干：通知被传唤人家属
    489: ["保密", "登记"],          # Q92 题干：报案人不愿公开姓名
    492: ["如实", "记录"],          # Q95 题干：按自己理解记录
}
bad4 = []
for qid, kws in MARKERS.items():
    row = c.execute("select answer_analysis from question_bank where question_id=?",
                    (qid,)).fetchone()
    ana = (row["answer_analysis"] or "") if row else ""
    if not any(k in ana for k in kws):
        bad4.append((qid, kws, ana[:40]))
check("G4", "曾错位的判断题，解析话题与题干一致（抽查 5 题）", not bad4,
      f"不符={bad4[:2]}" if bad4 else "5 个标志词全部命中")

# ---- G5：其它 4 套公开卷不受影响 ----
others = []
for pid in (8, 9, 10, 11):
    r = requests.get(f"{API}/api/exams/{pid}/session", headers=h, timeout=20).json()
    others.append((pid, r.get("can_enter")))
check("G5", "其它 4 套公开卷仍可考", all(x[1] for x in others), str(others))

c.close()
print(f"\n合计 {sum(res)}/{len(res)} 通过")
sys.exit(0 if sum(res) == len(res) else 1)
