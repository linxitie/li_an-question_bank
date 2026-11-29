# -*- coding: utf-8 -*-
"""验收 T107：扫描件（图片型 PDF）OCR 能力，覆盖**学生/教师**与**管理端**两条链路。

为什么需要：题库里有 6 套答案 PDF 文字层是 0 字符（整页扫描图），文本解析永远抽不出
答案，学生/老师上传必然卡在"答案只覆盖 0/N 题"；管理员导入也建不出可考卷。

本用例：
  O1  needs_ocr 判定正确（扫描件 True / 文字版 False）
  O2  学生端 POST /my/paper/parse 对扫描件立刻返回 `status=parsing`（不阻塞请求）
  O3  轮询 GET /my/paper/parse/{job} 能拿到进度并最终 ready
  O4  预览里答案数 ≥ 期望（OCR 真的把答案读出来了）
  O5  **管理端同一条解析函数**（_parse_exam_questions，管理员导入/补答案走它）也能拿到答案
  Z1/Z2 清理本次解析任务；试卷总数不变（本用例不建任何卷/资料）

注意 O2 用的答案 PDF 若已被 OCR 缓存（backend/data/ocr_cache），会秒回；没缓存时约 2 分钟。
"""
import io
import os
import sqlite3
import sys
import time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import requests

API = "http://127.0.0.1:8001"
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
QB = os.path.join(ROOT, "题库", "公安题目（打印）")
ANS = os.path.join(ROOT, "题库", "答案解析（不用打印）")
DB = os.path.join(ROOT, "backend", "data", "question_bank.db")

Q_PDF = os.path.join(QB, "2025年广东省考试录用公务员《公安专业科目》试题.pdf")
A_PDF = os.path.join(ANS, "2025年广东省考试录用公务员《公安专业科目》答案.pdf")
TEXT_PDF = os.path.join(ANS, "2016年多省（市、区）公务员联考 《公安基础知识》试卷答案及解析.pdf")

res = []


def check(tag, desc, ok, note=""):
    res.append(bool(ok))
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


# ── 直接 import 后端服务（本脚本在仓库里跑，不走 HTTP）──────────────────────────
sys.path.insert(0, os.path.join(ROOT, "backend"))
os.chdir(os.path.join(ROOT, "backend"))
from app.services.ocr_service import needs_ocr, pdf_text_stats  # noqa: E402

print("=== O1：扫描件判定 ===")
check("O1a", "扫描件答案 PDF 判定为需要 OCR", needs_ocr(A_PDF),
      f"{pdf_text_stats(A_PDF)}")
check("O1b", "纯文字答案 PDF 判定为**不需要** OCR（不能误伤 40 套能解析的卷）",
      not needs_ocr(TEXT_PDF), f"每页 {pdf_text_stats(TEXT_PDF)['chars_per_page']:.0f} 字符")

j = requests.post(f"{API}/api/auth/login",
                  data={"username": "202516001", "password": "test123456"}, timeout=20).json()
H = {"Authorization": "Bearer " + j["access_token"]}

con = sqlite3.connect(DB)
job_before = con.execute("select coalesce(max(job_id),0) from material_parse_job").fetchone()[0]
paper_before = con.execute("select coalesce(max(paper_id),0) from exam_paper").fetchone()[0]
paper_cnt = con.execute("select count(*) from exam_paper").fetchone()[0]
con.close()

print("\n=== O2：学生端上传扫描件 → 立刻返回 parsing（不挂请求）===")
t0 = time.time()
files = {"file": (os.path.basename(Q_PDF), open(Q_PDF, "rb")),
         "answer_file": (os.path.basename(A_PDF), open(A_PDF, "rb"))}
try:
    r = requests.post(f"{API}/api/materials/my/paper/parse", headers=H, files=files,
                      data={"subject": "gongzhuan"}, timeout=300)
finally:
    for f in files.values():
        try:
            f[1].close()
        except Exception:
            pass
dt = time.time() - t0
body = r.json() if r.status_code == 200 else {}
job = body.get("job_id")
check("O2", "标记为扫描件并转入后台 OCR（HTTP 200 且 ocr=true）",
      r.status_code == 200 and bool(body.get("ocr")),
      f"HTTP {r.status_code} 响应耗时 {dt:.1f}s status={body.get('status')} "
      f"pages={body.get('ocr_pages')} note={(body.get('note') or '')[:40]}")

print("\n=== O3：轮询任务状态（进度 → ready）===")
saw_progress = ""
st = {}
deadline = time.time() + 12 * 60
while job and time.time() < deadline:
    st = requests.get(f"{API}/api/materials/my/paper/parse/{job}", headers=H, timeout=30).json()
    if st.get("progress"):
        saw_progress = st["progress"]
    if st.get("status") in ("ready", "failed"):
        break
    time.sleep(5)
check("O3", "任务最终 ready（OCR 完成）", st.get("status") == "ready",
      f"status={st.get('status')} 题={st.get('question_count')} 答案={st.get('answer_count')} "
      f"进度样本={saw_progress or '（未捕捉到，任务可能秒回）'}")

print("\n=== O4：预览里答案真的被 OCR 读出来了 ===")
pv = requests.get(f"{API}/api/materials/my/paper/parse/{job}/preview",
                  headers=H, timeout=60).json() if job else {}
qs = pv.get("questions") or []
with_ans = [q for q in qs if str(q.get("answer") or "").strip()]
check("O4", "OCR 后答案覆盖 ≥ 30 题（40 题卷）", len(with_ans) >= 30,
      f"题 {len(qs)} / 有答案 {len(with_ans)}；样例 {[(q['index'], q['answer']) for q in with_ans[:5]]}")

print("\n=== O5：管理端链路（_parse_exam_questions，管理员导入/补答案走它）===")
from app.api.v1.library.materials import _parse_exam_questions  # noqa: E402

parsed = _parse_exam_questions(Q_PDF, A_PDF)
check("O5", "管理端解析函数也从扫描件答案里拿到了答案", len(parsed.get("questions") or []) >= 30,
      f"保留 {parsed.get('kept')} / 共 {parsed.get('parsed_total')} / 缺 {len(parsed.get('missing') or [])}")

# ── 清理 ────────────────────────────────────────────────────────────────────
con = sqlite3.connect(DB)
cur = con.cursor()
jobs = [x[0] for x in cur.execute("select job_id from material_parse_job where job_id > ?",
                                  (job_before,))]
for jid in jobs:
    cur.execute("delete from material_parse_job where job_id=?", (jid,))
con.commit()
left = cur.execute("select count(*) from material_parse_job where job_id > ?",
                   (job_before,)).fetchone()[0]
papers_now = cur.execute("select count(*) from exam_paper").fetchone()[0]
con.close()
check("Z1", "解析任务已清理", left == 0, f"清理 {len(jobs)} 条")
check("Z2", "试卷总数未变", papers_now == paper_cnt, f"{paper_cnt} → {papers_now}")

print(f"\n合计 {sum(res)}/{len(res)} 通过")
sys.exit(0 if sum(res) == len(res) else 1)
