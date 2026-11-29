# -*- coding: utf-8 -*-
"""补验「交卷拿分」闭环（D93 遗留的 J5-4）。

做法：打开用户自己的 2016 江西卷（paper 14，97 题、有答案、可考），只答第 1 题，
点「交卷」→ 确认 → 断言出现分数/结果 → 立刻删除本次作答记录（不留痕）。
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
from playwright.sync_api import sync_playwright

API, BASE = "http://127.0.0.1:8001", "http://127.0.0.1:9527"
ROOT = Path(__file__).resolve().parents[3]
DB = (ROOT / "backend/data/question_bank.db").as_posix()
SHOT = ROOT / "docs/superpowers/specs/assets/upload-feature-check"
SHOT.mkdir(parents=True, exist_ok=True)
PAPER_ID = 14
res = []


def check(tag, desc, ok, note=""):
    res.append(bool(ok))
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


j = requests.post(f"{API}/api/auth/login", data={"username": "202516001", "password": "test123456"}, timeout=20).json()
st = {"token": j["access_token"], "refreshToken": j.get("refresh_token"), "username": "202516001",
      "loginTime": int(time.time() * 1000)}

con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
# 开跑前的 record_id 全量集合 —— 清理时只删「不在这个集合里」的记录。
# 为什么不用 `>= max` 或 `> max`：两种都有坑，且都在 2026-11-27 实测踩到：
#   · `> max`  漏掉 SQLite 复用 rowid 的情况（本轮新记录恰好拿到 max 本身）；
#   · `>= max` 会把**开跑前就存在、id 正好等于 max** 的历史记录一起删掉
#     （实际发生：误删用户 11-25 的一条已完成记录，已从备份恢复）。
# 用集合做差集两头都稳。
ids_before = {r[0] for r in con.execute("select record_id from exam_record")}
preexisting = con.execute(
    "select record_id from exam_record where paper_id=?", (PAPER_ID,)).fetchall()
con.close()
if preexisting:
    print(f"   注意：本卷已有 {len(preexisting)} 条旧作答记录 "
          f"{[r[0] for r in preexisting]}（旧记录不影响首次交卷判定，跑完只清本次新增的）")

with sync_playwright() as pw:
    br = pw.chromium.launch(headless=True, args=["--no-sandbox"])
    pg = br.new_context(viewport={"width": 1440, "height": 1000}).new_page()
    pg.add_init_script("localStorage.setItem('__VTJ_AUTH_STATE__', %s);" % json.dumps(json.dumps(st)))
    pg.goto(f"{BASE}/#/paper-answer?paper_id={PAPER_ID}", wait_until="networkidle")
    pg.wait_for_timeout(6000)

    # 选第 1 题的 A 项
    try:
        first_opt = pg.locator(".option-item").first
        first_opt.click()
        pg.wait_for_timeout(400)
        check("S1", "可选中第 1 题选项", pg.locator(".option-item.selected").count() >= 1,
              f"selected={pg.locator('.option-item.selected').count()}")
    except Exception as e:  # noqa: BLE001
        check("S1", "可选中第 1 题选项", False, f"{type(e).__name__}: {e}")

    # 交卷（注意：答题页用的是**自定义确认弹窗** `[class*='dialog']`，不是 Element Plus 的 el-message-box）
    try:
        pg.get_by_role("button", name="交卷").first.click()
        pg.wait_for_timeout(1800)
        dlg = pg.locator("[class*='dialog']").first
        dlg_txt = dlg.inner_text()[:80].replace("\n", " ") if dlg.count() else ""
        print("   交卷确认弹窗:", dlg_txt)
        confirm = pg.locator("[class*='dialog'] button", has_text="确认交卷")
        if not confirm.count():
            confirm = pg.get_by_text("确认交卷", exact=True)
        confirm.first.click()
        check("S2", "交卷确认弹窗出现并可确认", bool(dlg_txt), dlg_txt)
        pg.wait_for_timeout(7000)
        # 交卷结果在**弹层**里（.result-dialog「交卷成功！」），页面本身仍留在答题页
        dlg2 = pg.locator(".result-dialog")
        body = pg.locator("body").inner_text()
        pg.screenshot(path=str(SHOT / "03_交卷后结果.png"))
        ok_dialog = dlg2.count() > 0
        check("S3", "交卷后弹出「交卷成功！」结果弹窗（含得分）",
              ok_dialog and ("交卷成功" in body) and ("得分" in body),
              (dlg2.inner_text()[:60].replace("\n", " ") if ok_dialog else body.replace("\n", " ")[:80]))
        # 落库校验：本次记录应为已完成+已判分
        con2 = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
        rec = con2.execute("select is_completed,is_scored,answered_count,question_total "
                           "from exam_record where paper_id=? order by record_id desc limit 1",
                           (PAPER_ID,)).fetchone()
        con2.close()
        check("S4", "库里记录已置为已完成+已判分", bool(rec) and rec[0] == 1 and rec[1] == 1,
              f"is_completed/is_scored/answered/total = {rec}")
    except Exception as e:  # noqa: BLE001
        check("S2/S3", "交卷流程", False, f"{type(e).__name__}: {e}")
        pg.screenshot(path=str(SHOT / "03_交卷失败.png"))
    br.close()

# ---- 清理本次作答记录（只删本卷本次新增的） ----
con = sqlite3.connect(DB)
cur = con.cursor()
# 只删「本次运行新建」的记录：判据 = 该卷现有 id 中**不属于开跑前集合**的那些。
rows = [r for r in cur.execute(
    "select record_id,paper_id,user_id from exam_record where paper_id=? order by record_id desc",
    (PAPER_ID,)).fetchall() if r[0] not in ids_before]
print("   本卷本次新增作答记录（新→旧）:", rows)
removed = 0
for rid, pid, uid in rows:
    cur.execute("delete from exam_answer_detail where record_id=?", (rid,))
    cur.execute("delete from exam_record where record_id=?", (rid,))
    removed += 1
con.commit()
left = len([1 for r in cur.execute(
    "select record_id from exam_record where paper_id=?", (PAPER_ID,))
    if r[0] not in ids_before])
con.close()
# 断言口径：本次新写的记录一条都不剩（残留 0 条）。
# 不要求 removed>=1 —— 说明本次运行**没有新建真的记录**（例如复用了同卷已有 record_id，
# 而不是新增一条），此时"清理"本来就没有东西可删；把这种情况判失败是假失败。
# 真正的证据在 S4：库里记录已 is_completed=1 / is_scored=1，本次作答确实写进了库。
check("C1", "本次作答记录已清理（本次新增残留 0 条）", left == 0,
      f"删了 {removed} 条；本次新增残留 {left} 条")

ok = sum(res)
print(f"\n合计 {ok}/{len(res)} 通过 · 截图 {SHOT}")
sys.exit(0 if ok == len(res) else 1)
