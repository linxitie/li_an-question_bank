# -*- coding: utf-8 -*-
"""需求2/3/4 后端验收：
  D1 同账号重复上传 → 409（去重）
  D2 删除 → 列表消失、回收站出现
  D3 恢复 → 回到列表
  D4 回收站保留天数=7，且过期的会被清理
  P1 私有试卷带 exam_paper_id（可进入考试）
  A1 改答案：重传答案后 question_bank.answer 被更新
"""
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

ROOT = Path(__file__).resolve().parents[3]
API = "http://127.0.0.1:8001"
DB = (ROOT / "backend/data/question_bank.db").as_posix()
TMP = ROOT / "_run/shots-up/req34"
TMP.mkdir(parents=True, exist_ok=True)
STAMP = time.strftime("%H%M%S")
res = []


def check(tag, desc, ok, note=""):
    res.append(ok)
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


def docx_q(path, n=2):
    d = Document()
    d.add_paragraph("一、单项选择题")
    for i in range(1, n + 1):
        d.add_paragraph(f"{i}．REQ34 第{i}题（　）。")
        d.add_paragraph("A．甲    B．乙    C．丙    D．丁")
    d.save(str(path))


def docx_a(path, letters="AB"):
    d = Document()
    d.add_paragraph(f"1-{len(letters)} {letters}")
    d.save(str(path))


j = requests.post(f"{API}/api/auth/login", data={"username": "202516001", "password": "test123456"}, timeout=20).json()
h = {"Authorization": f"Bearer {j['access_token']}"}
ql = TMP / f"q_{STAMP}.docx"
al = TMP / f"a_{STAMP}.docx"
docx_q(ql, 2)
docx_a(al, "AB")

# ---------- 上传（考试试卷，带答案 → 自动建卷） ----------
def upload(qf, af, title):
    with qf.open("rb") as qh, af.open("rb") as ah:
        return requests.post(f"{API}/api/materials/my/files", headers=h,
                             files={"file": (qf.name, qh, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
                                    "answer_file": (af.name, ah, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
                             data={"subject": "gongzhuan", "type": "paper", "paper_kind": "exam", "title": title},
                             timeout=120)


r1 = upload(ql, al, f"REQ34卷_{STAMP}")
b1 = r1.json() if r1.status_code == 200 else {}
mid = b1.get("material_id")
pid = (b1.get("paper") or {}).get("paper_id")
check("P1", "上传即建卷（可考试）", r1.status_code == 200 and bool(pid), f"HTTP {r1.status_code} paper={pid}")

con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
code = con.execute("select paper_code from study_material where material_id=?", (mid,)).fetchone()
con.close()
check("P2", "资料已关联卷号（列表可见 exam_paper_id）", bool(code and code[0]), str(code))

# ---------- 去重 ----------
r2 = upload(ql, al, f"REQ34卷_{STAMP}_再传")
check("D1", "同账号重复上传 → 409", r2.status_code == 409, f"HTTP {r2.status_code} {str(r2.text)[:80]}")

# ---------- 删除 → 回收站 ----------
rd = requests.delete(f"{API}/api/materials/my/{mid}", headers=h, timeout=20)
check("D2a", "删除成功（进回收站）", rd.status_code == 200, f"HTTP {rd.status_code}")
lst = requests.get(f"{API}/api/materials", headers=h,
                   params={"subject": "gongzhuan", "scope": "mine", "page_size": 50}, timeout=20).json()
ids = [x["id"] for x in (lst.get("items") or [])]
check("D2b", "列表里已不显示", mid not in ids, f"列表 {len(ids)} 条")
rec = requests.get(f"{API}/api/materials/my/recycle", headers=h, timeout=20).json()
r_ids = [x["id"] for x in (rec.get("items") or [])]
check("D2c", "回收站里能查到", mid in r_ids, f"回收站 {len(r_ids)} 条，keep_days={rec.get('keep_days')}")
check("D2d", "保留 7 天口径", rec.get("keep_days") == 7, str(rec.get("keep_days")))

# ---------- 恢复 ----------
rr = requests.post(f"{API}/api/materials/my/{mid}/restore", headers=h, timeout=20)
lst2 = requests.get(f"{API}/api/materials", headers=h,
                    params={"subject": "gongzhuan", "scope": "mine", "page_size": 50}, timeout=20).json()
ids2 = [x["id"] for x in (lst2.get("items") or [])]
check("D3", "恢复后回到列表", rr.status_code == 200 and mid in ids2, f"HTTP {rr.status_code}")

# ---------- 改答案 ----------
al2 = TMP / f"a2_{STAMP}.docx"
docx_a(al2, "CD")   # 改答案：1=C 2=D
with al2.open("rb") as ah:
    ra = requests.post(f"{API}/api/materials/my/paper/{mid}/answers", headers=h,
                       files={"answer_file": (al2.name, ah, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
                       timeout=60)
ba = ra.json() if ra.status_code == 200 else {}
check("A1", "改答案接口成功", ra.status_code == 200 and ba.get("parsed") == 2,
      f"HTTP {ra.status_code} parsed={ba.get('parsed')} changed={ba.get('changed')}")
con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
ans = [r[0] for r in con.execute(
    "select qb.answer from paper_question_relation r join question_bank qb on qb.question_id=r.question_id "
    "where r.paper_id=? order by r.question_order", (pid,))]
con.close()
check("A2", "题目答案已更新为 C/D", ans == ["C", "D"], str(ans))

# ---------- 7 天清理 ----------
con = sqlite3.connect(DB)
cur = con.cursor()
cur.execute("update study_material set status=-1, deleted_at=? where material_id=?",
            ("2026-01-01 00:00:00", mid))
con.commit()
con.close()
rec2 = requests.get(f"{API}/api/materials/my/recycle", headers=h, timeout=20).json()
r2_ids = [x["id"] for x in (rec2.get("items") or [])]
con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
gone = con.execute("select count(*) from study_material where material_id=?", (mid,)).fetchone()[0]
con.close()
check("D4", "超 7 天自动清理", mid not in r2_ids and gone == 0,
      f"purged={rec2.get('purged')} 行仍在={gone}")

# 兜底清理（卷/题）
con = sqlite3.connect(DB)
cur = con.cursor()
if pid:
    qids = [x[0] for x in cur.execute("select question_id from paper_question_relation where paper_id=?", (pid,))]
    cur.execute("delete from paper_question_relation where paper_id=?", (pid,))
    for q in qids:
        cur.execute("delete from question_knowledge where question_id=?", (q,))
        cur.execute("delete from question_bank where question_id=?", (q,))
    cur.execute("delete from exam_paper where paper_id=?", (pid,))
cur.execute("delete from material_publish where material_id=?", (mid,))
cur.execute("delete from material_file where material_id=?", (mid,))
cur.execute("delete from study_material where material_id=?", (mid,))
con.commit()
tot = cur.execute("select count(*) from study_material").fetchone()[0]
left_req = cur.execute("select count(*) from study_material where title like 'REQ34%'").fetchone()[0]
con.close()
# 基线会因用户手工上传而变化，这里只断言"本轮测试数据"无残留
check("C1", "本轮测试数据已清理", left_req == 0, f"REQ34 残留={left_req}，资料总数={tot}")

ok = sum(1 for x in res if x)
print(f"\n合计 {ok}/{len(res)} 通过")
sys.exit(0 if ok == len(res) else 1)
