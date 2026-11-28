# -*- coding: utf-8 -*-
"""验收需求 2：解析试卷建卷支持 docx / pdf **双格式**（原来传 PDF 答案必失败）。

背景（2026-11-27 用户报障）：
  题本 docx + 答案 pdf 上传，提示「解析失败：文件可能已损坏或不是 docx」。
  根因：`my_paper_parse` 把上传文件**硬编码存成 questions.docx / answers.docx**，
  而 `extract_lines_any` 按扩展名选解析器 → PDF 被当 docx 解析 → 抛异常 → 兜底文案。
  修法：按真实扩展名落临时文件。

本用例跑三种组合，断言都能解析出题目（且有答案/选项统计）：
  P1 docx 题本 + pdf 答案   ← 用户报障的那种
  P2 pdf  题本 + pdf 答案   ← 纯 PDF 链路
  P3 docx 题本（不传答案）   ← 纯 docx 链路不能回归

跑完把产生的解析草稿（MaterialParseJob + 草稿行）删掉，不留数据。
"""
import io
import os
import sqlite3
import sys
import time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import requests

API = "http://127.0.0.1:8001"
# 本脚本位于 backend/tests/e2e/ → parents[3] 是仓库根
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
QB = os.path.join(ROOT, "题库", "公安题目（打印）")
ANS = os.path.join(ROOT, "题库", "答案解析（不用打印）")
DB = os.path.join(ROOT, "backend", "data", "question_bank.db")

DOCX = os.path.join(QB, "2017年多省联考《公安专业科目》考试.docx")
PDF_ANS = os.path.join(ANS, "2017年多省联考《公安专业科目》考试参考答案及解析.pdf")
PDF_Q = os.path.join(QB, "2022年公安院校人民警察招录考试试题.pdf")
# 这份 pdf 答案的结论句是可解析的（整段答案表/解析体），用来证明"PDF 答案能真的回填到题上"
DOCX2 = os.path.join(QB, "2016年多省（市、区）公务员联考 《公安基础知识》试卷.docx")
PDF_ANS2 = os.path.join(ANS, "2016年多省（市、区）公务员联考 《公安基础知识》试卷答案及解析.pdf")

res = []


def check(tag, desc, ok, note=""):
    res.append(bool(ok))
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


for p in (DOCX, PDF_ANS, PDF_Q):
    if not os.path.isfile(p):
        print(f"缺少测试文件：{p}")
        sys.exit(2)

j = requests.post(f"{API}/api/auth/login",
                  data={"username": "202516001", "password": "test123456"}, timeout=20).json()
h = {"Authorization": "Bearer " + j["access_token"]}

con = sqlite3.connect(DB)
before = con.execute("select coalesce(max(job_id),0) from material_parse_job").fetchone()[0]
con.close()


def wait_if_ocr(tag, body):
    """T107（2026-11-27）：扫描件（图片型 PDF）会立刻返回 status=parsing 转后台 OCR。

    本用例 P1/P4 用的是「答案 PDF」，其中 2017 联考那份是**纯扫描件**（文字层 0 字符），
    现在会走 OCR 通道；这里轮询到 ready，再把统计口径换成 preview 里的 stats。
    """
    if not (body.get("ocr") or body.get("status") == "parsing"):
        return body
    jid = body.get("job_id")
    print(f"     （{tag} 命中扫描件 OCR：job {jid}，{body.get('ocr_pages')} 页，开始轮询）")
    deadline = time.time() + 12 * 60
    st = {}
    while time.time() < deadline:
        st = requests.get(f"{API}/api/materials/my/paper/parse/{jid}", headers=h, timeout=60).json()
        if st.get("status") in ("ready", "failed"):
            break
        time.sleep(5)
    pv = requests.get(f"{API}/api/materials/my/paper/parse/{jid}/preview",
                      headers=h, timeout=120).json() if st.get("status") == "ready" else {}
    stats = dict(pv.get("stats") or {})
    stats["questions"] = len(pv.get("questions") or [])
    return {"ok": True, "job_id": jid, "status": st.get("status"),
            "stats": stats, "ocr": True, "error": st.get("error")}


def run_parse(tag, q_path, a_path, want_min):
    files = {"file": (os.path.basename(q_path), open(q_path, "rb"))}
    if a_path:
        files["answer_file"] = (os.path.basename(a_path), open(a_path, "rb"))
    data = {"subject": "gongzhuan"}
    try:
        r = requests.post(f"{API}/api/materials/my/paper/parse", headers=h,
                          files=files, data=data, timeout=180)
    finally:
        for f in files.values():
            try:
                f[1].close()
            except Exception:
                pass
    ok = r.status_code == 200
    body = r.json() if ok else {}
    if ok:
        body = wait_if_ocr(tag, body)
    n = (body.get("stats") or {}).get("questions")
    ans = (body.get("stats") or {}).get("answer_count")
    check(tag, f"解析成功（期望 ≥{want_min} 题）",
          ok and isinstance(n, int) and n >= want_min,
          f"HTTP {r.status_code} 题数={n} 有答案={ans}"
          + ("（OCR 通道）" if body.get("ocr") else "")
          + ("" if ok else f" 错误={str(body.get('detail') or r.text)[:90]}"))
    return body


print("=== P1：docx 题本 + pdf 答案（用户报障的组合：2017 联考）===")
b1 = run_parse("P1", DOCX, PDF_ANS, 90)
# 这份答案 PDF 是图片型/无结论句，抽不出答案是它自身的问题（见 T107 OCR），
# 但**解析本身必须成功、且题数正常** —— 这正是本次修的 bug（原来直接 400）。
print(f"     （注：该 PDF 抽出答案 {((b1.get('stats') or {}).get('answer_count'))} 条，"
      f"属该文件自身问题，不影响「能上传」）")

print("\n=== P2：pdf 题本（纯 PDF 链路：题本是 PDF）===")
run_parse("P2", PDF_Q, None, 50)

print("\n=== P3：docx 题本，不传答案（纯 docx 不能回归）===")
run_parse("P3", DOCX, None, 90)

print("\n=== P4：docx 题本 + pdf 答案，且该 PDF 答案可解析（2016 联考）===")
print("     用来证明「PDF 答案真的能回填到题上」，不只是「不报错」")
b4 = run_parse("P4a", DOCX2, PDF_ANS2, 90)
st4 = b4.get("stats") or {}
check("P4b", "PDF 答案确实回填到题上（有答案数 > 0）",
      int(st4.get("answer_count") or 0) > 0,
      f"题数={st4.get('questions')} 有答案={st4.get('answer_count')}")

# ---- 清理本次产生的解析任务 ----
con = sqlite3.connect(DB)
cur = con.cursor()
jobs = [r[0] for r in cur.execute("select job_id from material_parse_job where job_id > ?", (before,))]
for jid in jobs:
    cur.execute("delete from material_parse_job where job_id=?", (jid,))
con.commit()
left = cur.execute("select count(*) from material_parse_job where job_id > ?", (before,)).fetchone()[0]
total = cur.execute("select count(*) from material_parse_job").fetchone()[0]
con.close()
check("C1", "解析任务已清理", left == 0, f"清理 {len(jobs)} 条；表内现有 {total} 条")

print(f"\n合计 {sum(res)}/{len(res)} 通过")
sys.exit(0 if sum(res) == len(res) else 1)
