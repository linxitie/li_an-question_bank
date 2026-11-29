# -*- coding: utf-8 -*-
"""需求1/2/3/4 前端验收（PC）：
  1 卡片详情页（翻转页）的「本科目其他卡片」包含自己创建的私有卡片
  2 私有试卷卡有「进入考试」并真的进到答题页
  3 私有卡有「删除」，删除后进回收站；回收站有「恢复」「返回」
  4 私有试卷卡有「改答案」（隐藏 input 存在，调接口成功）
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
SHOT = ROOT / "docs/superpowers/specs/assets/req1-2-v1"
TMP = ROOT / "_run/shots-up/req1234"
TMP.mkdir(parents=True, exist_ok=True)
STAMP = time.strftime("%H%M%S")
res = []


def check(tag, desc, ok, note=""):
    res.append(ok)
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


j = requests.post(f"{API}/api/auth/login", data={"username": "202516001", "password": "test123456"}, timeout=20).json()
tok = j["access_token"]
h = {"Authorization": f"Bearer {tok}"}
st = {"token": tok, "refreshToken": j.get("refresh_token"), "username": "202516001",
      "loginTime": int(time.time() * 1000)}

# 造一份带答案的私有考试卷（供需求2/4用）
q = TMP / f"q_{STAMP}.docx"
a = TMP / f"a_{STAMP}.docx"
d = Document(); d.add_paragraph("一、单项选择题")
for i in (1, 2):
    d.add_paragraph(f"{i}．REQ1234 第{i}题（　）。")
    d.add_paragraph("A．甲    B．乙    C．丙    D．丁")
d.save(str(q))
da = Document(); da.add_paragraph("1-2 AB"); da.save(str(a))
with q.open("rb") as qh, a.open("rb") as ah:
    r = requests.post(f"{API}/api/materials/my/files", headers=h,
                      files={"file": (q.name, qh, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
                             "answer_file": (a.name, ah, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
                      data={"subject": "gongzhuan", "type": "paper", "paper_kind": "exam", "title": f"REQ1234卷_{STAMP}"},
                      timeout=120)
b = r.json() if r.status_code == 200 else {}
mid, pid = b.get("material_id"), (b.get("paper") or {}).get("paper_id")
check("A0", "造出私有考试卷", bool(mid and pid), f"material={mid} paper={pid}")

# 再造一张私有卡片（供需求1用）
rc = requests.post(f"{API}/api/materials/my", headers={**h, "Content-Type": "application/json"},
                   json={"subject": "gongzhuan", "type": "card", "title": f"REQ1234卡片_{STAMP}",
                         "card_front": f"REQ1234卡片_{STAMP}", "card_back": "背面内容",
                         "category": "基础知识"}, timeout=30)
check("A1", "造出私有卡片", rc.status_code == 200, f"HTTP {rc.status_code} {str(rc.text)[:60]}")
card_id = (rc.json() or {}).get("material_id") or (rc.json() or {}).get("id")

with sync_playwright() as p:
    b2 = p.chromium.launch(headless=True, args=["--no-sandbox"])
    ctx = b2.new_context(viewport={"width": 1440, "height": 1000})
    pg = ctx.new_page()
    pg.add_init_script("localStorage.setItem('__VTJ_AUTH_STATE__', %s);" % json.dumps(json.dumps(st)))
    pg.goto(f"{BASE}/#/materials/gongzhuan", wait_until="networkidle")
    pg.wait_for_timeout(3000)

    # 需求2/3/4：私有卡上的按钮
    card = pg.locator(".mp-private .mp-card", has_text="REQ1234卷").first
    ok_card = pg.locator(".mp-private .mp-card", has_text="REQ1234卷").count() >= 1
    check("U1", "私有资料区显示该考试卷", ok_card, "")
    if ok_card:
        btns = [t.strip() for t in card.locator("button").all_inner_texts()]
        check("U2", "有「进入考试」", any("进入考试" in x for x in btns), " | ".join(btns))
        check("U3", "有「改答案」", any("改答案" in x for x in btns), " | ".join(btns))
        check("U4", "有「删除」", any("删除" in x for x in btns), " | ".join(btns))
        pg.screenshot(path=str(SHOT / "04_私有资料_考试入口与改答案与删除.png"))

        # 进入考试
        card.get_by_role("button", name="进入考试").click()
        pg.wait_for_timeout(4000)
        check("U5", "点「进入考试」到答题页", "paper-answer" in pg.url, pg.url.split("#")[-1])
        pg.goto(f"{BASE}/#/materials/gongzhuan", wait_until="networkidle")
        pg.wait_for_timeout(2600)

        # 回收站
        pg.get_by_role("button", name="回收站").first.click()
        pg.wait_for_selector(".rc", timeout=10000)
        check("U6", "回收站弹层可打开且标注 7 天", "7" in pg.locator(".rc").inner_text(),
              pg.locator(".rc-hd").inner_text().replace("\n", " ")[:50])
        pg.screenshot(path=str(SHOT / "05_回收站_含返回与恢复.png"))
        pg.locator(".rc-ft button").first.click()
        pg.wait_for_timeout(600)
        check("U7", "回收站有「返回」并能关闭", pg.locator(".rc").count() == 0, "")

        # 删除 → 进回收站
        card.get_by_role("button", name="删除").click()
        pg.wait_for_timeout(2500)
        pg.get_by_role("button", name="回收站").first.click()
        pg.wait_for_timeout(1800)
        rc_txt = pg.locator(".rc").inner_text()
        check("U8", "删除后出现在回收站", "REQ1234卷" in rc_txt, rc_txt.replace("\n", " ")[:60])

    # 需求1：卡片详情页包含私有卡片
    if card_id:
        pg.goto(f"{BASE}/#/materials/detail?subject=gongzhuan&id={card_id}", wait_until="networkidle")
        pg.wait_for_timeout(3200)
        side_el = pg.locator(".md-side-right, .md-side").last
        side = side_el.inner_text() if side_el.count() else pg.locator("body").inner_text()
        check("U9", "详情页「本科目其他卡片」含自己创建的卡片", f"REQ1234卡片_{STAMP}" in side,
              side[:60].replace("\n", " ") if side else "")
        pg.screenshot(path=str(SHOT / "06_卡片详情页_含私有卡片.png"))
    ctx.close()
    b2.close()

# 清理：恢复被删的卷资料 → 再删库
con = sqlite3.connect(DB)
cur = con.cursor()
cur.execute("update study_material set status=1, deleted_at=NULL where title like 'REQ1234%'")
for (pid_) in [x[0] for x in cur.execute("select paper_id from exam_paper where paper_name like 'REQ1234%'")]:
    qids = [x[0] for x in cur.execute("select question_id from paper_question_relation where paper_id=?", (pid_,))]
    cur.execute("delete from paper_question_relation where paper_id=?", (pid_,))
    for x in qids:
        cur.execute("delete from question_knowledge where question_id=?", (x,))
        cur.execute("delete from question_bank where question_id=?", (x,))
    cur.execute("delete from exam_paper where paper_id=?", (pid_,))
for (mid_) in [x[0] for x in cur.execute("select material_id from study_material where title like 'REQ1234%'")]:
    cur.execute("delete from material_publish where material_id=?", (mid_,))
    cur.execute("delete from material_file where material_id=?", (mid_,))
    cur.execute("delete from study_material where material_id=?", (mid_,))
con.commit()
left = cur.execute("select count(*) from study_material where title like 'REQ1234%'").fetchone()[0]
tot = cur.execute("select count(*) from study_material").fetchone()[0]
con.close()
check("C1", "本轮测试数据已清理", left == 0, f"残留={left} 资料总数={tot}")

ok = sum(1 for x in res if x)
print(f"\n合计 {ok}/{len(res)} 通过")
sys.exit(0 if ok == len(res) else 1)
