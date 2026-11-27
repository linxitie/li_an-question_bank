# -*- coding: utf-8 -*-
"""用「2019年广东省考《公安专业科目》」实测学生「上传考试试卷（题本+答案）」全链路。

为什么选这套：离线测算 题本 100 题 / 答案 100 条，**覆盖率 100%**（不会触发 D84-B 的拦截），
文件最小（题本 113KB），跑得快。目的不是往库里塞卷子，而是验证"上传功能是否构建完整"：
  U1 上传成功（200），建卷 100 题、dropped=0
  U2 库里 100 题全部有答案
  U3 卡片按钮齐全（打开/进入考试/预览/改答案/删除）
  U4 学生 /session can_enter=true
  U5 答题页题目与选项渲染正常（选择题 A–D）
跑完把这条测试资料清理掉（只删本次创建的东西）。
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
Q_DIR = ROOT / "题库/公安题目（打印）"
A_DIR = ROOT / "题库/答案解析（不用打印）"
Q = Q_DIR / "2019年广东省考公务员考试《公安专业科目》真题.docx"
A = A_DIR / "2019年广东省考公务员考试《公安专业科目》真题答案及解析.pdf"
SHOT = ROOT / "docs/superpowers/specs/assets/upload-feature-check"
SHOT.mkdir(parents=True, exist_ok=True)
STAMP = time.strftime("%H%M%S")
TITLE = f"UPLOADTEST广东{STAMP}"
res = []

# 动态基线：不写死「必须回到 152 条资料 / 12 套卷」——用户随时会自己上传真实资料，
# 写死会让 C1 假失败。改为开跑前记录，跑完只验证「本次没留残留」。
_bcon = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
MATS_BEFORE = _bcon.execute("select count(*) from study_material").fetchone()[0]
PAPERS_BEFORE = _bcon.execute("select count(*) from exam_paper").fetchone()[0]
_bcon.close()


def check(tag, desc, ok, note=""):
    res.append(bool(ok))
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


j = requests.post(f"{API}/api/auth/login", data={"username": "202516001", "password": "test123456"}, timeout=20).json()
h = {"Authorization": "Bearer " + j["access_token"]}
st = {"token": j["access_token"], "refreshToken": j.get("refresh_token"), "username": "202516001",
      "loginTime": int(time.time() * 1000)}

# ---------- U1：接口层上传 ----------
t0 = time.time()
with Q.open("rb") as fq, A.open("rb") as fa:
    r = requests.post(f"{API}/api/materials/my/files", headers=h,
                      files={"file": (Q.name, fq), "answer_file": (A.name, fa)},
                      data={"subject": "gongzhuan", "type": "paper", "paper_kind": "exam",
                            "title": TITLE}, timeout=900)
body = r.json()
paper = body.get("paper") or {}
print(f"上传耗时 {time.time() - t0:.1f}s")
print("返回:", json.dumps({k: v for k, v in body.items() if k != "file"}, ensure_ascii=False)[:260])
check("U1", "上传成功且建卷 100 题、dropped=0",
      r.status_code == 200 and paper.get("question_count") == 100 and int(paper.get("dropped") or 0) == 0,
      f"HTTP {r.status_code} 题数={paper.get('question_count')} dropped={paper.get('dropped')}")
mid, code = body.get("material_id"), paper.get("paper_code")

con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
pid = con.execute("select paper_id from exam_paper where paper_code=?", (code,)).fetchone()[0]
tot, emp = con.execute(
    "select count(*), sum(case when coalesce(trim(q.answer),'')='' then 1 else 0 end) "
    "from paper_question_relation r join question_bank q on q.question_id=r.question_id "
    "where r.paper_id=?", (pid,)).fetchone()
con.close()
check("U2", "库里 100 题全部有答案", tot == 100 and (emp or 0) == 0, f"题数={tot} 缺答案={emp}")

s = requests.get(f"{API}/api/exams/{pid}/session", headers=h, timeout=30).json()
check("U3", "学生 /session can_enter=true", bool(s.get("can_enter")),
      f"can_enter={s.get('can_enter')} reason={str(s.get('reason'))[:40]}")

# ---------- U4/U5：界面 ----------
with sync_playwright() as pw:
    br = pw.chromium.launch(headless=True, args=["--no-sandbox"])
    pg = br.new_context(viewport={"width": 1440, "height": 1000}).new_page()
    pg.add_init_script("localStorage.setItem('__VTJ_AUTH_STATE__', %s);" % json.dumps(json.dumps(st)))
    pg.goto(f"{BASE}/#/materials/gongzhuan", wait_until="networkidle")
    pg.wait_for_timeout(3200)
    card = pg.locator(".mp-private .mp-card", has_text=TITLE).first
    btns = [t.strip() for t in card.locator("button").all_inner_texts()] if card.count() else []
    check("U4", "卡片按钮齐全（打开/进入考试/预览/改答案/删除）",
          all(k in " ".join(btns) for k in ("打开", "进入考试", "预览", "改答案", "删除")), " | ".join(btns))
    pg.screenshot(path=str(SHOT / "01_上传后卡片.png"))

    if card.count():
        card.locator("button", has_text="进入考试").first.click()
        pg.wait_for_timeout(6000)
        body_txt = pg.locator("body").inner_text()
        pg.screenshot(path=str(SHOT / "02_答题页_100题.png"))
        has_opts = all(k in body_txt for k in ("A.", "B.", "C."))
        check("U5", "答题页进入且选项渲染正常", "paper-answer" in pg.url and has_opts,
              f"{pg.url.split('#')[-1]} 前80字={body_txt.replace(chr(10),' ')[:80]}")
    br.close()

# ---------- 清理本次测试数据 ----------
con = sqlite3.connect(DB)
cur = con.cursor()
cur.execute("delete from material_publish where material_id=?", (mid,))
cur.execute("delete from material_file where material_id=?", (mid,))
cur.execute("delete from study_material where material_id=?", (mid,))
qids = [x[0] for x in cur.execute("select question_id from paper_question_relation where paper_id=?", (pid,))]
cur.execute("delete from paper_question_relation where paper_id=?", (pid,))
for q in qids:
    cur.execute("delete from question_knowledge where question_id=?", (q,))
    cur.execute("delete from question_bank where question_id=?", (q,))
cur.execute("delete from exam_paper where paper_id=?", (pid,))
cur.execute("delete from exam_record where paper_id=?", (pid,))
con.commit()
papers = cur.execute("select count(*) from exam_paper").fetchone()[0]
mats = cur.execute("select count(*) from study_material").fetchone()[0]
left = cur.execute("select count(*) from study_material where title like 'UPLOADTEST%'").fetchone()[0]
con.close()
check("C1", "测试数据已清理（本次无残留，总量回到开跑前）",
      left == 0 and papers == PAPERS_BEFORE and mats == MATS_BEFORE,
      f"残留={left} paper={papers}(开跑前 {PAPERS_BEFORE}) "
      f"materials={mats}(开跑前 {MATS_BEFORE})")

ok = sum(res)
print(f"\n合计 {ok}/{len(res)} 通过 · 截图 {SHOT}")
sys.exit(0 if ok == len(res) else 1)
