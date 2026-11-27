# -*- coding: utf-8 -*-
"""E5 回归：建卡接口必须同时返回 `material_id` 与 `id`（同值）。

为什么要有这条：其他建卡/上传接口（`/my/files`、`/my/upload`）回的字段叫 `material_id`，
而 `/my`、`/my/card` 原来只回 `id` —— 前端两种写法都得兼容，漏一处就取不到新建的资料。
本用例锁住契约；顺带验证前端依赖的其它字段没丢。

只建一条探针卡并立即删除，不留数据。
"""
import io
import sys
import time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import requests

API = "http://127.0.0.1:8001"
res = []

# 内容必须每次都不同：资料库有 sha256 去重，用固定文案第二次跑会被 409 拦
STAMP = time.strftime("%H%M%S") + f"-{int(time.time() * 1000) % 1000}"
TAG = f"E5契约探针_{STAMP}"


def check(tag, desc, ok, note=""):
    res.append(bool(ok))
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


j = requests.post(f"{API}/api/auth/login",
                  data={"username": "202516001", "password": "test123456"}, timeout=20).json()
h = {"Authorization": "Bearer " + j["access_token"]}

created = []

# ---- C1：POST /my（JSON 建卡）----
r = requests.post(f"{API}/api/materials/my", headers={**h, "Content-Type": "application/json"},
                  json={"title": TAG, "subject": "xingce", "type": "card",
                        "card_front": f"正面{STAMP}", "card_back": f"背面{STAMP}"}, timeout=30)
d = r.json() if r.status_code == 200 else {}
check("C1-1", "POST /my 返回 200", r.status_code == 200, f"HTTP {r.status_code}")
check("C1-2", "POST /my 同时含 id 与 material_id 且相等",
      d.get("id") is not None and d.get("material_id") is not None
      and d.get("id") == d.get("material_id"),
      f"id={d.get('id')} material_id={d.get('material_id')}")
check("C1-3", "POST /my 仍保留 status 字段（未破坏旧契约）",
      d.get("status") is not None, f"status={d.get('status')}")
if d.get("id"):
    created.append(d["id"])

# ---- C2：POST /my/card（multipart 建卡）----
r2 = requests.post(f"{API}/api/materials/my/card", headers=h,
                   data={"subject": "xingce", "card_front": f"E5探针正面{STAMP}",
                         "card_back": f"E5探针背面{STAMP}"}, timeout=30)
d2 = r2.json() if r2.status_code == 200 else {}
check("C2-1", "POST /my/card 返回 200", r2.status_code == 200,
      f"HTTP {r2.status_code} {d2.get('detail') if r2.status_code != 200 else ''}")
check("C2-2", "POST /my/card 同时含 id 与 material_id 且相等",
      d2.get("id") is not None and d2.get("material_id") is not None
      and d2.get("id") == d2.get("material_id"),
      f"id={d2.get('id')} material_id={d2.get('material_id')}")
check("C2-3", "/my/card 其余字段未丢（subject/title/category）",
      all(k in d2 for k in ("subject", "title", "category")),
      f"键={sorted(d2.keys())[:8]}")
if d2.get("id"):
    created.append(d2["id"])

# ---- 清理 ----
left = 0
for mid in created:
    dr = requests.delete(f"{API}/api/materials/my/{mid}", headers=h, timeout=20)
    if dr.status_code != 200:
        left += 1

# ★ 关键：`DELETE /api/materials/my/{id}` 只是**软删**（写 deleted_at，进回收站保留 7 天）。
#   如果不补一步硬删，每跑一次本用例就往用户回收站留 2 条"E5探针"，越积越多
#   —— 实测跑几次后 materials 从 154 涨到 162，回收站里全是探针。
#   这里按本轮唯一 TAG 精确硬删（只认自己刚建的标题，不碰任何其它数据）。
import os
import sqlite3

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
DB = os.path.join(ROOT, "backend", "data", "question_bank.db")
purged = 0
try:
    con = sqlite3.connect(DB)
    cur = con.cursor()
    ids = [r[0] for r in cur.execute(
        "select material_id from study_material where title like ? "
        "and status=-1 and deleted_at is not null", (f"%{STAMP}%",))]
    for mid in ids:
        cur.execute("delete from material_file where material_id=?", (mid,))
        cur.execute("delete from material_publish where material_id=?", (mid,))
        cur.execute("delete from study_material where material_id=?", (mid,))
        purged += 1
    con.commit()
    con.close()
except Exception as e:  # noqa: BLE001
    print(f"   硬删探针失败（不影响断言，仅留痕）：{e}")

check("C3", "探针数据已彻底清理（软删 + 硬删回收站残留）",
      left == 0 and purged == len(created),
      f"软删 {len(created)} 条失败 {left}；硬删 {purged} 条")

print(f"\n合计 {sum(res)}/{len(res)} 通过")
sys.exit(0 if sum(res) == len(res) else 1)
