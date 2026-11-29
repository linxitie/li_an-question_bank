# -*- coding: utf-8 -*-
"""T70 验收：老师端「解析试卷建卷」三步走（选题本+答案 → 逐题确认补答案 → 建卷可考）。"""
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
TMP = ROOT / "_run/shots-up/t70"
TMP.mkdir(parents=True, exist_ok=True)
STAMP = time.strftime("%H%M%S")
res = []


def check(tag, desc, ok, note=""):
    res.append(ok)
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


def make_docs():
    q = TMP / f"题本T70_{STAMP}.docx"
    a = TMP / f"答案T70_{STAMP}.docx"
    d = Document()
    d.add_paragraph("一、单项选择题")
    for i in range(1, 4):
        d.add_paragraph(f"{i}．T70 第{i}题：以下说法正确的是（　）。")
        d.add_paragraph("A．说法甲    B．说法乙    C．说法丙    D．说法丁")
    d.save(str(q))
    da = Document()
    da.add_paragraph("参考答案")
    da.add_paragraph("1-2 AB")   # 只给前两题，第三题留空 → 验证"缺答案可手填"
    da.save(str(a))
    return q, a


j = requests.post(f"{API}/api/auth/login", data={"username": "ycc5678", "password": "ycc5678"}, timeout=20).json()
st = {"token": j["access_token"], "refreshToken": j.get("refresh_token"), "username": "ycc5678",
      "loginTime": int(time.time() * 1000)}

qdoc, adoc = make_docs()

with sync_playwright() as p:
    b = p.chromium.launch(headless=True, args=["--no-sandbox"])
    ctx = b.new_context(viewport={"width": 1440, "height": 1000})
    pg = ctx.new_page()
    pg.add_init_script("localStorage.setItem('__VTJ_AUTH_STATE__', %s);" % json.dumps(json.dumps(st)))
    pg.goto(f"{BASE}/#/teacher/materials", wait_until="networkidle")
    pg.wait_for_timeout(3000)

    # D79（2026-11-27）入口收敛：工具条上已没有「解析试卷建卷」，改从「＋ 上传资料」弹窗的次要链接进入
    check("U1", "入口收敛：工具栏无「解析试卷建卷」",
          pg.get_by_role("button", name="解析试卷建卷").count() == 0, "")
    pg.get_by_role("button", name="＋ 上传资料").first.click()
    pg.wait_for_selector(".pbu", timeout=20000)
    pg.locator(".pbu-more__link").first.click()
    pg.wait_for_selector(".pp", timeout=20000)
    check("U2", "第 1 步弹窗打开", pg.locator(".pp-step").inner_text().startswith("第 1 步"),
          pg.locator(".pp-step").inner_text())
    pg.screenshot(path=str(SHOT / "09_解析建卷_第1步选文件.png"))

    # 选文件（两个 file input：题本、答案）
    inputs = pg.locator(".pp input[type=file]")
    inputs.nth(0).set_input_files(str(qdoc))
    inputs.nth(1).set_input_files(str(adoc))
    pg.wait_for_timeout(300)
    pg.get_by_role("button", name="开始解析").click()
    pg.wait_for_selector(".pp-item", timeout=40000)
    n_items = pg.locator(".pp-item").count()
    answered = pg.locator(".pp-item").evaluate_all(
        "els => els.filter(e => e.querySelector('input') && e.querySelector('input').value).length")
    check("U3", "第 2 步逐题确认（3 题）", n_items == 3, f"题数={n_items}")
    check("U4", "答案文件回填 2 题、第 3 题缺答案", answered == 2, f"有答案={answered}")
    pg.screenshot(path=str(SHOT / "10_解析建卷_第2步逐题确认.png"))

    # 补第 3 题答案
    last_input = pg.locator(".pp-item input").last
    last_input.fill("C")
    pg.wait_for_timeout(200)

    confirm = pg.get_by_role("button", name="确认建卷（3 题）")
    check("U5", "确认按钮显示题数", confirm.count() == 1, "" if not confirm.count() else "")
    confirm.click()
    pg.wait_for_selector(".pp-done", timeout=60000)
    done_txt = pg.locator(".pp-done").inner_text()
    check("U6", "第 3 步成功提示", "已建卷" in done_txt, done_txt.replace("\n", " ")[:60])
    pg.screenshot(path=str(SHOT / "11_解析建卷_第3步完成.png"))
    ctx.close()
    b.close()

# 后端核对：建出的卷/题/资料
con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
paper = con.execute("select paper_id, paper_code, question_count from exam_paper where paper_code like 'MY-%' order by paper_id desc limit 1").fetchone()
mat = con.execute("select material_id, visibility, owner_id, placement from study_material where paper_code = ? limit 1", (paper[1],)).fetchone() if paper else None
q3 = con.execute("select answer from question_bank where question_content like 'T70 第3题%' order by question_id desc limit 1").fetchone()
con.close()
check("B1", "建出卷且题数=3", bool(paper) and paper[2] == 3, str(paper))
check("B2", "资料私有+归属自己+both", bool(mat) and mat[1] == "private" and mat[2] == 1 and mat[3] == "both", str(mat))
check("B3", "手填的答案已入库（第 3 题=C）", bool(q3) and q3[0] == "C", f"answer={q3[0] if q3 else None}")

# 清理
con = sqlite3.connect(DB)
cur = con.cursor()
# ⚠️ 2026-11-27 事故：原逻辑「清理所有 MY- 卷」把用户真实卷（MY-20261126-159）也删了。
# 清理只允许动本次测试造的数据：本脚本题本固定前缀 `题本T70_`，按它的 paper_code 精确清理。
if paper:
    qids = [r[0] for r in cur.execute("select question_id from paper_question_relation where paper_id=?", (paper[0],))]
    cur.execute("delete from paper_question_relation where paper_id=?", (paper[0],))
    for qid in qids:
        cur.execute("delete from question_knowledge where question_id=?", (qid,))
        cur.execute("delete from question_bank where question_id=?", (qid,))
    cur.execute("delete from exam_paper where paper_id=?", (paper[0],))
for _m in [r[0] for r in cur.execute("select material_id from study_material where title like '题本T70_%'")]:
    cur.execute('delete from material_publish where material_id=?', (_m,))
    cur.execute('delete from material_file where material_id=?', (_m,))
    cur.execute('delete from study_material where material_id=?', (_m,))
if mat:
    cur.execute('delete from material_publish where material_id=?', (mat[0],))
    cur.execute('delete from material_file where material_id=?', (mat[0],))
    cur.execute('delete from study_material where material_id=?', (mat[0],))
cur.execute("delete from material_parse_job where file_name like '题本T70_%'")
con.commit()
left = cur.execute("select count(*) from study_material where title like '题本T70_%'").fetchone()[0]
tot = cur.execute("select count(*) from study_material").fetchone()[0]
con.close()
check("C1", "本次测试数据已清理（只清 题本T70_ 前缀）", left == 0, f"残留={left}；资料总数 {tot}")

ok = sum(1 for x in res if x)
print(f"\n合计 {ok}/{len(res)} 通过")
sys.exit(0 if ok == len(res) else 1)
