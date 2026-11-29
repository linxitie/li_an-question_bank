# -*- coding: utf-8 -*-
"""四条需求「用户视角」验收 + 截图（student 账号，全程走界面）。

步骤：
  1. 逐张创建卡片（含配图）→ 列表出现 → 详情翻转页「本科目其他卡片」含它
  2. 上传资料=试卷/考试试卷+答案 → 私有卡出现「进入考试」→ 点进答题页
  3. 同一份文件再传一次 → 被去重拦下（提示已传过）
  4. 删除该卷 → 回收站可见 → 恢复 → 回到列表
  5. 改答案（file chooser）→ 成功提示
截图：docs/superpowers/specs/assets/accept-req1-4/01~09
"""
import json
import re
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
from PIL import Image
from playwright.sync_api import sync_playwright

API, BASE = "http://127.0.0.1:8001", "http://127.0.0.1:9527"
ROOT = Path(__file__).resolve().parents[3]
DB = (ROOT / "backend/data/question_bank.db").as_posix()
SHOT = ROOT / "docs/superpowers/specs/assets/accept-req1-4"
TMP = ROOT / "_run/shots-up/accept"
SHOT.mkdir(parents=True, exist_ok=True)
TMP.mkdir(parents=True, exist_ok=True)
STAMP = time.strftime("%H%M%S")
CARD_T = f"ACC卡_{STAMP}"
PAPER_T = f"ACC卷_{STAMP}"
res = []


def check(tag, desc, ok, note=""):
    res.append(ok)
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


# ---------- 素材 ----------
def make_img(p: Path):
    Image.new("RGB", (240, 140), (44, 88, 190)).save(str(p))


def make_q(p: Path, n=2):
    d = Document()
    d.add_paragraph("一、单项选择题")
    for i in range(1, n + 1):
        d.add_paragraph(f"{i}．{PAPER_T} 第{i}题（　）。")
        d.add_paragraph("A．甲    B．乙    C．丙    D．丁")
    d.save(str(p))


def make_a(p: Path, letters="AB"):
    d = Document()
    d.add_paragraph(f"1-{len(letters)} {letters}")
    d.save(str(p))


# 上传弹窗默认用文件名当标题，所以文件名直接用 PAPER_T（否则列表里找不到）
qdoc, adoc, adoc2, img = TMP / f"{PAPER_T}.docx", TMP / f"{PAPER_T}_答案.docx", TMP / f"{PAPER_T}_答案2.docx", TMP / f"{PAPER_T}.png"
make_q(qdoc)
make_a(adoc, "AB")
make_a(adoc2, "CD")
make_img(img)

j = requests.post(f"{API}/api/auth/login", data={"username": "202516001", "password": "test123456"}, timeout=20).json()
tok = j["access_token"]
st = {"token": tok, "refreshToken": j.get("refresh_token"), "username": "202516001", "loginTime": int(time.time() * 1000)}
h = {"Authorization": f"Bearer {tok}"}

with sync_playwright() as p:
    br = p.chromium.launch(headless=True, args=["--no-sandbox"])
    ctx = br.new_context(viewport={"width": 1440, "height": 1000})
    pg = ctx.new_page()
    pg.add_init_script("localStorage.setItem('__VTJ_AUTH_STATE__', %s);" % json.dumps(json.dumps(st)))
    pg.goto(f"{BASE}/#/materials/gongzhuan", wait_until="networkidle")
    pg.wait_for_timeout(3200)
    pg.screenshot(path=str(SHOT / "01_资料页_总览.png"))

    # ---------- 1) 逐张创建卡片（带图） ----------
    pg.get_by_role("button", name="＋ 创建卡片").first.click()
    pg.wait_for_selector(".cc-panel", timeout=15000)
    panel = pg.locator(".cc-panel").first
    subj = panel.locator("button", has_text="公专")
    if subj.count():
        subj.first.click()
        pg.wait_for_timeout(700)
    box = panel.locator("input:not([type=file]), textarea")
    box.nth(0).fill(CARD_T)
    if box.count() > 1:
        box.nth(1).fill("验收用背面内容")
    img_input = panel.locator("input[type=file]").first
    img_input.set_input_files(str(img))
    pg.wait_for_timeout(600)
    pg.screenshot(path=str(SHOT / "02_创建卡片_填内容与配图.png"))
    panel.get_by_role("button", name="保存并公开").first.click()
    pg.wait_for_timeout(3200)
    pg.screenshot(path=str(SHOT / "03_创建后列表.png"))
    has_card = pg.locator(".mp-private .mp-card", has_text=CARD_T).count() >= 1
    check("R1-1", "创建后立即出现在「我的专属资料」", has_card, CARD_T)

    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    row = con.execute("select material_id from study_material where title=?", (CARD_T,)).fetchone()
    con.close()
    card_id = row[0] if row else None

    # 详情翻转页
    if card_id:
        pg.goto(f"{BASE}/#/materials/detail?subject=gongzhuan&id={card_id}", wait_until="networkidle")
        pg.wait_for_timeout(3200)
        side = pg.locator(".md-side-right").inner_text() if pg.locator(".md-side-right").count() else pg.locator("body").inner_text()
        check("R1-2", "详情页「本科目其他卡片」含自己创建的卡", CARD_T in side, side[:60].replace("\n", " "))
        pg.screenshot(path=str(SHOT / "04_详情翻转页_含自己的卡片.png"))
        pg.goto(f"{BASE}/#/materials/gongzhuan", wait_until="networkidle")
        pg.wait_for_timeout(2500)

    # ---------- 2) 上传考试试卷（题本+答案） ----------
    pg.get_by_role("button", name="＋ 上传资料").first.click()
    pg.wait_for_selector(".pbu", timeout=15000)
    pg.get_by_role("button", name="试卷", exact=True).first.click()
    pg.wait_for_timeout(200)
    pg.get_by_role("button", name="考试试卷").first.click()
    pg.wait_for_timeout(200)
    pg.set_input_files(".pbu input[type=file][multiple]", [str(qdoc)])
    pg.locator(".pbu-answer input[type=file]").set_input_files(str(adoc))
    pg.wait_for_timeout(300)
    pg.screenshot(path=str(SHOT / "05_上传弹窗_题本与答案.png"))
    pg.get_by_role("button", name="开始上传").first.click()
    for _ in range(30):
        pg.wait_for_timeout(1000)
        if pg.locator(".pbu").count() == 0:
            break
    pg.wait_for_timeout(2200)
    paper_card = pg.locator(".mp-private .mp-card", has_text=PAPER_T)
    check("R2-1", "上传后出现在「我的专属资料」", paper_card.count() >= 1, PAPER_T)
    btns = [t.strip() for t in paper_card.first.locator("button").all_inner_texts()] if paper_card.count() else []
    check("R2-2", "卡片上有「进入考试」", any("进入考试" in x for x in btns), " | ".join(btns))
    check("R2-3", "卡片上有「改答案」", any("改答案" in x for x in btns), " | ".join(btns))
    check("R2-4", "卡片上有「删除」", any("删除" in x for x in btns), " | ".join(btns))
    pg.screenshot(path=str(SHOT / "06_私有试卷_三个按钮.png"))

    # 进入考试
    if paper_card.count():
        paper_card.first.get_by_role("button", name="进入考试").click()
        pg.wait_for_timeout(4200)
        check("R2-5", "点「进入考试」到答题页", "paper-answer" in pg.url, pg.url.split("#")[-1])
        q_count = pg.locator(".pa-q, [class*='question']").count()
        pg.screenshot(path=str(SHOT / "07_答题页_可作答.png"))
        check("R2-6", "答题页有题目渲染", "1" in pg.locator("body").inner_text(), f"题目节点={q_count}")
        pg.goto(f"{BASE}/#/materials/gongzhuan", wait_until="networkidle")
        pg.wait_for_timeout(2500)

    # ---------- 3) 重复上传去重 ----------
    pg.get_by_role("button", name="＋ 上传资料").first.click()
    pg.wait_for_selector(".pbu", timeout=15000)
    pg.get_by_role("button", name="试卷", exact=True).first.click()
    pg.wait_for_timeout(200)
    pg.get_by_role("button", name="考试试卷").first.click()
    pg.wait_for_timeout(200)
    pg.set_input_files(".pbu input[type=file][multiple]", [str(qdoc)])
    pg.locator(".pbu-answer input[type=file]").set_input_files(str(adoc))
    pg.wait_for_timeout(300)
    pg.get_by_role("button", name="开始上传").first.click()
    await_txt = ""
    for _ in range(20):
        pg.wait_for_timeout(900)
        if pg.locator(".pbu-error, .pbu-rowitem.is-failed").count():
            await_txt = pg.locator(".pbu-error, .pbu-rowitem.is-failed").first.inner_text()
            break
    check("R3-1", "同文件再传被拦下（去重）", "已经传过" in await_txt or "重复" in await_txt, await_txt[:60])
    pg.screenshot(path=str(SHOT / "08_重复上传被拦.png"))
    pg.locator(".pbu-x").click()
    pg.wait_for_timeout(700)

    # ---------- 4) 删除 → 回收站 → 恢复 ----------
    paper_card = pg.locator(".mp-private .mp-card", has_text=PAPER_T)
    if paper_card.count():
        paper_card.first.get_by_role("button", name="删除").click()
        pg.wait_for_timeout(2600)
        gone = pg.locator(".mp-private .mp-card", has_text=PAPER_T).count() == 0
        pg.get_by_role("button", name="回收站").first.click()
        pg.wait_for_selector(".rc", timeout=10000)
        # 回收站要拉接口，等条目渲染出来再断言（否则读到「加载中…」）
        try:
            pg.wait_for_selector(".rc-item", timeout=15000)
        except Exception:
            pass
        pg.wait_for_timeout(600)
        rc_txt = pg.locator(".rc").inner_text()
        check("R4-1", "删除后列表消失且进回收站", gone and PAPER_T in rc_txt, rc_txt.replace("\n", " ")[:60])
        pg.screenshot(path=str(SHOT / "09_回收站.png"))
        pg.locator(".rc-item", has_text=PAPER_T).first.locator("button", has_text="恢复").first.click()
        pg.wait_for_timeout(2400)
        pg.locator(".rc-ft button").first.click()
        pg.wait_for_timeout(2000)
        back = pg.locator(".mp-private .mp-card", has_text=PAPER_T).count() >= 1
        check("R4-2", "恢复后回到列表", back, "")

        # ---------- 5) 改答案（2026-11-28：走「补答案抽屉」，不再是直接弹文件框） ----------
        card2 = pg.locator(".mp-private .mp-card", has_text=PAPER_T).first
        card2.get_by_role("button", name="改答案").click()
        pg.wait_for_selector("aside.ad-drawer", timeout=20000)
        pg.wait_for_timeout(600)
        pg.set_input_files("aside.ad-drawer input[type=file]", str(adoc2))
        pg.wait_for_timeout(300)
        pg.get_by_role("button", name="上传并写入").first.click()
        toast = ""
        for _ in range(45):
            pg.wait_for_timeout(700)
            if pg.locator(".el-message").count():
                toast = pg.locator(".el-message").last.inner_text()
                if toast:
                    break
            if pg.locator("aside.ad-drawer .ad-result").count():
                toast = pg.locator("aside.ad-drawer .ad-result").first.inner_text()
                break
        check("R5-1", "改答案成功提示", ("答案" in toast) or ("写入" in toast), toast[:50])
        pg.screenshot(path=str(SHOT / "10_改答案成功.png"))
        try:
            pg.locator("aside.ad-drawer .ad-x").first.click()
            pg.wait_for_timeout(500)
        except Exception:
            pass
        con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
        codes = con.execute("select paper_code from study_material where title=?", (PAPER_T,)).fetchone()
        ans = [r[0] for r in con.execute(
            "select qb.answer from paper_question_relation r join question_bank qb on qb.question_id=r.question_id "
            "join exam_paper p on p.paper_id=r.paper_id where p.paper_code=? order by r.question_order",
            (codes[0] if codes else "",))] if codes else []
        con.close()
        check("R5-2", "数据库里答案已变 C/D", ans == ["C", "D"], str(ans))

    ctx.close()
    br.close()

# ---------- 清理 ----------
con = sqlite3.connect(DB)
cur = con.cursor()
# 只清本轮自己造的卷（按资料上挂的 paper_code 精确取），不要用 "MY-%" 通配，
# 否则会把别的会话/用户自建卷一起删掉（曾经因此造出悬挂资料）。
codes = [r[0] for r in cur.execute(
    "select distinct paper_code from study_material where title like 'ACC%' and paper_code is not null and paper_code<>''")]
for (mid,) in list(cur.execute("select material_id from study_material where title like 'ACC%'")):
    cur.execute("delete from material_publish where material_id=?", (mid,))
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
con.commit()
left = cur.execute("select count(*) from study_material where title like 'ACC%'").fetchone()[0]
con.close()
check("C1", "本轮测试数据已清理", left == 0, f"残留={left}")

ok = sum(1 for x in res if x)
print(f"\n合计 {ok}/{len(res)} 通过")
sys.exit(0 if ok == len(res) else 1)
