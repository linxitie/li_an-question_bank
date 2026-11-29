# -*- coding: utf-8 -*-
"""回归：DELETE /my/{id} 必须是唯一实现 —— 写 deleted_at、返回 keep_days/note、可恢复。

背景（2026-11-26）：materials.py 里曾有两条同路径同方法的 DELETE /my/{material_id}，
FastAPI 只认先注册的那条，于是 deleted_at 恒为 NULL、回收站 7 天清理永不触发。
"""
import sys
import time

import requests

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

API = "http://127.0.0.1:8001"
res = []


def check(tag, desc, ok, note=""):
    res.append(bool(ok))
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


j = requests.post(f"{API}/api/auth/login", data={"username": "202516001", "password": "test123456"}, timeout=20).json()
h = {"Authorization": "Bearer " + j["access_token"]}
T = "PROBE_DEL_" + time.strftime("%H%M%S")
mid = requests.post(f"{API}/api/materials/my",
                    json={"title": T, "card_front": T, "card_back": "x", "subject": "gongzhuan", "type": "card"},
                    headers=h, timeout=30).json().get("id")
print("探针资料 id =", mid)

d = requests.delete(f"{API}/api/materials/my/{mid}", headers=h, timeout=20).json()
check("D1", "DELETE 返回 keep_days=7", d.get("keep_days") == 7, str(d)[:80])
check("D2", "DELETE 返回人话 note", "回收站" in (d.get("note") or ""), d.get("note") or "")

rc = requests.get(f"{API}/api/materials/my/recycle", headers=h, timeout=20).json()
item = next((x for x in rc.get("items", []) if x["id"] == mid), None)
check("D3", "回收站条目带 deleted_at", bool(item and item.get("deleted_at")),
      f"{item.get('deleted_at')} · 还剩 {item.get('days_left')} 天" if item else "未出现")

back = requests.post(f"{API}/api/materials/my/{mid}/restore", headers=h, timeout=20).json()
in_list = requests.get(f"{API}/api/materials/my?type=card&page_size=200", headers=h, timeout=20).json()
titles = str(in_list)
check("D4", "恢复后回到「我的」列表", back.get("ok") and T in titles, back.get("note") or str(back)[:60])

# 收尾：再删一次并物理清理（避免探针留在用户回收站里）
requests.delete(f"{API}/api/materials/my/{mid}", headers=h, timeout=20)
import sqlite3
from pathlib import Path
db = (Path(__file__).resolve().parents[3] / "backend/data/question_bank.db").as_posix()
con = sqlite3.connect(db)
con.execute("delete from material_publish where material_id=?", (mid,))
con.execute("delete from material_file where material_id=?", (mid,))
con.execute("delete from study_material where material_id=?", (mid,))
con.commit()
left = con.execute("select count(*) from study_material where title like 'PROBE%'").fetchone()[0]
con.close()
check("C1", "探针已清理", left == 0, f"残留={left}")

ok = sum(res)
print(f"\n合计 {ok}/{len(res)} 通过")
sys.exit(0 if ok == len(res) else 1)
