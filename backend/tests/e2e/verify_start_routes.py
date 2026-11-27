# -*- coding: utf-8 -*-
"""实测两条 start 路由（这才是学生真点的那个）。

· 新路由 POST /api/exams/start?paper_id=N&exam_type=SELF_TEST  ← 学生端试卷列表「开始考试」用的
· 旧路由 POST /api/exams/{paper_id}/start                     ← 资料页「进入考试」用的
两条都要通，且都要能取到题。
"""
import io
import os
import sqlite3
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import requests

API = "http://127.0.0.1:8001"
# 本脚本位于 backend/tests/e2e/ → 上四级是仓库根；DB 用绝对路径，不依赖 cwd
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
DB = os.path.join(ROOT, "backend", "data", "question_bank.db")

j = requests.post(f"{API}/api/auth/login",
                  data={"username": "202516001", "password": "test123456"}, timeout=20).json()
h = {"Authorization": "Bearer " + j["access_token"]}

c = sqlite3.connect(DB)
# 开跑前记录「已存在的 record_id 全集」，跑完只删不在集合里的 —— 绝不能用 >= max：
# max 那条本身可能是历史记录（2026-11-27 因此两次误删用户 11-25 的完成记录）。
ids_before = {r[0] for r in c.execute("select record_id from exam_record")}
c.close()
print(f"开测前 record 数 = {len(ids_before)}\n")

res = []


def check(tag, desc, ok, note=""):
    res.append(bool(ok))
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


# ---- 新路由：学生端试卷列表「开始考试」----
print("=== POST /api/exams/start?paper_id=10 （新路由，之前 500）===")
r = requests.post(f"{API}/api/exams/start", headers=h,
                  params={"paper_id": 10, "exam_type": "SELF_TEST"}, timeout=30)
print(f"HTTP {r.status_code}")
body = r.json() if r.status_code == 200 else {}
print(f"响应键: {list(body.keys())}")
check("S1", "新路由 /start 不再 500", r.status_code == 200,
      f"HTTP {r.status_code} {r.text[:120] if r.status_code != 200 else ''}")
if r.status_code == 200:
    qs = body.get("questions") or []
    check("S2", "新路由返回题目列表", len(qs) > 0, f"题数={len(qs)}")
    check("S3", "新路由返回 exam_id", bool(body.get("exam_id")), f"exam_id={body.get('exam_id')}")

# ---- 旧路由：资料页「进入考试」----
print("\n=== POST /api/exams/12/start （旧路由，对照）===")
r2 = requests.post(f"{API}/api/exams/12/start", headers=h, timeout=30)
print(f"HTTP {r2.status_code}（12 是已停用卷，预期 400 说明闸门仍在）")
check("S4", "旧路由对停用卷仍被正确拦下（400 而非 500）", r2.status_code == 400,
      f"HTTP {r2.status_code}")

# ---- 清理本次新产生的记录 ----
c = sqlite3.connect(DB)
cur = c.cursor()
rows = [r for r in cur.execute("select record_id,paper_id from exam_record")
        if r[0] not in ids_before]
for rid, pid in rows:
    cur.execute("delete from exam_answer_detail where record_id=?", (rid,))
    cur.execute("delete from exam_record where record_id=?", (rid,))
c.commit()
n = cur.execute("select count(*) from exam_record").fetchone()[0]
c.close()
print(f"\n已清理本次记录 {rows}；exam_record 总数={n}（应与开测前一致）")

print(f"\n合计 {sum(res)}/{len(res)} 通过")
sys.exit(0 if sum(res) == len(res) else 1)
