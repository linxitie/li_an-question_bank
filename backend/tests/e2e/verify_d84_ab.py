# -*- coding: utf-8 -*-
"""D84-B（答案全覆盖校验）+ D84-A（补建缺答案的题）回归。

B：
  1) 学生传考试试卷、答案只覆盖 2/3 → 400，提示缺哪几题，且**不落库**（资料数不变）
  2) 同样的文件改传「资料试卷」→ 200，只留档
  3) 答案覆盖 3/3 → 200，建卷 3 题、总分 3.0
A：
  4) 先造一份"残卷"（B 之前的历史数据用 SQL 模拟：删掉一题关系与题目）
  5) 改答案（append_missing=false）→ 只覆盖答案，题数不变，返回 missing_in_bank=1
  6) 改答案（append_missing=true）→ appended=1，题数 3、总分 3.0
  7) 再调一次 append_missing=true → appended=0（幂等，不重复加题）
"""
import json
import sqlite3
import sys
import time
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import requests
from docx import Document

API = "http://127.0.0.1:8001"
ROOT = Path(__file__).resolve().parents[3]
DB = (ROOT / "backend/data/question_bank.db").as_posix()
TMP = ROOT / "_run/_tmp_d84b"
TMP.mkdir(parents=True, exist_ok=True)
STAMP = time.strftime("%H%M%S")
res = []


def check(tag, desc, ok, note=""):
    res.append(bool(ok))
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


def mk_q(path: Path, prefix: str, n=3):
    d = Document()
    d.add_paragraph("一、单项选择题")
    for i in range(1, n + 1):
        d.add_paragraph(f"{i}．{prefix}第{i}题（　）。")
        d.add_paragraph("A．甲    B．乙    C．丙    D．丁")
    d.save(str(path))


def mk_a(path: Path, letters: str):
    d = Document()
    d.add_paragraph(f"1-{len(letters)} {letters}")
    d.save(str(path))


j = requests.post(f"{API}/api/auth/login", data={"username": "202516001", "password": "test123456"}, timeout=20).json()
h = {"Authorization": "Bearer " + j["access_token"]}


def count_materials():
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    n = con.execute("select count(*) from study_material").fetchone()[0]
    con.close()
    return n


# ---------- B1：答案只覆盖 2/3 → 软门槛收下（2026-11-28 用户口径 B） ----------
Q1 = TMP / f"B1卷{STAMP}.docx"
A2 = TMP / f"B1卷{STAMP}_答案2题.docx"
A3 = TMP / f"B1卷{STAMP}_答案3题.docx"
mk_q(Q1, "B1")
mk_a(A2, "AB")
mk_a(A3, "ABC")
before = count_materials()
with Q1.open("rb") as fq, A2.open("rb") as fa:
    r = requests.post(f"{API}/api/materials/my/files", headers=h,
                      files={"file": (Q1.name, fq), "answer_file": (A2.name, fa)},
                      data={"subject": "gongzhuan", "type": "paper", "paper_kind": "exam"}, timeout=180)
body = r.json() if str(r.headers.get("content-type", "")).startswith("application/json") else {}
partial = body.get("partial") or {}
detail = str(body.get("detail") or "")
check("B1", "答案只覆盖 2/3 → 软门槛收下（200）", r.status_code == 200,
      f"HTTP {r.status_code} {detail[:70]}")
check("B2", "回报 partial：2/3、缺第 3 题",
      "2/3" in str(partial.get("summary") or "") and list(partial.get("missing_answers") or []) == [3],
      f"summary={str(partial.get('summary'))[:70]} missing={partial.get('missing_answers')}")

mid_b1 = body.get("material_id")
_m = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
_row = _m.execute("select m.paper_code, p.exam_open, p.description from study_material m "
                  "left join exam_paper p on p.paper_code=m.paper_code where m.material_id=?",
                  (mid_b1,)).fetchone() if mid_b1 else None
_m.close()
check("B3", "软门槛：卷已建但 exam_open=0、描述含「待补答案」",
      bool(_row) and int(_row[1] or 0) == 0 and "待补答案" in (_row[2] or ""), str(_row))
check("B3b", "资料确实新增 1 条（软门槛不再「不留痕」）", count_materials() == before + 1,
      f"{before} -> {count_materials()}")

# ---------- B4：另一份题本按「资料试卷」只留档 ----------
Q4 = TMP / f"B4卷{STAMP}.docx"
mk_q(Q4, "B4")
with Q4.open("rb") as fq:
    r2 = requests.post(f"{API}/api/materials/my/files", headers=h,
                       files={"file": (Q4.name, fq)},
                       data={"subject": "gongzhuan", "type": "paper", "paper_kind": "material"}, timeout=120)
b2 = r2.json()
check("B4", "改传「资料试卷」可以只留档", r2.status_code == 200 and b2.get("paper") is None,
      f"HTTP {r2.status_code} paper={b2.get('paper')}")

# ---------- B5：答案全覆盖 → 建卷 3 题 ----------
Q2 = TMP / f"B5卷{STAMP}.docx"
mk_q(Q2, "B5")
with Q2.open("rb") as fq, A3.open("rb") as fa:
    r3 = requests.post(f"{API}/api/materials/my/files", headers=h,
                       files={"file": (Q2.name, fq), "answer_file": (A3.name, fa)},
                       data={"subject": "gongzhuan", "type": "paper", "paper_kind": "exam"}, timeout=180)
b3 = r3.json()
paper = b3.get("paper") or {}
mid = b3.get("material_id")
code = paper.get("paper_code")
check("B5", "答案 3/3 覆盖 → 建卷 3 题、总分 3.0", r3.status_code == 200 and paper.get("question_count") == 3,
      f"题数={paper.get('question_count')} dropped={paper.get('dropped')}")

# ---------- A：把这份卷人为改回"残卷"（模拟 B 之前的历史数据） ----------
con = sqlite3.connect(DB)
cur = con.cursor()
pid = cur.execute("select paper_id from exam_paper where paper_code=?", (code,)).fetchone()[0]
rows = cur.execute("select r.question_id, r.question_order, q.question_content "
                   "from paper_question_relation r join question_bank q on q.question_id=r.question_id "
                   "where r.paper_id=? order by r.question_order", (pid,)).fetchall()
victim_qid = rows[-1][0]           # 拿掉最后一题
cur.execute("delete from paper_question_relation where paper_id=? and question_id=?", (pid, victim_qid))
cur.execute("delete from question_knowledge where question_id=?", (victim_qid,))
cur.execute("delete from question_bank where question_id=?", (victim_qid,))
cur.execute("update exam_paper set question_count=2, total_score=2.0 where paper_id=?", (pid,))
con.commit()
con.close()
con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
qc = con.execute("select question_count,total_score from exam_paper where paper_id=?", (pid,)).fetchone()
con.close()
check("A1", "已造出残卷（2 题 / 2.0 分）", qc == (2, 2.0), str(qc))

# ---------- A2：append_missing=false → 只改答案，题数不变 ----------
with A3.open("rb") as fa:
    r4 = requests.post(f"{API}/api/materials/my/paper/{mid}/answers", headers=h,
                       files={"answer_file": (A3.name, fa)}, timeout=120)
b4 = r4.json()
print("  改答案(不补):", json.dumps(b4, ensure_ascii=False))
check("A2", "不补题时题数仍是 2、并报告 missing_in_bank=1",
      b4.get("appended") == 0 and b4.get("missing_in_bank") == 1, f"missing={b4.get('missing_in_bank')}")

# ---------- A3：append_missing=true → 补回 1 题 ----------
with A3.open("rb") as fa:
    r5 = requests.post(f"{API}/api/materials/my/paper/{mid}/answers", headers=h,
                       files={"answer_file": (A3.name, fa)},
                       data={"append_missing": "true"}, timeout=120)
b5 = r5.json()
print("  改答案(补题):", json.dumps(b5, ensure_ascii=False))
con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
qc2 = con.execute("select question_count,total_score from exam_paper where paper_id=?", (pid,)).fetchone()
rel = con.execute("select count(*) from paper_question_relation where paper_id=?", (pid,)).fetchone()[0]
con.close()
check("A3", "补建后 appended=1", b5.get("appended") == 1, f"appended={b5.get('appended')}")
check("A4", "卷面回到 3 题 / 3.0 分", qc2 == (3, 3.0) and rel == 3, f"{qc2} relation={rel}")

# ---------- A5：再补一次 → 幂等 ----------
with A3.open("rb") as fa:
    r6 = requests.post(f"{API}/api/materials/my/paper/{mid}/answers", headers=h,
                       files={"answer_file": (A3.name, fa)},
                       data={"append_missing": "true"}, timeout=120)
b6 = r6.json()
con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
qc3 = con.execute("select question_count,total_score from exam_paper where paper_id=?", (pid,)).fetchone()
con.close()
check("A5", "重复补建幂等（appended=0、仍是 3 题）",
      b6.get("appended") == 0 and qc3 == (3, 3.0), f"appended={b6.get('appended')} {qc3}")

# ---------- 清理 ----------
con = sqlite3.connect(DB)
cur = con.cursor()
mids = [r[0] for r in cur.execute("select material_id from study_material where title like 'B1卷%' "
                                  "or title like 'B4卷%' or title like 'B5卷%'")]
codes = [r[0] for r in cur.execute("select paper_code from study_material where (title like 'B1卷%' "
                                   "or title like 'B4卷%' or title like 'B5卷%') and paper_code is not null")]
for x in mids:
    cur.execute("delete from material_file where material_id=?", (x,))
    cur.execute("delete from study_material where material_id=?", (x,))
for c in codes:
    for (p,) in list(cur.execute("select paper_id from exam_paper where paper_code=?", (c,))):
        qids = [q[0] for q in cur.execute("select question_id from paper_question_relation where paper_id=?", (p,))]
        cur.execute("delete from paper_question_relation where paper_id=?", (p,))
        for q in qids:
            cur.execute("delete from question_knowledge where question_id=?", (q,))
            cur.execute("delete from question_bank where question_id=?", (q,))
        cur.execute("delete from exam_paper where paper_id=?", (p,))
con.commit()
left = cur.execute("select count(*) from study_material where title like 'B1卷%' or title like 'B4卷%' "
                   "or title like 'B5卷%'").fetchone()[0]
con.close()
check("C1", "测试数据已清理", left == 0, f"残留={left}")

ok = sum(res)
print(f"\n合计 {ok}/{len(res)} 通过")
sys.exit(0 if ok == len(res) else 1)
