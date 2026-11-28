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

# ---- 旧路由：错误处理仍然正确 ----
# 原本用 paper 12（广西卷）当"已停用"样本，但它 2026-11-27 补完答案后已重新开考，
# 再断言 400 会假失败。这里改用**不存在的卷号**，它不依赖任何数据状态：
# 应当稳定返回 404（业务错误），而不是 500（未捕获异常）。
print("\n=== POST /api/exams/999999/start （旧路由，不存在的卷）===")
r2 = requests.post(f"{API}/api/exams/999999/start", headers=h, timeout=30)
print(f"HTTP {r2.status_code}（预期 404，说明错误被正确分类、没漏成 500）")
check("S4", "旧路由对不存在的卷返回 404 而非 500", r2.status_code == 404,
      f"HTTP {r2.status_code}")

# 附加：广西卷（已补答案并开考）旧路由应可进
r2b = requests.post(f"{API}/api/exams/12/start", headers=h, timeout=30)
check("S4b", "广西卷（补答案后已开考）旧路由可进", r2b.status_code == 200,
      f"HTTP {r2b.status_code} {r2b.json().get('detail') if r2b.status_code != 200 else ''}")

# ---- 自建私有卷必须"不限次数"（2026-11-27 修）----
# 背景：私有卷建卷时没设 max_attempts → 落库默认 1；旧路由按「历史记录总数」拦，
# 用户考过 2 次后手机端（走旧路由）报「已达到最大答题次数(1次)」，
# 而试卷列表走新路由不拦 → 表现为「电脑能进、手机进不去」。
# 判据说明：不能设成 NULL —— `PaperListResponse.max_attempts` 是非空 int，
# NULL 会让 `GET /api/papers/list` 500（实测整个试卷列表变成「暂无已发布的试卷」）。
# 所以口径是「>= 100」这种足够大的数，等价于不限次数。
print("\n=== 自建私有卷的作答次数限制 ===")
c0 = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
mine = c0.execute(
    "select paper_id,paper_code,max_attempts from exam_paper where paper_code like 'MY-%' "
    "order by paper_id").fetchall()
null_cnt = c0.execute("select count(*) from exam_paper where max_attempts is null").fetchone()[0]
c0.close()
bad = [(p[0], p[1], p[2]) for p in mine if p[2] is None or p[2] < 100]
check("S5", "自建私有卷不限次数（max_attempts >= 100 且全库无 NULL）",
      not bad and null_cnt == 0,
      f"共 {len(mine)} 套自建卷；违规={bad}；全库 NULL={null_cnt}" if (bad or null_cnt)
      else f"共 {len(mine)} 套，均不限次数（全库无 NULL）")

# 旧路由对「已考过两次」的私有卷仍应放行（不再报已达最大次数）
if mine:
    # 2026-11-28：私有卷里已经有「待补答案」的（exam_open=0），旧路由会按设计拦住，
    # 不能再拿"最后一本私有卷"当样本。这里挑一套**可开考**的私有卷。
    c0 = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    ready = [x[0] for x in c0.execute(
        "select paper_id from exam_paper where paper_code like 'MY-%' and exam_open=1 "
        "and coalesce(description,'') not like '%待补答案%' order by paper_id")]
    c0.close()
    if ready:
        pid_my = ready[-1]
        r3 = requests.post(f"{API}/api/exams/{pid_my}/start", headers=h, timeout=30)
        check("S6", f"旧路由对可开考的私有卷 paper {pid_my} 仍可进入",
              r3.status_code == 200,
              f"HTTP {r3.status_code} {r3.json().get('detail') if r3.status_code != 200 else ''}")
    else:
        check("S6", "旧路由对可开考的私有卷仍可进入（当前没有可开考私有卷，跳过）", True, "skip")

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
