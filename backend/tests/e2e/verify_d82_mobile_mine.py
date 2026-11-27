# -*- coding: utf-8 -*-
"""D82 手机端私有资料库验收（2026-11-27）。

验证三件事：
  M1 手机访问 /materials/xingce 会被 device.ts 的 DEVICE_ROUTE_MAP 纠正到 /mobile/materials
  M2 手机资料页顶栏出现「我的」按钮
  M3 点「我的」后能列出自己的私有资料（用学生 202516001 的真实私有卷做样本）

不新增数据、不删数据：只用已存在的私有资料（material 159 / 江西卷）。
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
SHOT = ROOT / "docs/superpowers/specs/assets/d82-v1"
res = []


def check(tag, desc, ok, note=""):
    res.append(bool(ok))
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


# 先确认学生确实有私有资料，否则后面的断言没有意义。
# 注意：/api/materials 对 scope=mine/shared 缺 subject 会 422（后端实测），所以按学科分别拉。
j = requests.post(f"{API}/api/auth/login",
                  data={"username": "202516001", "password": "test123456"}, timeout=20).json()
h = {"Authorization": "Bearer " + j["access_token"]}
mine_items = []
for subj in ("xingce", "shenlun", "gongzhuan"):
    r = requests.get(f"{API}/api/materials", headers=h,
                     params={"scope": "mine", "subject": subj, "page_size": 50}, timeout=20)
    if r.status_code == 200:
        mine_items.extend(r.json().get("items") or [])
print(f"学生私有资料 {len(mine_items)} 条:",
      [(m.get("title", "")[:16], m.get("subject")) for m in mine_items[:6]])

st = {"token": j["access_token"], "refreshToken": j.get("refresh_token"),
      "username": "202516001", "loginTime": int(time.time() * 1000)}

SHOT.mkdir(parents=True, exist_ok=True)

with sync_playwright() as pw:
    br = pw.chromium.launch(headless=True, args=["--no-sandbox"])

    # ---- M1：手机 UA + 窄视口访问电脑端资料路径，应被纠正到移动页 ----
    mob = br.new_context(viewport={"width": 390, "height": 844},
                         user_agent=("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
                                     "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 "
                                     "Mobile/15E148 Safari/604.1"),
                         is_mobile=True, has_touch=True)
    pg = mob.new_page()
    pg.add_init_script("localStorage.setItem('__VTJ_AUTH_STATE__', %s);" % json.dumps(json.dumps(st)))
    pg.goto(f"{BASE}/#/materials/xingce", wait_until="networkidle")
    pg.wait_for_timeout(4000)
    url_now = pg.url
    check("M1", "手机访问 /materials/xingce 被纠正到 /mobile/materials",
          "/mobile/materials" in url_now, url_now.split("#")[-1])

    # ---- M2：顶栏「我的」入口 ----
    body_txt = pg.locator("body").inner_text()
    has_entry = "我的" in body_txt
    check("M2", "手机资料页顶栏出现「我的」入口", has_entry,
          "有" if has_entry else body_txt.replace("\n", " ")[:80])
    pg.screenshot(path=str(SHOT / "01_手机资料页_新增我的入口.png"))

    # ---- M3：点「我的」→ 列出私有资料；私有考试卷带「进入考试」 ----
    # 私有资料按学科分区，先切到「确实有私有资料」的那个学科 tab 再断言。
    # 私有考试卷可能不在默认学科里；优先切到「确实有可作答卷」的学科，
    # 否则 M4 会因为看错学科而假失败（实测：行测有资料但全是卡片，考试卷在公专）。
    answerable_subjects = [
        m.get("subject") for m in mine_items
        if (m.get("paper") or {}).get("exam_paper_id") or m.get("exam_paper_id")
    ]
    subj_priority = []
    for s in list(answerable_subjects) + [m.get("subject") for m in mine_items]:
        if s and s not in subj_priority:
            subj_priority.append(s)
    TAB_NAME = {"xingce": "行测", "shenlun": "申论", "gongzhuan": "公专"}

    if has_entry:
        if subj_priority:
            tab = TAB_NAME.get(subj_priority[0], "")
            if tab:
                try:
                    pg.get_by_text(tab, exact=True).first.click()
                    pg.wait_for_timeout(1200)
                except Exception:
                    pass
        pg.get_by_text("我的", exact=True).first.click()
        pg.wait_for_timeout(2500)
        modal_txt = pg.locator("body").inner_text()
        listed = [m.get("title", "") for m in mine_items
                  if m.get("title") and m.get("title")[:14] in modal_txt]
        ok_list = bool(listed) if mine_items else ("还没有私有资料" in modal_txt)
        check("M3", "「我的」弹层列出自己的私有资料", ok_list,
              f"命中 {len(listed)} 条: {listed[:3]}" if listed else modal_txt.replace("\n", " ")[:80])
        # 有可作答卷（paper.exam_paper_id 或顶层 exam_paper_id）时必须有「进入考试」
        has_answerable = any(
            (m.get("paper") or {}).get("exam_paper_id") or m.get("exam_paper_id")
            for m in mine_items
        )
        if has_answerable:
            has_exam = "进入考试" in modal_txt
            check("M4", "私有考试卷在手机端有「进入考试」按钮", has_exam,
                  "有" if has_exam else "无")
        pg.screenshot(path=str(SHOT / "02_我的私有资料_手机端.png"))
    mob.close()
    br.close()

ok = sum(res)
print(f"\n合计 {ok}/{len(res)} 通过 · 截图 {SHOT}")
sys.exit(0 if ok == len(res) else 1)
