# -*- coding: utf-8 -*-
"""T72' 验收：学生端「解析试卷建卷」入口 → 建卷 → 自己的私有卷可考试。"""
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
from playwright.sync_api import sync_playwright

API, BASE = "http://127.0.0.1:8001", "http://127.0.0.1:9527"
ROOT = Path(__file__).resolve().parents[3]
DB = (ROOT / "backend/data/question_bank.db").as_posix()
SHOT = ROOT / "docs/superpowers/specs/assets/exam-dashboard-v1"
TMP = ROOT / "_run/shots-up/t72s"
TMP.mkdir(parents=True, exist_ok=True)
STAMP = time.strftime("%H%M%S")
res = []


def check(tag, desc, ok, note=""):
    res.append(ok)
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


q = TMP / f"学生题本_{STAMP}.docx"
a = TMP / f"学生答案_{STAMP}.docx"
d = Document()
d.add_paragraph("一、单项选择题")
for i in (1, 2):
    d.add_paragraph(f"{i}．学生自测第{i}题（　）。")
    d.add_paragraph("A．甲    B．乙    C．丙    D．丁")
d.save(str(q))
da = Document(); da.add_paragraph("1-2 AB"); da.save(str(a))

j = requests.post(f"{API}/api/auth/login", data={"username": "202516001", "password": "test123456"}, timeout=20).json()
st = {"token": j["access_token"], "refreshToken": j.get("refresh_token"), "username": "202516001",
      "loginTime": int(time.time() * 1000)}

with sync_playwright() as p:
    b = p.chromium.launch(headless=True, args=["--no-sandbox"])
    ctx = b.new_context(viewport={"width": 1440, "height": 1000})
    pg = ctx.new_page()
    pg.add_init_script("localStorage.setItem('__VTJ_AUTH_STATE__', %s);" % json.dumps(json.dumps(st)))
    pg.goto(f"{BASE}/#/materials/gongzhuan", wait_until="networkidle")
    pg.wait_for_timeout(3000)

    # D79（2026-11-27）入口收敛：工具条上已没有「解析试卷建卷」，改从「＋ 上传资料」弹窗的次要链接进入
    check("U1", "入口收敛：工具条无「解析试卷建卷」",
          pg.get_by_role("button", name="解析试卷建卷").count() == 0, "")
    pg.get_by_role("button", name="＋ 上传资料").first.click()
    pg.wait_for_selector(".pbu", timeout=20000)
    pg.locator(".pbu-more__link").first.click()
    pg.wait_for_selector(".pp", timeout=20000)
    check("U2", "弹窗第 1 步打开", pg.locator(".pp-step").inner_text().startswith("第 1 步"), "")
    pg.screenshot(path=str(SHOT / "12_学生_解析建卷_入口.png"))

    inputs = pg.locator(".pp input[type=file]")
    inputs.nth(0).set_input_files(str(q))
    inputs.nth(1).set_input_files(str(a))
    pg.get_by_role("button", name="开始解析").click()
    pg.wait_for_selector(".pp-item", timeout=40000)
    check("U3", "解析出 2 题", pg.locator(".pp-item").count() == 2, f"题数={pg.locator('.pp-item').count()}")

    pg.get_by_role("button", name="确认建卷（2 题）").click()
    pg.wait_for_selector(".pp-done", timeout=60000)
    check("U4", "建卷成功提示", "已建卷" in pg.locator(".pp-done").inner_text(),
          pg.locator(".pp-done").inner_text().replace("\n", " ")[:60])
    pg.screenshot(path=str(SHOT / "13_学生_解析建卷_完成.png"))
    pg.get_by_role("button", name="知道了").click()
    pg.wait_for_timeout(2500)
    body = pg.locator(".mp-private").inner_text() if pg.locator(".mp-private").count() else ""
    check("U5", "新建卷出现在「我的专属资料」", "学生题本" in body or "学生自测" in body, body[:60].replace("\n", " "))
    ctx.close()
    b.close()

# 后端核对：卷/资料归属学生
con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
paper = con.execute("select paper_id, paper_code, question_count from exam_paper where paper_code like 'MY-%' order by paper_id desc limit 1").fetchone()
mat = con.execute("select material_id, visibility, owner_id from study_material where paper_code=? limit 1", (paper[1],)).fetchone() if paper else None
con.close()
check("B1", "建出学生自己的卷（2 题）", bool(paper) and paper[2] == 2, str(paper))
check("B2", "资料归属学生本人且私有", bool(mat) and mat[1] == "private" and mat[2] == 3, str(mat))

# 学生能开考
tok = st["token"]
h = {"Authorization": f"Bearer {tok}"}
ss = requests.get(f"{API}/api/exams/{paper[0]}/session", headers=h, timeout=20).json() if paper else {}
check("B3", "学生可开考（can_enter + 有题）", ss.get("can_enter") is True and (ss.get("question_count") or 0) == 2,
      f"status={ss.get('status')} can_enter={ss.get('can_enter')} q={ss.get('question_count')} reason={ss.get('reason')}")

# 清理
# ⚠️ 2026-11-27 事故：这里原来用 `paper_code like 'MY-%'` 全量删，把用户自己上传的真实卷
# （material 159 / MY-20261126-159 / 97 题）也删了。清理必须只针对**本次测试造的数据**：
# 本脚本的题本文件名固定前缀 `学生题本_`，因此按"该任务的卷号"精确清理。
con = sqlite3.connect(DB)
cur = con.cursor()
codes = [r[0] for r in cur.execute(
    "select distinct paper_code from study_material where title like '学生题本_%' and paper_code is not null")]
for code in codes:
    for (pid,) in list(cur.execute("select paper_id from exam_paper where paper_code=?", (code,))):
        qids = [r[0] for r in cur.execute("select question_id from paper_question_relation where paper_id=?", (pid,))]
        cur.execute("delete from paper_question_relation where paper_id=?", (pid,))
        for qid in qids:
            cur.execute("delete from question_knowledge where question_id=?", (qid,))
            cur.execute("delete from question_bank where question_id=?", (qid,))
        cur.execute("delete from exam_paper where paper_id=?", (pid,))
for mid in [r[0] for r in cur.execute("select material_id from study_material where title like '学生题本_%'")]:
    cur.execute("delete from material_publish where material_id=?", (mid,))
    cur.execute("delete from material_file where material_id=?", (mid,))
    cur.execute("delete from study_material where material_id=?", (mid,))
cur.execute("delete from material_parse_job where file_name like '学生题本_%'")
con.commit()
left = cur.execute("select count(*) from study_material where title like '学生题本_%'").fetchone()[0]
tot = cur.execute("select count(*) from study_material").fetchone()[0]
con.close()
check("C1", "本次测试数据已清理（只清 学生题本_ 前缀）", left == 0, f"残留={left}；资料总数 {tot}")

ok = sum(1 for x in res if x)
print(f"\n合计 {ok}/{len(res)} 通过")
sys.exit(0 if ok == len(res) else 1)
