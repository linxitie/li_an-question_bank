# -*- coding: utf-8 -*-
"""回归：试卷详情的三种 mode 都必须 200，且 exam 模式**不得**泄露答案。

2026-11-27 修：`mode=exam` 原本 500 —— 该模式会 pop 掉 answer/answer_analysis，
而 `QuestionResponse.answer` 声明为必填 str → pydantic 校验失败。
把 answer 改为 Optional 后恢复。本用例锁住：
  · preview / exam / 默认 三种模式都 200
  · exam 模式里所有题的 answer 为 null（不能把答案发给学生）
  · preview 模式里至少有题带答案（否则说明"隐藏"过头了）
"""
import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import requests

# 本脚本位于 backend/tests/e2e/ → parents[3] 是仓库根
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
API = "http://127.0.0.1:8001"
PAPER = 16          # 用户的 2016 联考卷（100 题，答案齐全）

res = []


def check(tag, desc, ok, note=""):
    res.append(bool(ok))
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


j = requests.post(f"{API}/api/auth/login",
                  data={"username": "202516001", "password": "test123456"}, timeout=20).json()
h = {"Authorization": "Bearer " + j["access_token"]}

for mode, tag in ((None, "M1"), ("preview", "M2"), ("exam", "M3")):
    params = {} if mode is None else {"mode": mode}
    r = requests.get(f"{API}/api/papers/{PAPER}", headers=h, params=params, timeout=30)
    check(tag, f"GET /api/papers/{PAPER} mode={mode or '(默认)'} 返回 200",
          r.status_code == 200,
          f"HTTP {r.status_code} {r.text[:90] if r.status_code != 200 else ''}")
    if mode == "exam" and r.status_code == 200:
        qs = (r.json() or {}).get("questions") or []
        leaked = [q.get("question_id") for q in qs if (q.get("answer") or "").strip()]
        check("M4", "exam 模式不泄露任何答案", not leaked,
              f"题数={len(qs)} 泄露={leaked[:5]}" if leaked else f"题数={len(qs)}，答案全为 null")
    if mode == "preview" and r.status_code == 200:
        qs = (r.json() or {}).get("questions") or []
        with_ans = [q for q in qs if (q.get("answer") or "").strip()]
        check("M5", "preview 模式仍带答案（没有隐藏过头）", len(with_ans) > 0,
              f"题数={len(qs)} 带答案={len(with_ans)}")

print(f"\n合计 {sum(res)}/{len(res)} 通过")
sys.exit(0 if sum(res) == len(res) else 1)
