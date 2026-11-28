# -*- coding: utf-8 -*-
"""D84-A 界面验证：卡上「改答案」→ 提示还有 N 题没进卷 → 点「补建」→ 卷补全。

前置：先用接口建一份 3 题全答案的卷（B 允许），再用 SQL 把最后一题删掉，
      模拟"B 之前老数据里已经存在的残卷"。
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
TITLE = f"D84UI卷{STAMP}"
res = []


def check(tag, desc, ok, note=""):
    res.append(bool(ok))
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


Q = TMP / f"{TITLE}.docx"
A = TMP / f"{TITLE}_答案.docx"
d = Document()
d.add_paragraph("一、单项选择题")
for i in range(1, 4):
    d.add_paragraph(f"{i}．D84UI第{i}题（　）。")
    d.add_paragraph("A．甲    B．乙    C．丙    D．丁")
d.save(str(Q))
da = Document()
da.add_paragraph("1-3 ABC")
da.save(str(A))

j = requests.post(f"{API}/api/auth/login", data={"username": "202516001", "password": "test123456"}, timeout=20).json()
h = {"Authorization": "Bearer " + j["access_token"]}
st = {"token": j["access_token"], "refreshToken": j.get("refresh_token"), "username": "202516001",
      "loginTime": int(time.time() * 1000)}

with Q.open("rb") as fq, A.open("rb") as fa:
    up = requests.post(f"{API}/api/materials/my/files", headers=h,
                       files={"file": (Q.name, fq), "answer_file": (A.name, fa)},
                       data={"subject": "gongzhuan", "type": "paper", "paper_kind": "exam",
                             "title": TITLE}, timeout=180)
b = up.json()
mid, code = b.get("material_id"), (b.get("paper") or {}).get("paper_code")
check("P1", "先用接口造一份 3 题全答案的卷", up.status_code == 200 and (b.get("paper") or {}).get("question_count") == 3,
      f"HTTP {up.status_code} 题数={(b.get('paper') or {}).get('question_count')}")

# 人为改成残卷（模拟历史数据）
con = sqlite3.connect(DB)
cur = con.cursor()
pid = cur.execute("select paper_id from exam_paper where paper_code=?", (code,)).fetchone()[0]
qids = [r[0] for r in cur.execute("select question_id from paper_question_relation where paper_id=? "
                                  "order by question_order desc limit 1", (pid,))]
cur.execute("delete from paper_question_relation where paper_id=? and question_id=?", (pid, qids[0]))
cur.execute("delete from question_knowledge where question_id=?", (qids[0],))
cur.execute("delete from question_bank where question_id=?", (qids[0],))
cur.execute("update exam_paper set question_count=2, total_score=2.0 where paper_id=?", (pid,))
con.commit()
con.close()
check("P2", "已把它改成残卷（2 题）", True, f"paper={pid} 去掉 question_id={qids[0]}")

with sync_playwright() as p:
    br = p.chromium.launch(headless=True, args=["--no-sandbox"])
    pg = br.new_context(viewport={"width": 1440, "height": 1000}).new_page()
    pg.add_init_script("localStorage.setItem('__VTJ_AUTH_STATE__', %s);" % json.dumps(json.dumps(st)))
    pg.goto(f"{BASE}/#/materials/gongzhuan", wait_until="networkidle")
    pg.wait_for_timeout(3200)

    card = pg.locator(".mp-private .mp-card", has_text=TITLE).first
    check("U1", "私有卡出现且带「改答案」", card.locator("button", has_text="改答案").count() >= 1, TITLE)

    # 2026-11-28：改答案改为「补答案抽屉」（软门槛 B），不再是直接弹文件选择框。
    card.locator("button", has_text="改答案").first.click()
    pg.wait_for_selector("aside.ad-drawer", timeout=20000)
    pg.wait_for_timeout(700)
    cb = pg.locator("aside.ad-drawer .ad-check input[type=checkbox]")
    check("U2", "抽屉里有「同时把缺的题补建进卷」开关", cb.count() >= 1, f"checkbox={cb.count()}")
    if cb.count():
        cb.first.check()
    pg.set_input_files("aside.ad-drawer input[type=file]", str(A))
    pg.wait_for_timeout(400)
    pg.get_by_role("button", name="上传并写入").first.click()
    res_txt = ""
    for _ in range(45):
        pg.wait_for_timeout(700)
        if pg.locator("aside.ad-drawer .ad-result").count():
            res_txt = pg.locator("aside.ad-drawer .ad-result").first.inner_text()
            break
    check("U3", "点「上传并写入」后抽屉给出结果", bool(res_txt), res_txt.replace("\n", " | ")[:90])
    check("U4", "结果显示缺口清零 / 可开考",
          any(k in res_txt for k in ("清零", "可开考", "还差 0", "✓")), res_txt[:70])
    pg.screenshot(path=str(SHOT / "01_抽屉补建结果.png"))
    br.close()

con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
qc = con.execute("select question_count,total_score from exam_paper where paper_id=?", (pid,)).fetchone()
rel = con.execute("select count(*) from paper_question_relation where paper_id=?", (pid,)).fetchone()[0]
con.close()
check("U5", "界面点完，卷面真的补回 3 题 / 3.0 分", qc == (3, 3.0) and rel == 3, f"{qc} relation={rel}")

# 清理
con = sqlite3.connect(DB)
cur = con.cursor()
for (x,) in list(cur.execute("select material_id from study_material where title like 'D84UI卷%'")):
    cur.execute("delete from material_file where material_id=?", (x,))
    cur.execute("delete from study_material where material_id=?", (x,))
for (c,) in list(cur.execute("select paper_code from exam_paper where paper_code=?", (code,))):
    for (pp,) in list(cur.execute("select paper_id from exam_paper where paper_code=?", (c,))):
        qs = [r[0] for r in cur.execute("select question_id from paper_question_relation where paper_id=?", (pp,))]
        cur.execute("delete from paper_question_relation where paper_id=?", (pp,))
        for q in qs:
            cur.execute("delete from question_knowledge where question_id=?", (q,))
            cur.execute("delete from question_bank where question_id=?", (q,))
        cur.execute("delete from exam_paper where paper_id=?", (pp,))
con.commit()
left = cur.execute("select count(*) from study_material where title like 'D84UI卷%'").fetchone()[0]
con.close()
check("C1", "测试数据已清理", left == 0, f"残留={left}")

ok = sum(res)
print(f"\n合计 {ok}/{len(res)} 通过 · 截图 {SHOT}")
sys.exit(0 if ok == len(res) else 1)
