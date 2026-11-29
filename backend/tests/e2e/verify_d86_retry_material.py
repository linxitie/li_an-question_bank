# -*- coding: utf-8 -*-
"""Task 5（D86）验收：被「答案覆盖率」拦下时，点「改传为资料试卷」一键完成。

K1 上传 3 题题本 + 只写 2 题答案 → 被拦（失败行）
K2 失败行出现「改传为资料试卷」按钮
K3 点它 → 该行变成功、弹窗不报错
K4 库里新增的是「资料试卷」（paper=None，不建卷）
K5 清理并回到 152 条资料 / 12 套卷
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
TMP = ROOT / "_run/_tmp_d86"
TMP.mkdir(parents=True, exist_ok=True)
SHOT = ROOT / "docs/superpowers/specs/assets/d86-v1"
SHOT.mkdir(parents=True, exist_ok=True)
STAMP = time.strftime("%H%M%S")
TITLE = f"D86卷{STAMP}"
res = []

# 动态基线：不写死「必须回到 152 条资料 / 12 套卷」——那是某个时点的快照，
# 用户随时会自己上传真实资料（实测 2026-11-27 14:34 就有两条真实上传），
# 写死会让 K5 一直假失败。改为开跑前记录，跑完只验证「本次没留残留」。
_bcon = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
MATS_BEFORE = _bcon.execute("select count(*) from study_material").fetchone()[0]
PAPERS_BEFORE = _bcon.execute("select count(*) from exam_paper").fetchone()[0]
_bcon.close()


def check(tag, desc, ok, note=""):
    res.append(bool(ok))
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


Q = TMP / f"{TITLE}.docx"
A = TMP / f"{TITLE}_答案2题.docx"
d = Document()
d.add_paragraph("一、单项选择题")
for i in range(1, 4):
    d.add_paragraph(f"{i}．D86第{i}题（　）。")
    d.add_paragraph("A．甲    B．乙    C．丙    D．丁")
d.save(str(Q))
da = Document()
da.add_paragraph("1-2 AB")     # 故意只覆盖 2/3
da.save(str(A))

j = requests.post(f"{API}/api/auth/login", data={"username": "202516001", "password": "test123456"}, timeout=20).json()
state = {"token": j["access_token"], "refreshToken": j.get("refresh_token"), "username": "202516001",
         "loginTime": int(time.time() * 1000)}

with sync_playwright() as pw:
    br = pw.chromium.launch(headless=True, args=["--no-sandbox"])
    pg = br.new_context(viewport={"width": 1440, "height": 1000}).new_page()
    pg.add_init_script("localStorage.setItem('__VTJ_AUTH_STATE__', %s);" % json.dumps(json.dumps(state)))
    pg.goto(f"{BASE}/#/materials/gongzhuan", wait_until="networkidle")
    pg.wait_for_timeout(3200)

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

    ok_txt = ""
    for _ in range(60):
        pg.wait_for_timeout(700)
        if pg.locator(".pbu-rowitem.is-ok").count():
            ok_txt = pg.locator(".pbu-rowitem.is-ok").first.inner_text()
            break
    body_txt = pg.locator("body").inner_text()
    check("K1", "软门槛：答案只覆盖 2/3 也收下（成功行）", bool(ok_txt),
          ok_txt.replace("\n", " | ")[:90])
    check("K2", "收下后提示缺题/待补答案", ("2/3" in (ok_txt + body_txt)) or ("待补答案" in body_txt),
          (ok_txt + body_txt)[-90:])
    check("K3", "不再出现「改传为资料试卷」按钮（软门槛无需改传）",
          pg.locator(".pbu-retry-material").count() == 0,
          f"按钮数={pg.locator('.pbu-retry-material').count()}")
    pg.screenshot(path=str(SHOT / "01_软门槛_待补答案.png"))
    br.close()

# 库内核对：软门槛下应是一条「待补答案」的考试卷（有卷号、exam_open=0）
con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
row = con.execute("select m.material_id,m.type,m.paper_code,p.exam_open,p.description "
                  "from study_material m left join exam_paper p on p.paper_code=m.paper_code "
                  "where m.title=? order by m.material_id desc limit 1", (TITLE,)).fetchone()
con.close()
check("K4", "库里是待补答案的考试卷（有卷号、exam_open=0）",
      bool(row) and row[1] == "paper" and bool((row[2] or "").strip()) and int(row[3] or 0) == 0
      and "待补答案" in (row[4] or ""), str(row))

# 清理
con = sqlite3.connect(DB)
cur = con.cursor()
for (mid,) in list(cur.execute("select material_id from study_material where title like 'D86卷%'")):
    codes = [r[0] for r in cur.execute("select paper_code from study_material where material_id=?", (mid,)) if r[0]]
    for c in codes:
        for (p,) in list(cur.execute("select paper_id from exam_paper where paper_code=?", (c,))):
            qids = [q[0] for q in cur.execute("select question_id from paper_question_relation where paper_id=?", (p,))]
            cur.execute("delete from paper_question_relation where paper_id=?", (p,))
            for q in qids:
                cur.execute("delete from question_knowledge where question_id=?", (q,))
                cur.execute("delete from question_bank where question_id=?", (q,))
            cur.execute("delete from paper_answer_draft where paper_id=?", (p,))
            cur.execute("delete from exam_paper where paper_id=?", (p,))
    cur.execute("delete from material_publish where material_id=?", (mid,))
    cur.execute("delete from material_file where material_id=?", (mid,))
    cur.execute("delete from study_material where material_id=?", (mid,))
con.commit()
left = cur.execute("select count(*) from study_material where title like 'D86卷%'").fetchone()[0]
mats = cur.execute("select count(*) from study_material").fetchone()[0]
papers = cur.execute("select count(*) from exam_paper").fetchone()[0]
con.close()
check("K5", "测试数据已清理（本次无残留，总量回到开跑前）",
      left == 0 and mats == MATS_BEFORE and papers == PAPERS_BEFORE,
      f"残留={left} materials={mats}(开跑前 {MATS_BEFORE}) "
      f"paper={papers}(开跑前 {PAPERS_BEFORE})")

ok = sum(res)
print(f"\n合计 {ok}/{len(res)} 通过 · 截图 {SHOT}")
sys.exit(0 if ok == len(res) else 1)
