# -*- coding: utf-8 -*-
"""复验：学生答题页选中选项后，选项前的圆圈变实心蓝圆。

用真实卷 paper 16（2016 联考，100 题）。只看视觉与计算样式，不交卷、不写答案。
跑完清掉本次产生的作答记录（页面自启会 /start 建一条）。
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
ROOT = Path(__file__).resolve().parents[3]
SHOT = ROOT / "docs/superpowers/specs/assets/option-marker-v1"
SHOT.mkdir(parents=True, exist_ok=True)
PAPER = 16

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
    pg.goto(f"{BASE}/#/paper-answer?paper_id={PAPER}", wait_until="networkidle")
    pg.wait_for_timeout(6000)

    items = pg.locator(".option-item")
    check("M1", "答题页渲染出选项", items.count() >= 4, f"选项数={items.count()}")

    # 选中第 1 题的第 2 个选项（B），与用户截图同一位置
    target = items.nth(1)
    target.click()
    pg.wait_for_timeout(800)

    sel = pg.locator(".option-item.selected")
    check("M2", "点击后该选项进入 selected 状态", sel.count() >= 1, f"selected={sel.count()}")

    # 计算样式：应为实心（有背景色、圆形、且字形被隐掉）
    css = pg.evaluate("""() => {
      const el = document.querySelector('.option-item.selected .option-marker');
      if (!el) return null;
      const s = getComputedStyle(el);
      const after = getComputedStyle(el, '::after');
      return {
        bg: s.backgroundColor,
        radius: s.borderRadius,
        w: s.width, h: s.height,
        color: s.color,
        fontSize: s.fontSize,
        afterContent: after.content,
        text: (el.textContent || '').trim(),
      };
    }""")
    print("   计算样式:", css)

    is_blue = css and css["bg"].replace(" ", "") in ("rgb(64,158,255)",)
    is_circle = css and css["radius"].startswith("50%") or (css and "50%" in (css["radius"] or ""))
    glyph_hidden = css and css["fontSize"] in ("0px",) and float(css["w"].replace("px", "")) <= 18
    check("M3", "选中后的圆圈是实心蓝（背景 #409EFF）", bool(is_blue), css["bg"] if css else "无元素")
    check("M4", "形状为圆（border-radius 50%）", bool(is_circle), css["radius"] if css else "")
    check("M5", "原空心字形已隐掉、尺寸收敛为 16px 圆点",
          bool(glyph_hidden), f"font-size={css['fontSize'] if css else '-'} w={css['w'] if css else '-'}")

    pg.screenshot(path=str(SHOT / "01_选中后_实心蓝圆.png"))
    # 再截一张只看选项区的特写，便于肉眼核对
    q = pg.locator(".q-options").first
    if q.count():
        q.screenshot(path=str(SHOT / "02_选项区特写.png"))

    # 未选中的选项仍是空心灰圈（不能全都变实心）
    unsel = pg.evaluate("""() => {
      const els = [...document.querySelectorAll('.option-item:not(.selected):not(.correct):not(.wrong) .option-marker')];
      return els.slice(0, 3).map(e => {
        const s = getComputedStyle(e);
        return { bg: s.backgroundColor, color: s.color, text: (e.textContent||'').trim() };
      });
    }""")
    print("   未选中项:", unsel)
    ok_unsel = all(u["bg"] in ("rgba(0, 0, 0, 0)", "transparent") for u in unsel) and len(unsel) >= 2
    check("M6", "未选中的选项仍是空心（未被一起填色）", ok_unsel, str(unsel[:2]))

    br.close()

# 清理本次产生的作答记录
con = sqlite3.connect(str(db))
cur = con.cursor()
rows = [r for r in cur.execute("select record_id from exam_record") if r[0] not in ids_before]
for (rid,) in rows:
    cur.execute("delete from exam_answer_detail where record_id=?", (rid,))
    cur.execute("delete from exam_record where record_id=?", (rid,))
con.commit()
total = cur.execute("select count(*) from exam_record").fetchone()[0]
con.close()
check("C1", "本次作答记录已清理", total == len(ids_before),
      f"清理 {len(rows)} 条；总数 {total}")

print(f"\n合计 {sum(res)}/{len(res)} 通过 · 截图 {SHOT}")
sys.exit(0 if sum(res) == len(res) else 1)
