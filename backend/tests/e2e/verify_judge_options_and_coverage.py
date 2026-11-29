# -*- coding: utf-8 -*-
"""验收（2026-11-27 用户两条口径）：

  J1/J2  判断题建卷时自动挂 `[A=正确, B=错误]` 双选项 —— 试卷里就是 A/B 双选项选择题
  J3     对照组（全选择题卷）不能被误标
  C1/C2  缺答案的题**不允许建卷**：确认入库必须 400、报文要列出缺号、且**不产生新卷**
  C3     补完答案后可以确认（这一步不真建卷：只验证 400 之后仍有 draft 可改）

跑完删除本次产生的解析任务（material_parse_job），不留数据。
**不建任何资料/试卷**：C1 的 400 发生在任何写库动作之前（见 my_paper_parse_confirm 顶部）。
"""
import io
import os
import sqlite3
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import requests

API = "http://127.0.0.1:8001"
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
QB = os.path.join(ROOT, "题库", "公安题目（打印）")
ANS = os.path.join(ROOT, "题库", "答案解析（不用打印）")
DB = os.path.join(ROOT, "backend", "data", "question_bank.db")

res = []


def check(tag, desc, ok, note=""):
    res.append(bool(ok))
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


j = requests.post(f"{API}/api/auth/login",
                  data={"username": "202516001", "password": "test123456"}, timeout=20).json()
H = {"Authorization": "Bearer " + j["access_token"]}

# 2026-11-28：原来 Z2 写死 exam_paper==15，卷数随正常上传增长后必然红；
# 改成"跑前跑后不变"（这才是这条用例想守的东西：本次解析不该造卷）。
_con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
PAPERS_BEFORE = _con.execute("select count(*) from exam_paper").fetchone()[0]
_con.close()

con = sqlite3.connect(DB)
job_before = con.execute("select coalesce(max(job_id),0) from material_parse_job").fetchone()[0]
paper_before = con.execute("select coalesce(max(paper_id),0) from exam_paper").fetchone()[0]
con.close()


def parse(q_path, a_path):
    files = {"file": (os.path.basename(q_path), open(q_path, "rb"))}
    if a_path:
        files["answer_file"] = (os.path.basename(a_path), open(a_path, "rb"))
    try:
        r = requests.post(f"{API}/api/materials/my/paper/parse", headers=H,
                          files=files, data={"subject": "gongzhuan"}, timeout=300)
    finally:
        for f in files.values():
            try:
                f[1].close()
            except Exception:
                pass
    return r


print("=== J1/J2：判断题自动挂 A=正确 / B=错误（2018 广西南宁辅警卷，卷尾 20 道判断题）===")
r = parse(os.path.join(QB, "2018年广西南宁市公安机关辅警招聘考试.docx"),
          os.path.join(ANS, "2018年广西南宁市公安机关辅警招聘考试答案及解析.pdf"))
body = r.json() if r.status_code == 200 else {}
st = body.get("stats") or {}
filled = int(st.get("judge_options_filled") or 0)
check("J1", "解析成功且补了 20 道判断题的选项", r.status_code == 200 and filled == 20,
      f"HTTP {r.status_code} judge_options_filled={filled} 题数={body.get('question_count')}")

job_id = body.get("job_id")
pv = requests.get(f"{API}/api/materials/my/paper/parse/{job_id}/preview",
                  headers=H, timeout=60).json() if job_id else {}
judge_qs = [q for q in (pv.get("questions") or []) if q.get("judge")]
opts_ok = all(
    [o.get("text") for o in (q.get("options") or [])] == ["正确", "错误"]
    and q.get("answer") in ("A", "B")
    for q in judge_qs) if judge_qs else False
check("J2", "预览里判断题 = 两项「正确/错误」+ 答案 A/B", len(judge_qs) == 20 and opts_ok,
      f"判断题 {len(judge_qs)} 道；样例 {judge_qs[0]['index'] if judge_qs else '-'} "
      f"选项={[o.get('text') for o in (judge_qs[0].get('options') or [])] if judge_qs else '-'} "
      f"答案={judge_qs[0].get('answer') if judge_qs else '-'}")

print("\n=== J3：对照组（2016 多省联考，全选择题）不能被误标 ===")
r3 = parse(os.path.join(QB, "2016年多省（市、区）公务员联考 《公安基础知识》试卷.docx"),
           os.path.join(ANS, "2016年多省（市、区）公务员联考 《公安基础知识》试卷答案及解析.pdf"))
st3 = (r3.json() if r3.status_code == 200 else {}).get("stats") or {}
check("J3", "全选择题卷 judge_options_filled = 0",
      r3.status_code == 200 and int(st3.get("judge_options_filled") or 0) == 0,
      f"HTTP {r3.status_code} judge_options_filled={st3.get('judge_options_filled')} "
      f"题数={(r3.json() if r3.status_code == 200 else {}).get('question_count')}")

print("\n=== C1/C2：缺 1 题答案不允许建卷（2024 国考，第 81 题原文缺答案）===")
r4 = parse(os.path.join(QB, "2024年国考《公安专业科目》真题.pdf"),
           os.path.join(ANS, "2024年国考《公安专业科目》真题解析.pdf"))
b4 = r4.json() if r4.status_code == 200 else {}
job4 = b4.get("job_id")
n4 = b4.get("question_count")
a4 = b4.get("answer_count")
check("C0", "解析出 100 题、99 个答案（差第 81 题）", r4.status_code == 200 and n4 == 100 and a4 == 99,
      f"HTTP {r4.status_code} 题 {n4} 答案 {a4}")

cf = requests.post(f"{API}/api/materials/my/paper/parse/{job4}/confirm", headers=H,
                   json={}, timeout=120) if job4 else None
msg = ""
try:
    msg = str((cf.json() or {}).get("detail") or "")
except Exception:
    msg = (cf.text if cf is not None else "")[:200]
check("C1", "确认入库被拒（400）且报文列出缺号 81",
      cf is not None and cf.status_code == 400 and "81" in msg,
      f"HTTP {cf.status_code if cf is not None else '-'} msg={msg[:110]}")

con = sqlite3.connect(DB)
paper_after = con.execute("select coalesce(max(paper_id),0) from exam_paper").fetchone()[0]
papers_new = con.execute("select count(*) from exam_paper where paper_id > ?", (paper_before,)).fetchone()[0]
con.close()
check("C2", "没有产生任何新卷（本次 0 条）", papers_new == 0,
      f"max(paper_id) {paper_before} -> {paper_after}；新增 {papers_new}")

print("\n=== C3：草稿仍可补答案再确认（PATCH 不被 400 弄死）===")
pr = requests.patch(f"{API}/api/materials/my/paper/parse/{job4}", headers=H,
                    json={"questions": [{"index": 81, "answer": "D"}]}, timeout=60) if job4 else None
ok3 = pr is not None and pr.status_code == 200
pv4 = requests.get(f"{API}/api/materials/my/paper/parse/{job4}/preview", headers=H,
                   timeout=60).json() if job4 else {}
q81 = [q for q in (pv4.get("questions") or []) if int(q.get("index") or 0) == 81]
check("C3", "补上第 81 题答案后草稿可继续（answer=D）",
      ok3 and q81 and q81[0].get("answer") == "D",
      f"HTTP {pr.status_code if pr is not None else '-'} 第81题答案={q81[0].get('answer') if q81 else '-'}")

# ---- 清理本次解析任务 ----
con = sqlite3.connect(DB)
cur = con.cursor()
jobs = [x[0] for x in cur.execute("select job_id from material_parse_job where job_id > ?",
                                  (job_before,))]
for jid in jobs:
    cur.execute("delete from material_parse_job where job_id=?", (jid,))
con.commit()
left = cur.execute("select count(*) from material_parse_job where job_id > ?",
                   (job_before,)).fetchone()[0]
total_jobs = cur.execute("select count(*) from material_parse_job").fetchone()[0]
total_papers = cur.execute("select count(*) from exam_paper").fetchone()[0]
con.close()
check("Z1", "解析任务已清理", left == 0, f"清理 {len(jobs)} 条；表内 {total_jobs} 条")
check("Z2", "试卷总数未变", total_papers == PAPERS_BEFORE,
      f"exam_paper {PAPERS_BEFORE} -> {total_papers} 套")

print(f"\n合计 {sum(res)}/{len(res)} 通过")
sys.exit(0 if sum(res) == len(res) else 1)
