# -*- coding: utf-8 -*-
"""验收需求 1：三端「考试试卷」里不再出现「申论」科目。

覆盖四个入口：
  D1 学生端 · 资料页「＋ 上传资料」批量弹窗（PrivateBatchUpload）——类型切到试卷后科目只剩 行测/公专
  D2 学生端 · 同弹窗里「解析试卷建卷」三步弹窗（PaperParseDialog）——科目本就没有申论
  D3 管理员端 · 资料页「导入资料」（MaterialBatchUpload）——类型=试卷时下拉里没有申论
  D4 学生端 · 讲义类型仍保留申论（证明只对试卷收敛，没有误伤资料类）

判据：读取弹窗内科目按钮/下拉的**实际文案**，不做猜测。
"""
import io
import json
import os
import sys
import time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from playwright.sync_api import sync_playwright

import requests

API, BASE = "http://127.0.0.1:8001", "http://127.0.0.1:9527"
# 本脚本位于 backend/tests/e2e/ → parents[3] 是仓库根
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
SHOT = os.path.join(ROOT, "docs", "superpowers", "specs", "assets", "no-shenlun-v1")
os.makedirs(SHOT, exist_ok=True)
res = []


def check(tag, desc, ok, note=""):
    res.append(bool(ok))
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


def stu_state():
    j = requests.post(f"{API}/api/auth/login",
                      data={"username": "202516001", "password": "test123456"}, timeout=20).json()
    return {"token": j["access_token"], "refreshToken": j.get("refresh_token"),
            "username": "202516001", "loginTime": int(time.time() * 1000)}


def adm_state():
    j = requests.post(f"{API}/api/auth/login",
                      data={"username": "cbrycc", "password": "cbrycc"}, timeout=20).json()
    return {"token": j["access_token"], "refreshToken": j.get("refresh_token"),
            "username": "cbrycc", "loginTime": int(time.time() * 1000)}


def inject(pg, state):
    pg.add_init_script("localStorage.setItem('__VTJ_AUTH_STATE__', %s);"
                       % json.dumps(json.dumps(state)))


def subject_texts(pg, scope_sel):
    """读某容器内科目按钮/选项的文案列表。"""
    return pg.evaluate("""(sel) => {
      const box = document.querySelector(sel);
      if (!box) return null;
      const btns = [...box.querySelectorAll('button')]
        .map(b => (b.textContent || '').trim())
        .filter(t => ['行测','申论','公专'].includes(t));
      const opts = [...box.querySelectorAll('option')]
        .map(o => (o.textContent || '').trim())
        .filter(t => ['行测','申论','公专'].includes(t));
      return { btns, opts };
    }""", scope_sel)


with sync_playwright() as pw:
    br = pw.chromium.launch(headless=True, args=["--no-sandbox"])

    # ---------- 学生端 ----------
    pg = br.new_context(viewport={"width": 1440, "height": 1000}).new_page()
    inject(pg, stu_state())
    pg.goto(f"{BASE}/#/materials/gongzhuan", wait_until="networkidle")
    pg.wait_for_timeout(4500)

    # D1：打开「＋ 上传资料」批量弹窗
    up = pg.get_by_role("button", name="＋ 上传资料")
    if not up.count():
        up = pg.get_by_role("button", name="上传资料")
    if up.count():
        up.first.click()
        pg.wait_for_selector(".pbu", timeout=15000)
        pg.wait_for_timeout(800)
        t1 = subject_texts(pg, ".pbu")
        print(f"   [学生批量弹窗] 默认类型下科目: {t1}")
        # 切到「试卷」
        paper_btn = pg.locator(".pbu").get_by_role("button", name="试卷", exact=True)
        if paper_btn.count():
            paper_btn.first.click()
            pg.wait_for_timeout(600)
        t2 = subject_texts(pg, ".pbu")
        print(f"   [学生批量弹窗] 类型=试卷后科目: {t2}")
        check("D1", "学生端·试卷类型下没有「申论」",
              t2 is not None and "申论" not in t2["btns"], str(t2))
        pg.screenshot(path=os.path.join(SHOT, "01_学生批量_试卷无申论.png"))

        # D4：切回讲义，申论应回来
        lec = pg.locator(".pbu").get_by_role("button", name="讲义", exact=True)
        if lec.count():
            lec.first.click()
            pg.wait_for_timeout(500)
        t3 = subject_texts(pg, ".pbu")
        check("D4", "学生端·讲义类型仍保留「申论」（未误伤资料类）",
              t3 is not None and "申论" in t3["btns"], str(t3))

        # D2：点「逐题确认后再建卷」→ 三步弹窗科目
        link = pg.locator(".pbu-more__link").first
        if link.count():
            link.click()
            pg.wait_for_timeout(1200)
            t4 = subject_texts(pg, ".pp")
            check("D2", "学生端·解析建卷弹窗里没有「申论」",
                  t4 is not None and "申论" not in t4["btns"], str(t4))
            pg.screenshot(path=os.path.join(SHOT, "02_解析建卷_无申论.png"))
        else:
            check("D2", "找到「逐题确认后再建卷」链接", False, "未找到")
    else:
        check("D1", "找到「＋ 上传资料」按钮", False, "未找到")

    # ---------- 管理员端 ----------
    apg = br.new_context(viewport={"width": 1440, "height": 1000}).new_page()
    inject(apg, adm_state())
    apg.goto(f"{BASE}/#/admin/materials", wait_until="networkidle")
    apg.wait_for_timeout(5000)
    imp = apg.get_by_role("button", name="导入资料")
    if not imp.count():
        imp = apg.get_by_role("button", name="＋ 导入资料")
    if imp.count():
        imp.first.click()
        apg.wait_for_selector(".mbu-root", timeout=15000)
        apg.wait_for_timeout(800)
        a1 = subject_texts(apg, ".mbu-root")
        print(f"   [管理端弹窗] 默认类型下科目: {a1}")
        # 类型下拉切到试卷（第 2 个 select：科目 / 类型 / 分类）
        sel = apg.locator(".mbu-root select").nth(1)
        sel.select_option("paper")
        apg.wait_for_timeout(600)
        a2 = subject_texts(apg, ".mbu-root")
        print(f"   [管理端弹窗] 类型=paper 后科目: {a2}")
        check("D3", "管理员端·类型=试卷时下拉里没有「申论」",
              a2 is not None and "申论" not in a2["opts"], str(a2))
        apg.screenshot(path=os.path.join(SHOT, "03_管理端导入_试卷无申论.png"))
    else:
        check("D3", "找到管理员「导入资料」按钮", False, "未找到")

    br.close()

print(f"\n合计 {sum(res)}/{len(res)} 通过 · 截图 {SHOT}")
sys.exit(0 if sum(res) == len(res) else 1)
