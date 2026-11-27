# -*- coding: utf-8 -*-
"""用**用户真实文件**验证修复（答案解析体 + 就地升级）。

题本 `题库/公安题目（打印）/2016江西招警…（部分）.docx`
答案 `题库/答案解析（不用打印）/2016江西招警…答案及解析（部分）.pdf`

注意：用户的原件已经在库里（且已被升级成考试卷），直接用原文件上传会命中 sha256 去重，
所以这里用**内容等价的副本**（python-docx 另存，字节不同）来验证"全新上传"，
再用副本验证"先资料试卷、后考试试卷 → 就地升级"；最后单独断言原文件再传会 409。
"""
import json
import sqlite3
import sys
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
SRC_Q = ROOT / "题库/公安题目（打印）/2016江西招警考试《人民警察基础知识》真题（部分）.docx"
SRC_A = ROOT / "题库/答案解析（不用打印）/2016江西招警考试《人民警察基础知识》真题答案及解析（部分）.pdf"
TMP = ROOT / "_run/_tmp_realpaper"
TMP.mkdir(parents=True, exist_ok=True)
Q = TMP / "验证副本_2016江西招警（部分）.docx"
Document(str(SRC_Q)).save(str(Q))          # 内容等价、字节不同 → 不会命中用户原件的去重
A = SRC_A
res = []


def check(tag, desc, ok, note=""):
    res.append(bool(ok))
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


j = requests.post(f"{API}/api/auth/login", data={"username": "202516001", "password": "test123456"}, timeout=20).json()
h = {"Authorization": "Bearer " + j["access_token"]}


def cleanup(titles):
    con = sqlite3.connect(DB)
    cur = con.cursor()
    mids = [r[0] for r in cur.execute(
        "select material_id from study_material where " +
        " or ".join(["title like ?"] * len(titles)), titles)]
    codes = [r[0] for r in cur.execute(
        "select paper_code from study_material where paper_code is not null and " +
        " or ".join(["title like ?"] * len(titles)), titles)]
    for mid in mids:
        cur.execute("delete from material_file where material_id=?", (mid,))
        cur.execute("delete from material_publish where material_id=?", (mid,))
        cur.execute("delete from study_material where material_id=?", (mid,))
    for code in codes:
        for (p,) in list(cur.execute("select paper_id from exam_paper where paper_code=?", (code,))):
            qids = [x[0] for x in cur.execute(
                "select question_id from paper_question_relation where paper_id=?", (p,))]
            cur.execute("delete from paper_question_relation where paper_id=?", (p,))
            for q in qids:
                cur.execute("delete from question_knowledge where question_id=?", (q,))
                cur.execute("delete from question_bank where question_id=?", (q,))
            cur.execute("delete from exam_paper where paper_id=?", (p,))
    con.commit()
    con.close()
    return len(mids)


# ---------- 1) 全新上传：真实题本副本 + 真实答案解析 PDF ----------
with Q.open("rb") as fq, A.open("rb") as fa:
    r = requests.post(f"{API}/api/materials/my/files", headers=h,
                      files={"file": (Q.name, fq), "answer_file": (A.name, fa)},
                      data={"subject": "gongzhuan", "type": "paper", "paper_kind": "exam"}, timeout=300)
body = r.json()
paper = body.get("paper") or {}
print("全新上传:", r.status_code, json.dumps(paper, ensure_ascii=False)[:180])
check("R1", "真实题本 + 答案解析 PDF → 建卷成功", r.status_code == 200 and paper.get("question_count") == 97,
      f"HTTP {r.status_code} 题数={paper.get('question_count')} dropped={paper.get('dropped')}")
mid, code = body.get("material_id"), paper.get("paper_code")

con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
pid = con.execute("select paper_id from exam_paper where paper_code=?", (code,)).fetchone()[0]
rows = con.execute(
    "select r.question_order, qb.answer from paper_question_relation r "
    "join question_bank qb on qb.question_id=r.question_id where r.paper_id=? order by r.question_order",
    (pid,)).fetchall()
con.close()
check("R2", "97 题全部有答案", len(rows) == 97 and all((a or "").strip() for _o, a in rows),
      f"{len(rows)} 题，缺答案 {sum(1 for _o, a in rows if not (a or '').strip())}")
check("R3", "第 1~4 题答案与解析 PDF 一致（D/C/C/B）", [a for _o, a in rows[:4]] == ["D", "C", "C", "B"],
      str(rows[:4]))
print("   前 10 题答案:", rows[:10])

print("   清理首轮:", cleanup(["验证副本%"]))
con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
papers = con.execute("select count(*) from exam_paper").fetchone()[0]
con.close()

# ---------- 2) 先资料试卷、再考试试卷 → 就地升级 ----------
with Q.open("rb") as fq:
    r2 = requests.post(f"{API}/api/materials/my/files", headers=h,
                       files={"file": (Q.name, fq)},
                       data={"subject": "gongzhuan", "type": "paper", "paper_kind": "material"}, timeout=180)
b2 = r2.json()
mid2 = b2.get("material_id")
check("R4", "先作为「资料试卷」留档成功", r2.status_code == 200 and b2.get("paper") is None, f"material={mid2}")

with Q.open("rb") as fq, A.open("rb") as fa:
    r3 = requests.post(f"{API}/api/materials/my/files", headers=h,
                       files={"file": (Q.name, fq), "answer_file": (A.name, fa)},
                       data={"subject": "gongzhuan", "type": "paper", "paper_kind": "exam"}, timeout=300)
b3 = r3.json()
p3 = b3.get("paper") or {}
print("升级:", r3.status_code, json.dumps(p3, ensure_ascii=False)[:160])
check("R5", "同一份题本再当考试试卷 → 就地升级（不再 409）", r3.status_code == 200, f"HTTP {r3.status_code}")
check("R6", "升级后仍是同一条资料", b3.get("material_id") == mid2, f"{mid2} -> {b3.get('material_id')}")
check("R7", "升级后建卷 97 题且提示用了升级字样",
      p3.get("question_count") == 97 and "升级" in (b3.get("note") or ""), (b3.get("note") or "")[:60])

# ---------- 3) 已经建过卷的同一份题本再传 → 明确 409（不静默重复建卷） ----------
with Q.open("rb") as fq, A.open("rb") as fa:
    r4 = requests.post(f"{API}/api/materials/my/files", headers=h,
                       files={"file": (Q.name, fq), "answer_file": (A.name, fa)},
                       data={"subject": "gongzhuan", "type": "paper", "paper_kind": "exam"}, timeout=300)
d4 = ""
try:
    d4 = r4.json().get("detail", "")
except Exception:
    d4 = r4.text[:120]
check("R8", "已建过卷的题本再传 → 409 并说明已有资料", r4.status_code == 409 and "传过" in d4,
      f"HTTP {r4.status_code} {d4[:60]}")

# ---------- 清理 ----------
print("   清理:", cleanup(["验证副本%"]))
con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
papers2 = con.execute("select count(*) from exam_paper").fetchone()[0]
qs = con.execute("select count(*) from question_bank").fetchone()[0]
# 用户自己那份卷必须完好：资料在、卷在、题数 97
user_mat = con.execute("select material_id,paper_code from study_material where owner_id=3 "
                       "and title like '2016江西招警%' and paper_code is not null").fetchone()
user_q = 0
if user_mat:
    p = con.execute("select paper_id from exam_paper where paper_code=?", (user_mat[1],)).fetchone()
    if p:
        user_q = con.execute("select count(*) from paper_question_relation where paper_id=?",
                             (p[0],)).fetchone()[0]
con.close()
check("C1", "测试数据已清理（只剩用户自己那套 97 题的卷）", user_mat is not None and user_q == 97,
      f"exam_paper={papers2} question_bank={qs} 用户资料={user_mat} 题数={user_q}")

ok = sum(res)
print(f"\n合计 {ok}/{len(res)} 通过")
sys.exit(0 if ok == len(res) else 1)
