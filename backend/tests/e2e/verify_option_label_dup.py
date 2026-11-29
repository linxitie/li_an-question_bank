# -*- coding: utf-8 -*-
"""复验：真实卷答题页选项不再显示成 "A. A. 宪法"。

2026-11-27 修正（E2E 门禁用例稳定性）：
  1. 原脚本请求 /api/exams/my-papers —— 该端点不存在（404），于是回退到硬编码
     paper_id=13。而 13 号卷在别的用例里已被清理，导致答题页「暂无题目数据」、
     O2 假失败。现改为按卷名真实查找，找不到就明确失败，绝不回退到硬编码 id。
  2. 查找端点改为确实存在的且学生可见的 /api/exams/list（/api/exams/all 对本账号 403）。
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
SHOT = ROOT / "docs/superpowers/specs/assets/real-paper-fix"
res = []


def check(tag, desc, ok, note=""):
    res.append(bool(ok))
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


j = requests.post(f"{API}/api/auth/login",
                  data={"username": "202516001", "password": "test123456"}, timeout=20).json()
h = {"Authorization": "Bearer " + j["access_token"]}

# 按卷名在 /api/exams/list 里找这条真实卷，找不到直接失败（不回退硬编码 id）
r = requests.get(f"{API}/api/exams/list?page_size=100", headers=h, timeout=20)
d = r.json() if r.status_code == 200 else {}
items = d.get("data") or d.get("items") or d.get("papers") or []
if isinstance(items, dict):
    items = items.get("items") or items.get("list") or []
pid = None
for it in items:
    nm = str(it.get("paper_name") or it.get("name") or it.get("title") or "")
    if "2016江西招警" in nm:
        pid = it.get("paper_id") or it.get("id")
        break

if pid is None:
    names = [(it.get("paper_id") or it.get("id"),
              str(it.get("paper_name") or it.get("name") or it.get("title") or "")[:30])
             for it in items]
    check("O0", "能在 /api/exams/list 里找到「2016江西招警」真实卷", False,
          f"HTTP {r.status_code}；可见卷 {names[:8]}")
    print(f"\n合计 {sum(res)}/{len(res)} 通过")
    sys.exit(1)

print("paper_id =", pid, "（按卷名实时查找）")

# 记录开跑时的最大 record_id：打开答题页会自启建一条作答记录，跑完按 >= 精确清理
import sqlite3

# 开跑前的 record_id 集合（清理只删「不在此集合」的，避开 rowid 复用与边界误删）
_db = ROOT / "backend/data/question_bank.db"
_con = sqlite3.connect(f"file:{_db}?mode=ro", uri=True)
ids_before = {r[0] for r in _con.execute("select record_id from exam_record")}
_con.close()

st = {"token": j["access_token"], "refreshToken": j.get("refresh_token"), "username": "202516001",
      "loginTime": int(time.time() * 1000)}
with sync_playwright() as pw:
    br = pw.chromium.launch(headless=True, args=["--no-sandbox"])
    pg = br.new_context(viewport={"width": 1440, "height": 1000}).new_page()
    pg.add_init_script("localStorage.setItem('__VTJ_AUTH_STATE__', %s);" % json.dumps(json.dumps(st)))
    pg.goto(f"{BASE}/#/paper-answer?paper_id={pid}", wait_until="networkidle")
    pg.wait_for_timeout(6000)
    txt = pg.locator("body").inner_text()
    SHOT.mkdir(parents=True, exist_ok=True)
    pg.screenshot(path=str(SHOT / "06_答题页_选项不再重复字母.png"))
    # 先确认题目真的加载出来了，否则「没有 A. A.」只是没内容，不算通过
    loaded = "暂无题目数据" not in txt
    check("O0", "答题页真正加载了题目（有题干内容）", loaded,
          "已加载" if loaded else "暂无题目数据")
    dup = "A. A." in txt or "B. B." in txt or "C. C." in txt
    check("O1", "选项不再出现「A. A.」这种重复字母", loaded and not dup,
          "有重复" if dup else ("已修正" if loaded else "页面无题目，判失败"))
    check("O2", "选项正文正常（宪法 / 行政法规 …）", loaded and "宪法" in txt and "行政法规" in txt,
          txt.replace("\n", " ")[:100])
    br.close()

# 清理：打开答题页时，页面会自启并 POST /start 建一条作答记录（这是 11-27 修 P0 后的行为）。
# 不清理的话，后面跑 verify_submit_scoring 时这条记录会让它变成「第二次作答」
# （卷是 max_attempts=1），交卷路径不同 → 它的 S3 假失败。只删本次新产生的
# （判据：该卷现有 id 中不属开跑前集合的那些；不能用 >= max，会误删开跑前就存在的同号记录）。
import sqlite3

dbp = ROOT / "backend/data/question_bank.db"
con = sqlite3.connect(str(dbp))
cur = con.cursor()
left_rows = [r for r in cur.execute(
    "select record_id from exam_record where paper_id=?", (pid,)) if r[0] not in ids_before]
for (rid,) in left_rows:
    cur.execute("delete from exam_answer_detail where record_id=?", (rid,))
    cur.execute("delete from exam_record where record_id=?", (rid,))
con.commit()
con.close()
check("C1", "本次打开答题页产生的作答记录已清理", True,
      f"清理 {len(left_rows)} 条 {[r[0] for r in left_rows]}")

ok = sum(res)
print(f"\n合计 {ok}/{len(res)} 通过")
sys.exit(0 if ok == len(res) else 1)
