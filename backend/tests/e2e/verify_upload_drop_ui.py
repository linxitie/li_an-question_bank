# -*- coding: utf-8 -*-
"""D84-B 界面验证：答案只覆盖一部分时，上传弹窗要**明确拦下**并说清缺哪几题。

背景：B 之前这里是"传上去、静默丢题、琥珀色提示"；B 之后改为 400 拒绝，
提示里给出缺失题号与"改传资料试卷"的出口。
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
SHOT = ROOT / "docs/superpowers/specs/assets/d84-v1"
TMP = ROOT / "_run/_tmp_d84ui"
SHOT.mkdir(parents=True, exist_ok=True)
TMP.mkdir(parents=True, exist_ok=True)
STAMP = time.strftime("%H%M%S")
res = []


def check(tag, desc, ok, note=""):
    res.append(bool(ok))
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


def count_materials():
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    n = con.execute("select count(*) from study_material").fetchone()[0]
    con.close()
    return n


Q = TMP / f"BUI卷{STAMP}.docx"
A = TMP / f"BUI卷{STAMP}_答案2题.docx"
d = Document()
d.add_paragraph("一、单项选择题")
for i in range(1, 4):
    d.add_paragraph(f"{i}．BUI第{i}题（　）。")
    d.add_paragraph("A．一    B．二    C．三    D．四")
d.save(str(Q))
da = Document()
da.add_paragraph("1-2 AB")     # 只给 1、2 题答案
da.save(str(A))

j = requests.post(f"{API}/api/auth/login", data={"username": "202516001", "password": "test123456"}, timeout=20).json()
st = {"token": j["access_token"], "refreshToken": j.get("refresh_token"), "username": "202516001",
      "loginTime": int(time.time() * 1000)}
before = count_materials()

with sync_playwright() as p:
    br = p.chromium.launch(headless=True, args=["--no-sandbox"])
    pg = br.new_context(viewport={"width": 1440, "height": 1000}).new_page()
    pg.add_init_script("localStorage.setItem('__VTJ_AUTH_STATE__', %s);" % json.dumps(json.dumps(st)))
    pg.goto(f"{BASE}/#/materials/gongzhuan", wait_until="networkidle")
    pg.wait_for_timeout(3000)

    pg.get_by_role("button", name="＋ 上传资料").first.click()
    pg.wait_for_selector(".pbu", timeout=15000)
    pg.get_by_role("button", name="试卷", exact=True).first.click()
    pg.wait_for_timeout(200)
    pg.get_by_role("button", name="考试试卷").first.click()
    pg.wait_for_timeout(200)
    pg.set_input_files(".pbu input[type=file][multiple]", [str(Q)])
    pg.locator(".pbu-answer input[type=file]").set_input_files(str(A))
    pg.wait_for_timeout(300)
    pg.get_by_role("button", name="开始上传").first.click()

    fail_txt = ""
    for _ in range(40):
        pg.wait_for_timeout(700)
        if pg.locator(".pbu-rowitem.is-failed").count():
            fail_txt = pg.locator(".pbu-rowitem.is-failed").first.inner_text()
            break
    check("U1", "上传被拦下（结果行标失败）", bool(fail_txt), fail_txt.replace("\n", " | ")[:100])
    check("U2", "提示里说清 2/3 覆盖与缺第 3 题", "2/3" in fail_txt and "第 3" in fail_txt, fail_txt[-80:])
    check("U3", "提示给出「资料试卷」出口", "资料试卷" in fail_txt, fail_txt[-40:])
    pg.screenshot(path=str(SHOT / "03_上传被拦下.png"))
    br.close()

check("U4", "被拦时库里没有新增资料", count_materials() == before, f"{before} -> {count_materials()}")

con = sqlite3.connect(DB)
cur = con.cursor()
for (x,) in list(cur.execute("select material_id from study_material where title like 'BUI卷%'")):
    cur.execute("delete from material_file where material_id=?", (x,))
    cur.execute("delete from study_material where material_id=?", (x,))
for (p,) in list(cur.execute("select paper_id from exam_paper where paper_name like 'BUI卷%'")):
    qs = [r[0] for r in cur.execute("select question_id from paper_question_relation where paper_id=?", (p,))]
    cur.execute("delete from paper_question_relation where paper_id=?", (p,))
    for q in qs:
        cur.execute("delete from question_bank where question_id=?", (q,))
    cur.execute("delete from exam_paper where paper_id=?", (p,))
con.commit()
left = cur.execute("select count(*) from study_material where title like 'BUI卷%'").fetchone()[0]
con.close()
check("C1", "测试数据已清理", left == 0, f"残留={left}")

ok = sum(res)
print(f"\n合计 {ok}/{len(res)} 通过 · 截图 {SHOT}")
sys.exit(0 if ok == len(res) else 1)
