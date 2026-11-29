# -*- coding: utf-8 -*-
"""界面级验证：三步弹窗第 2 步「删除」现在真的生效（建卷题数 = 界面上剩下的题数）。

修复点：`PaperParseDialog.doConfirm()` 原来把删掉的题只从本地 list 移除，
PATCH 只发保留题的答案、`drop: []` 永远是空数组 → 服务端草稿没删 → confirm 建出全部题。
现在 drop() 会记题号，doConfirm 以 `{index, drop: true}` 一起发出。

步骤：学生 → 资料页 → 「解析试卷建卷」→ 传 3 题题本 + 答案 → 第 2 步删第 2 题
     → 建卷 → 断言弹窗显示 2 题 + 库里该卷只有 2 题。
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
from playwright.sync_api import sync_playwright

API, BASE = "http://127.0.0.1:8001", "http://127.0.0.1:9527"
ROOT = Path(__file__).resolve().parents[3]
DB = (ROOT / "backend/data/question_bank.db").as_posix()
SHOT = ROOT / "docs/superpowers/specs/assets/parse-drop-v1"
TMP = ROOT / "_run/_tmp_parse_drop"
SHOT.mkdir(parents=True, exist_ok=True)
TMP.mkdir(parents=True, exist_ok=True)
STAMP = time.strftime("%H%M%S")
res = []


def check(tag, desc, ok, note=""):
    res.append(bool(ok))
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


Q = TMP / f"DROP{STAMP}.docx"
A = TMP / f"DROP{STAMP}_答案.docx"
d = Document()
d.add_paragraph("一、单项选择题")
for i in range(1, 4):
    d.add_paragraph(f"{i}．删题验证第{i}题（　）。")
    d.add_paragraph("A．子    B．丑    C．寅    D．卯")
d.save(str(Q))
da = Document()
da.add_paragraph("1-3 ABC")
da.save(str(A))

j = requests.post(f"{API}/api/auth/login", data={"username": "202516001", "password": "test123456"}, timeout=20).json()
st = {"token": j["access_token"], "refreshToken": j.get("refresh_token"), "username": "202516001",
      "loginTime": int(time.time() * 1000)}

with sync_playwright() as p:
    br = p.chromium.launch(headless=True, args=["--no-sandbox"])
    ctx = br.new_context(viewport={"width": 1440, "height": 1000})
    pg = ctx.new_page()
    pg.add_init_script("localStorage.setItem('__VTJ_AUTH_STATE__', %s);" % json.dumps(json.dumps(st)))
    pg.goto(f"{BASE}/#/materials/gongzhuan", wait_until="networkidle")
    pg.wait_for_timeout(3000)

    # D79（2026-11-27）：入口收敛，改从「＋ 上传资料」弹窗的次要链接进入三步弹窗
    pg.get_by_role("button", name="＋ 上传资料").first.click()
    pg.wait_for_selector(".pbu", timeout=20000)
    pg.locator(".pbu-more__link").first.click()
    pg.wait_for_selector(".pp", timeout=20000)
    check("U1", "第 1 步弹窗出现（经上传弹窗次要链接进入）", True, "解析试卷建卷")
    pg.set_input_files(".pp input[type=file]>> nth=0", str(Q))
    pg.set_input_files(".pp input[type=file]>> nth=1", str(A))
    pg.wait_for_timeout(400)
    pg.screenshot(path=str(SHOT / "01_选文件.png"))
    pg.locator(".pp-btn--primary").first.click()

    pg.wait_for_selector(".pp-item", timeout=60000)
    pg.wait_for_timeout(600)
    n_before = pg.locator(".pp-item").count()
    check("U2", "第 2 步列出 3 题", n_before == 3, f"条目={n_before}")
    pg.screenshot(path=str(SHOT / "02_逐题确认_3题.png"))

    # 删掉第 2 题
    pg.locator(".pp-item").nth(1).locator(".pp-del").click()
    pg.wait_for_timeout(400)
    n_after = pg.locator(".pp-item").count()
    check("U3", "点「删除」后界面剩 2 题", n_after == 2, f"条目={n_after}")
    pg.screenshot(path=str(SHOT / "03_删掉第2题.png"))

    pg.locator(".pp-btn--primary").first.click()
    pg.wait_for_selector(".pp-done, .pp-ok", timeout=60000)
    pg.wait_for_timeout(800)
    done_txt = pg.locator(".pp").inner_text().replace("\n", " ")
    pg.screenshot(path=str(SHOT / "04_建卷成功.png"))
    check("U4", "弹窗成功态显示 2 题", "2" in done_txt, done_txt[:80])

    # 库里核对：这条卷必须只有 2 题
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    row = con.execute("select paper_id,paper_code,question_count from exam_paper where paper_name like 'DROP%' "
                      "order by paper_id desc limit 1").fetchone()
    cnt = con.execute("select count(*) from paper_question_relation where paper_id=?", (row[0],)).fetchone()[0] if row else 0
    mat = con.execute("select material_id from study_material where paper_code=?", (row[1],)).fetchone() if row else None
    con.close()
    check("U5", "库里该卷只有 2 题（删题真的生效）", cnt == 2, f"paper={row} relation={cnt}")
    ctx.close()
    br.close()

# 清理
con = sqlite3.connect(DB)
cur = con.cursor()
mids = [r[0] for r in cur.execute("select material_id from study_material where title like 'DROP%'")]
codes = [r[0] for r in cur.execute("select paper_code from study_material where title like 'DROP%' and paper_code is not null")]
for mid in mids:
    cur.execute("delete from material_file where material_id=?", (mid,))
    cur.execute("delete from study_material where material_id=?", (mid,))
for code in codes:
    for (pid,) in list(cur.execute("select paper_id from exam_paper where paper_code=?", (code,))):
        qids = [r[0] for r in cur.execute("select question_id from paper_question_relation where paper_id=?", (pid,))]
        cur.execute("delete from paper_question_relation where paper_id=?", (pid,))
        for q in qids:
            cur.execute("delete from question_knowledge where question_id=?", (q,))
            cur.execute("delete from question_bank where question_id=?", (q,))
        cur.execute("delete from exam_paper where paper_id=?", (pid,))
cur.execute("delete from material_parse_job where file_name like 'DROP%'")
con.commit()
left = cur.execute("select count(*) from study_material where title like 'DROP%'").fetchone()[0]
jobs = cur.execute("select count(*) from material_parse_job where file_name like 'DROP%'").fetchone()[0]
con.close()
check("C1", "测试数据已清理", left == 0 and jobs == 0, f"资料残留={left} 任务残留={jobs}")

ok = sum(res)
print(f"\n合计 {ok}/{len(res)} 通过 · 截图 {SHOT}")
sys.exit(0 if ok == len(res) else 1)
