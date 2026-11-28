# -*- coding: utf-8 -*-
"""Task 3（D85）回归：解析建卷要**留下原件**，且重复 confirm 不重复挂。

P1 解析（/my/paper/parse）后 `material_parse_job.stored_path` 非空、文件真在磁盘上
P2 confirm 后资料有 1 条 primary 原件，`file_attached=true`
P3 再 confirm 一次（接口本身幂等）→ 原件仍只有 1 条（不重复挂）
P4 老任务（stored_path 为空）confirm 不报错，只是不挂原件（兼容）
"""
import json
import os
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
MAT_ROOT = ROOT / "backend/storage/material_files"
TMP = ROOT / "_run/_tmp_parse_store"
TMP.mkdir(parents=True, exist_ok=True)
STAMP = time.strftime("%H%M%S")
TITLE = f"STORETEST卷{STAMP}"
res = []

# 动态基线：用户随时会自己建卷，写死「必须回到 12 套卷」会假失败
_bcon = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
PAPERS_BEFORE = _bcon.execute("select count(*) from exam_paper").fetchone()[0]
_bcon.close()


def check(tag, desc, ok, note=""):
    res.append(bool(ok))
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


def login(u, p):
    j = requests.post(f"{API}/api/auth/login", data={"username": u, "password": p}, timeout=20).json()
    return {"Authorization": "Bearer " + j["access_token"]}


Q = TMP / f"{TITLE}.docx"
d = Document()
d.add_paragraph("一、单项选择题")
for i in range(1, 4):
    d.add_paragraph(f"{i}．{TITLE}第{i}题（　）。")
    d.add_paragraph("A．甲    B．乙    C．丙    D．丁")
d.save(str(Q))
A = TMP / f"{TITLE}_答案.docx"
da = Document()
da.add_paragraph("1-3 ABC")
da.save(str(A))

h = login("202516001", "test123456")

with Q.open("rb") as fq, A.open("rb") as fa:
    r = requests.post(f"{API}/api/materials/my/paper/parse", headers=h,
                      files={"file": (Q.name, fq), "answer_file": (A.name, fa)},
                      data={"subject": "gongzhuan"}, timeout=180)
body = r.json()
job_id = body.get("job_id")
check("P0", "解析出 3 题", r.status_code == 200 and body.get("question_count") == 3,
      f"HTTP {r.status_code} 题数={body.get('question_count')}")

con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
row = con.execute("select stored_path,file_sha256,file_size from material_parse_job where job_id=?",
                  (job_id,)).fetchone()
con.close()
stored = (row[0] or "") if row else ""
on_disk = bool(stored) and (MAT_ROOT / stored).is_file()
check("P1", "解析阶段已把题本落盘并记下 stored_path", bool(stored) and on_disk,
      f"stored={stored[:32]}… size={(row[2] if row else None)} 落盘={on_disk}")

c1 = requests.post(f"{API}/api/materials/my/paper/parse/{job_id}/confirm", headers=h, json={}, timeout=180).json()
mid = c1.get("material_id")
check("P2", "confirm 建卷并挂上原件（file_attached=true）", bool(mid) and c1.get("file_attached") is True,
      f"material={mid} 题数={c1.get('question_count')} attached={c1.get('file_attached')}")

con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
files = con.execute("select file_name,role,sha256 from material_file where material_id=?", (mid,)).fetchall()
con.close()
check("P3", "资料有且只有 1 条 primary 原件", len(files) == 1 and files[0][1] == "primary",
      str(files))

c2 = requests.post(f"{API}/api/materials/my/paper/parse/{job_id}/confirm", headers=h, json={}, timeout=120).json()
con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
files2 = con.execute("select count(*) from material_file where material_id=?", (mid,)).fetchone()[0]
con.close()
check("P4", "重复 confirm 幂等（原件仍 1 条、返回已确认）",
      ("已经确认入库" in str(c2.get("note")) or "未重复创建" in str(c2.get("note"))) and files2 == 1,
      f"note={str(c2.get('note'))[:30]} 原件={files2}")

# 老任务兼容：手工清空 stored_path 后再确认一条新任务
# ★ 2026-11-27：这里必须**带上答案文件**——用户口径"缺答案的题不允许建卷"已在
#   confirm 生效，不带答案的草稿会在确认时被 400 拦下（那正是期望行为，见
#   verify_judge_options_and_coverage 的 C1）。本用例要验的是"没有 stored_path 时
#   建卷不报错"这条兼容路径，所以草稿必须是有答案的。
with Q.open("rb") as fq, A.open("rb") as fa:
    r2 = requests.post(f"{API}/api/materials/my/paper/parse", headers=h,
                       files={"file": (Q.name, fq), "answer_file": (A.name, fa)},
                       data={"subject": "gongzhuan"}, timeout=180)
job2 = r2.json().get("job_id")
con = sqlite3.connect(DB)
con.execute("update material_parse_job set stored_path=NULL, file_sha256=NULL, file_size=NULL "
            "where job_id=?", (job2,))
con.commit()
con.close()
c3 = requests.post(f"{API}/api/materials/my/paper/parse/{job2}/confirm", headers=h, json={}, timeout=180)
b3 = c3.json()
check("P5", "老任务（无 stored_path）能正常建卷，不报错",
      c3.status_code == 200 and b3.get("file_attached") is False and b3.get("material_id"),
      f"HTTP {c3.status_code} attached={b3.get('file_attached')} material={b3.get('material_id')}")

# ---- 清理（两套卷 + 资料 + 题目 + 任务） ----
con = sqlite3.connect(DB)
cur = con.cursor()
mids = [x for x in (mid, b3.get("material_id")) if x]
codes = [r[0] for r in cur.execute(
    "select paper_code from study_material where material_id in (%s)" % ",".join("?" * len(mids)), mids)]
for x in mids:
    cur.execute("delete from material_file where material_id=?", (x,))
    cur.execute("delete from study_material where material_id=?", (x,))
for code in codes:
    for (pid,) in list(cur.execute("select paper_id from exam_paper where paper_code=?", (code,))):
        qids = [r[0] for r in cur.execute("select question_id from paper_question_relation where paper_id=?", (pid,))]
        cur.execute("delete from paper_question_relation where paper_id=?", (pid,))
        for q in qids:
            cur.execute("delete from question_knowledge where question_id=?", (q,))
            cur.execute("delete from question_bank where question_id=?", (q,))
        cur.execute("delete from exam_paper where paper_id=?", (pid,))
cur.execute("delete from material_parse_job where file_name like ?", (f"{TITLE}%",))
con.commit()
left = cur.execute("select count(*) from study_material where title like 'STORETEST%'").fetchone()[0]
jobs = cur.execute("select count(*) from material_parse_job where file_name like 'STORETEST%'").fetchone()[0]
papers = cur.execute("select count(*) from exam_paper").fetchone()[0]
# 失败时要能直接看出多出来的是谁（不是自己的残留，还是别人没清完）
extra = [f"{r[0]}:{r[1]}" for r in cur.execute(
    "select paper_id,paper_code from exam_paper where paper_code like 'MY-%' "
    "or paper_code like 'STORETEST%' or paper_code like '%T70%' order by paper_id")]
con.close()
check("C1", "测试数据已清理（本次无残留，卷数回到开跑前）",
      left == 0 and jobs == 0 and papers == PAPERS_BEFORE,
      f"资料={left} 任务={jobs} exam_paper={papers}(开跑前 {PAPERS_BEFORE})"
      + (f" 现存MY卷={extra}" if papers != PAPERS_BEFORE else ""))

ok = sum(res)
print(f"\n合计 {ok}/{len(res)} 通过")
sys.exit(0 if ok == len(res) else 1)
