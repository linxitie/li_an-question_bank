# -*- coding: utf-8 -*-
"""Task 3（D85）界面验证：解析建卷产生的资料，卡片「预览」能读出原件正文。

D85 的价值就是"解析建的卷也有原件可看"，所以必须界面验一次：
  U1 解析建卷后卡片出现
  U2 点「预览」抽屉打开
  U3 抽屉里能看到题本正文（不是"暂无预览内容"）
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
from playwright.sync_api import sync_playwright

API, BASE = "http://127.0.0.1:8001", "http://127.0.0.1:9527"
ROOT = Path(__file__).resolve().parents[3]
DB = (ROOT / "backend/data/question_bank.db").as_posix()
SHOT = ROOT / "docs/superpowers/specs/assets/parse-file-v1"
TMP = ROOT / "_run/_tmp_parse_store"
SHOT.mkdir(parents=True, exist_ok=True)
TMP.mkdir(parents=True, exist_ok=True)
STAMP = time.strftime("%H%M%S")
TITLE = f"PFILE{STAMP}"
res = []

# 动态基线：用户随时会自己建卷，写死「必须回到 12 套卷」会假失败
_bcon = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
PAPERS_BEFORE = _bcon.execute("select count(*) from exam_paper").fetchone()[0]
_bcon.close()


def check(tag, desc, ok, note=""):
    res.append(bool(ok))
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


Q = TMP / f"{TITLE}卷.docx"
d = Document()
d.add_paragraph("一、单项选择题")
for i in range(1, 4):
    d.add_paragraph(f"{i}．{TITLE}解析建卷第{i}题（　）。")
    d.add_paragraph("A．东    B．南    C．西    D．北")
d.save(str(Q))
A = TMP / f"{TITLE}卷_答案.docx"
da = Document()
da.add_paragraph("1-3 ABC")
da.save(str(A))

j = requests.post(f"{API}/api/auth/login", data={"username": "202516001", "password": "test123456"}, timeout=20).json()
h = {"Authorization": "Bearer " + j["access_token"]}
st = {"token": j["access_token"], "refreshToken": j.get("refresh_token"), "username": "202516001",
      "loginTime": int(time.time() * 1000)}

with Q.open("rb") as fq, A.open("rb") as fa:
    r = requests.post(f"{API}/api/materials/my/paper/parse", headers=h,
                      files={"file": (Q.name, fq), "answer_file": (A.name, fa)},
                      data={"subject": "gongzhuan"}, timeout=180)
job = r.json().get("job_id")
c = requests.post(f"{API}/api/materials/my/paper/parse/{job}/confirm", headers=h, json={}, timeout=180).json()
mid = c.get("material_id")
print("material =", mid, "attached =", c.get("file_attached"))

with sync_playwright() as pw:
    br = pw.chromium.launch(headless=True, args=["--no-sandbox"])
    pg = br.new_context(viewport={"width": 1440, "height": 1000}).new_page()
    pg.add_init_script("localStorage.setItem('__VTJ_AUTH_STATE__', %s);" % json.dumps(json.dumps(st)))
    pg.goto(f"{BASE}/#/materials/gongzhuan", wait_until="networkidle")
    pg.wait_for_timeout(3200)
    card = pg.locator(".mp-private .mp-card", has_text=TITLE).first
    check("U1", "解析建的卷出现在「我的专属资料」", card.count() >= 1, TITLE)
    pg.screenshot(path=str(SHOT / "01_解析建卷后的卡片.png"))

    if card.count():
        card.locator("button", has_text="预览").first.click()
        drawer_txt = ""
        for _ in range(20):
            pg.wait_for_timeout(700)
            if pg.locator(".mpd, .material-preview").count():
                break
        pg.wait_for_timeout(2500)
        body = pg.locator("body").inner_text()
        pg.screenshot(path=str(SHOT / "02_预览抽屉能看原件.png"))
        check("U2", "点「预览」打开原件抽屉", "原件" in body or "预览" in body, body.replace("\n", " ")[:60])
        check("U3", "抽屉里能看到题本正文（不是暂无预览内容）",
              f"{TITLE}解析建卷第1题" in body and "暂无预览内容" not in body,
              "找到第1题正文" if f"{TITLE}解析建卷第1题" in body else body.replace("\n", " ")[:80])
    br.close()

# ---- 清理 ----
con = sqlite3.connect(DB)
cur = con.cursor()
row = cur.execute("select paper_code from study_material where material_id=?", (mid,)).fetchone()
cur.execute("delete from material_file where material_id=?", (mid,))
cur.execute("delete from study_material where material_id=?", (mid,))
if row and row[0]:
    for (pid,) in list(cur.execute("select paper_id from exam_paper where paper_code=?", (row[0],))):
        qids = [r[0] for r in cur.execute("select question_id from paper_question_relation where paper_id=?", (pid,))]
        cur.execute("delete from paper_question_relation where paper_id=?", (pid,))
        for q in qids:
            cur.execute("delete from question_knowledge where question_id=?", (q,))
            cur.execute("delete from question_bank where question_id=?", (q,))
        cur.execute("delete from exam_paper where paper_id=?", (pid,))
cur.execute("delete from material_parse_job where file_name like ?", (f"{TITLE}%",))
con.commit()
left = cur.execute("select count(*) from study_material where title like ?", (f"{TITLE}%",)).fetchone()[0]
papers = cur.execute("select count(*) from exam_paper").fetchone()[0]
con.close()
check("C1", "测试数据已清理（本次无残留，卷数回到开跑前）",
      left == 0 and papers == PAPERS_BEFORE,
      f"资料={left} exam_paper={papers}(开跑前 {PAPERS_BEFORE})")

ok = sum(res)
print(f"\n合计 {ok}/{len(res)} 通过 · 截图 {SHOT}")
sys.exit(0 if ok == len(res) else 1)
