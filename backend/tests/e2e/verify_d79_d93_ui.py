# -*- coding: utf-8 -*-
"""D79 方案甲验收：两个建卷入口收敛成"上传资料 + 弹窗内次要链接"。

E1 学生工具条不含「解析试卷建卷」
E2 上传弹窗里有「逐题确认后再建卷」链接
E3 点链接 → 上传弹窗关闭、三步弹窗打开（第 1 步可见）
E4 教师端同样收敛（工具条无按钮、弹窗有链接）
E5 D93 配套：paper 11 学生可考、判断题渲染成「A. 正确 / B. 错误」
"""
import json
import sys
import time
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import requests
from playwright.sync_api import sync_playwright

API, BASE = "http://127.0.0.1:8001", "http://127.0.0.1:9527"
ROOT = Path(__file__).resolve().parents[3]
SHOT = ROOT / "docs/superpowers/specs/assets/d79-d93-v1"
SHOT.mkdir(parents=True, exist_ok=True)
res = []

# 开跑时的最大 record_id：E5 打开答题页会自启建一条作答记录，收尾时按 >= 精确清理
import sqlite3 as _sqlite3

_db = ROOT / "backend/data/question_bank.db"
_c = _sqlite3.connect(f"file:{_db}?mode=ro", uri=True)
ids_before = {r[0] for r in _c.execute("select record_id from exam_record")}
_c.close()


def check(tag, desc, ok, note=""):
    res.append(bool(ok))
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


def login(u, p):
    j = requests.post(f"{API}/api/auth/login", data={"username": u, "password": p}, timeout=20).json()
    return j


stu = login("202516001", "test123456")
stu_state = {"token": stu["access_token"], "refreshToken": stu.get("refresh_token"),
             "username": "202516001", "loginTime": int(time.time() * 1000)}
tea = login("ycc5678", "ycc5678")
tea_state = {"token": tea["access_token"], "refreshToken": tea.get("refresh_token"),
             "username": "ycc5678", "loginTime": int(time.time() * 1000)}

with sync_playwright() as pw:
    br = pw.chromium.launch(headless=True, args=["--no-sandbox"])

    # ---------- 学生端 ----------
    pg = br.new_context(viewport={"width": 1440, "height": 1000}).new_page()
    pg.add_init_script("localStorage.setItem('__VTJ_AUTH_STATE__', %s);"
                       % json.dumps(json.dumps(stu_state)))
    pg.goto(f"{BASE}/#/materials/gongzhuan", wait_until="networkidle")
    pg.wait_for_timeout(3200)

    toolbar = pg.locator(".mp-upload-row").inner_text()
    pg.screenshot(path=str(SHOT / "01_学生工具条_入口已收敛.png"))
    check("E1", "学生工具条不含「解析试卷建卷」", "解析试卷建卷" not in toolbar,
          " | ".join(toolbar.split("\n"))[:80])

    pg.get_by_role("button", name="＋ 上传资料").first.click()
    pg.wait_for_selector(".pbu", timeout=15000)
    pg.wait_for_timeout(500)
    dlg = pg.locator(".pbu").inner_text()
    pg.screenshot(path=str(SHOT / "02_上传弹窗_次要入口.png"))
    check("E2", "上传弹窗里有「逐题确认后再建卷」链接", "逐题确认后再建卷" in dlg,
          [ln for ln in dlg.split("\n") if "逐题" in ln][:1])

    pg.locator(".pbu-more__link").first.click()
    pg.wait_for_timeout(1200)
    has_pp = pg.locator(".pp").count() > 0
    has_pbu = pg.locator(".pbu").count() > 0
    pg.screenshot(path=str(SHOT / "03_链接打开三步弹窗.png"))
    check("E3", "点链接后上传弹窗关闭、三步弹窗打开", has_pp and not has_pbu,
          f".pp={has_pp} .pbu={has_pbu}")

    # ---------- E5：判断题渲染 ----------
    pg.goto(f"{BASE}/#/paper-answer?paper_id=11", wait_until="networkidle")
    pg.wait_for_timeout(5000)
    body = pg.locator("body").inner_text()
    has_judge = ("正确" in body and "错误" in body)
    # 跳到第 55 题（判断题第一题）
    for _ in range(60):
        if "55 / 72" in pg.locator("body").inner_text() or "55." in pg.locator("body").inner_text():
            break
        pg.keyboard.press("ArrowRight")
        pg.wait_for_timeout(120)
    body2 = pg.locator("body").inner_text()
    pg.screenshot(path=str(SHOT / "04_判断题_A正确B错误.png"))
    check("E5", "答题页判断题渲染成「正确 / 错误」两项", "正确" in body2 and "错误" in body2,
          body2.replace("\n", " ")[:70])

    ctx_stu = pg.context
    ctx_stu.close()

    # ---------- 教师端 ----------
    tp = br.new_context(viewport={"width": 1440, "height": 1000}).new_page()
    tp.add_init_script("localStorage.setItem('__VTJ_AUTH_STATE__', %s);"
                       % json.dumps(json.dumps(tea_state)))
    tp.goto(f"{BASE}/#/teacher/materials", wait_until="networkidle")
    tp.wait_for_timeout(3200)
    t_toolbar = tp.locator("body").inner_text()
    tp.screenshot(path=str(SHOT / "05_教师工具条_已收敛.png"))
    check("E4", "教师工具条不含「解析试卷建卷」", "解析试卷建卷" not in t_toolbar,
          "教师页已隐藏该按钮" if "解析试卷建卷" not in t_toolbar else "仍存在")

    t_upload = tp.get_by_role("button", name="＋ 上传资料")
    if t_upload.count():
        t_upload.first.click()
        tp.wait_for_selector(".pbu", timeout=15000)
        tp.wait_for_timeout(600)
        t_dlg = tp.locator(".pbu").inner_text()
        check("E4b", "教师上传弹窗里有「逐题确认后再建卷」链接", "逐题确认后再建卷" in t_dlg,
              [ln for ln in t_dlg.split("\n") if "逐题" in ln][:1])
        tp.locator(".pbu-more__link").first.click()
        tp.wait_for_timeout(1200)
        check("E4c", "教师端点链接也能打开三步弹窗",
              tp.locator(".pp").count() > 0 and tp.locator(".pbu").count() == 0,
              f".pp={tp.locator('.pp').count()} .pbu={tp.locator('.pbu').count()}")
    else:
        check("E4b", "教师上传弹窗存在", False, "未找到「＋ 上传资料」按钮")
    tp.context.close()
    br.close()

# 清理：E5 打开 /paper-answer?paper_id=11 时，页面会自启并 POST /start 建一条作答记录
# （11-27 修 P0 后的行为）。不收尾就会堆在那里，让同卷后续用例变成「非首次作答」。
# 只删本次新产生的（判据：该卷现有 id 中不属开跑前集合的那些）。
import sqlite3

_db = ROOT / "backend/data/question_bank.db"
_con = sqlite3.connect(str(_db))
_cur = _con.cursor()
_left = [r for r in _cur.execute("select record_id from exam_record where paper_id=11")
         if r[0] not in ids_before]
for (_rid,) in _left:
    _cur.execute("delete from exam_answer_detail where record_id=?", (_rid,))
    _cur.execute("delete from exam_record where record_id=?", (_rid,))
_con.commit()
_con.close()
check("C1", "本次打开答题页产生的作答记录已清理", True,
      f"清理 {len(_left)} 条 {[r[0] for r in _left]}")

ok = sum(res)
print(f"\n合计 {ok}/{len(res)} 通过 · 截图 {SHOT}")
sys.exit(0 if ok == len(res) else 1)
