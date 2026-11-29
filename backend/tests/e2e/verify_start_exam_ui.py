# -*- coding: utf-8 -*-
"""界面复验（问题2）：学生端「试卷列表 → 开始考试」不再弹「系统内部错误」。

复现路径与用户截图一致：/#/student/papers → 点某套卷的「开始考试」→
应进入答题页并加载出题目，而不是连续弹「系统内部错误，请稍后重试」。
"""
import io
import json
import sqlite3
import sys
import time
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from playwright.sync_api import sync_playwright

import requests

API, BASE = "http://127.0.0.1:8001", "http://127.0.0.1:9527"
# 本脚本位于 backend/tests/e2e/ → parents[3] 是仓库根
ROOT = Path(__file__).resolve().parents[3]
SHOT = ROOT / "docs/superpowers/specs/assets/start-fix-v1"
SHOT.mkdir(parents=True, exist_ok=True)

res = []


def check(tag, desc, ok, note=""):
    res.append(bool(ok))
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


j = requests.post(f"{API}/api/auth/login",
                  data={"username": "202516001", "password": "test123456"}, timeout=20).json()
st = {"token": j["access_token"], "refreshToken": j.get("refresh_token"),
      "username": "202516001", "loginTime": int(time.time() * 1000)}

db = ROOT / "backend/data/question_bank.db"
con = sqlite3.connect(str(db))
ids_before = {r[0] for r in con.execute("select record_id from exam_record")}
con.close()

with sync_playwright() as pw:
    br = pw.chromium.launch(headless=True, args=["--no-sandbox"])
    pg = br.new_context(viewport={"width": 1440, "height": 1000}).new_page()
    pg.add_init_script("localStorage.setItem('__VTJ_AUTH_STATE__', %s);"
                       % json.dumps(json.dumps(st)))

    # 记录所有 500 响应，用于证明「系统内部错误」不再出现
    bad = []
    pg.on("response", lambda r: bad.append((r.status, r.url)) if r.status >= 500 else None)

    pg.goto(f"{BASE}/#/student/papers", wait_until="networkidle")
    pg.wait_for_timeout(5000)
    body = pg.locator("body").inner_text()
    pg.screenshot(path=str(SHOT / "01_试卷列表.png"))
    check("V1", "试卷列表能打开", "开始考试" in body,
          body.replace("\n", " ")[:70])
    check("V2", "列表上没有「系统内部错误」提示", "系统内部错误" not in body,
          "有错误提示" if "系统内部错误" in body else "无")

    # 点「开始考试」：列表里可能混着「待补答案」的卷（点了会被按设计拦住），
    # 所以逐个点，直到真的进答题页（2026-11-28：软门槛后列表首条可能正是待补卷）。
    btns = pg.get_by_role("button", name="开始考试")
    n = btns.count()
    entered = False
    txt = ""
    for i in range(min(n, 8)):
        try:
            btns.nth(i).click()
        except Exception:
            continue
        pg.wait_for_timeout(5000)
        if "paper-answer" in pg.url:
            entered = True
            break
        # 直接 goto 列表（hash 路由下 go_back 会退到 about:blank）
        pg.goto(f"{BASE}/#/student/papers", wait_until="networkidle")
        pg.wait_for_timeout(2500)
    url = pg.url
    txt = pg.locator("body").inner_text()
    pg.screenshot(path=str(SHOT / "02_点开始考试后.png"))
    check("V3", "点「开始考试」进入答题页", entered and "paper-answer" in url, url.split("#")[-1][:60])
    check("V4", "答题页加载出题目（不是空白/暂无数据）",
          entered and "暂无题目数据" not in txt and ("答题卡" in txt or "交卷" in txt),
          txt.replace("\n", " ")[:80])
    check("V5", "全程没有 5xx 响应", not bad, f"{bad[:3]}" if bad else "无 5xx")
    if not n:
        check("V3", "找到「开始考试」按钮", False, "列表里没有该按钮")

    br.close()

# 清理本次产生的作答记录（只删不在开跑前集合里的）
con = sqlite3.connect(str(db))
cur = con.cursor()
rows = [r for r in cur.execute("select record_id from exam_record") if r[0] not in ids_before]
for (rid,) in rows:
    cur.execute("delete from exam_answer_detail where record_id=?", (rid,))
    cur.execute("delete from exam_record where record_id=?", (rid,))
con.commit()
total = cur.execute("select count(*) from exam_record").fetchone()[0]
con.close()
check("C1", "本次作答记录已清理（总数回到开跑前）", total == len(ids_before),
      f"清理 {len(rows)} 条；总数 {total}（开跑前 {len(ids_before)}）")

print(f"\n合计 {sum(res)}/{len(res)} 通过 · 截图 {SHOT}")
sys.exit(0 if sum(res) == len(res) else 1)
