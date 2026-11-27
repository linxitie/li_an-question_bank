# -*- coding: utf-8 -*-
"""Task 2（D81）回归：回收站**真定时**清理 + 历史行不参与清理。

P1 跨账号清理函数 `_purge_expired_recycle_all()`：
    · 8 天前删除的行 → 被删
    · 1 天前 / 未满 7 天（6 天 23 小时）→ 保留
    · `deleted_at` 为空的历史行 → **永不清理**（用户要求保留）
    （注：SQLite 存秒级时间，用"正好 7 天"做边界会被秒截断影响，故用 6 天 23 小时判"不足 7 天"）
P2 调度器注册了 `material_recycle_purge`（每日 03:00）。
P3 `/my/recycle` 返回 `legacy=true`（历史行，前端显示「历史资料 · 不参与自动清理」）。
"""
import os
import sqlite3
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[3]
# 坑：`settings.DATABASE_URL = sqlite:///./data/question_bank.db` 是**相对 cwd** 的。
# 直接 import app.* 而不切目录，会连到仓库根下那份 2026-11-13 的旧库（连 visibility 列都没有）。
# uvicorn 是从 backend/ 启动的，所以这里也要切到 backend/ 再 import。
os.chdir(ROOT / "backend")
sys.path.insert(0, str(ROOT / "backend"))
DB = (ROOT / "backend/data/question_bank.db").as_posix()
STAMP = time.strftime("%H%M%S")
res = []


def check(tag, desc, ok, note=""):
    res.append(bool(ok))
    print(("  [OK]" if ok else "  [NG]"), tag, desc, "|", note)


# ---------- 造回收站数据（私有、owner=3） ----------
con = sqlite3.connect(DB)
cur = con.cursor()
stale = cur.execute("select count(*) from study_material where title like 'PURGE%'").fetchone()[0]
if stale:
    cur.execute("delete from study_material where title like 'PURGE%'")
    con.commit()
    print(f"预清理上一轮残留 {stale} 行")

now = datetime.now()
cases = [
    (f"PURGE8D_{STAMP}", now - timedelta(days=8), "应被清理"),
    (f"PURGE1D_{STAMP}", now - timedelta(days=1), "应保留"),
    (f"PURGE6D_{STAMP}", now - timedelta(days=7) + timedelta(minutes=1), "应保留（未满 7 天）"),
]
ids = {}
for title, dt, _note in cases:
    cur.execute("insert into study_material (subject,type,title,status,visibility,owner_id,creator_id,"
                "difficulty,read_time,deleted_at,list_time) "
                "values ('gongzhuan','card',?, -1,'private',3,3,1,2,?,datetime('now'))",
                (title, dt.strftime("%Y-%m-%d %H:%M:%S")))
    ids[title] = cur.lastrowid
cur.execute("insert into study_material (subject,type,title,status,visibility,owner_id,creator_id,"
            "difficulty,read_time,deleted_at,list_time) "
            "values ('gongzhuan','card',?,-1,'private',3,3,1,2,NULL,datetime('now'))",
            (f"PURGELEGACY_{STAMP}",))
ids[f"PURGELEGACY_{STAMP}"] = cur.lastrowid
con.commit()
con.close()
print("造数:", ids)

# ---------- P1 直接调服务函数 ----------
from app.core.database import SessionLocal  # noqa: E402
from app.api.v1.library.materials import _purge_expired_recycle_all, RECYCLE_KEEP_DAYS  # noqa: E402

db = SessionLocal()
try:
    n = _purge_expired_recycle_all(db)
finally:
    db.close()

con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
alive = {r[0] for r in con.execute("select title from study_material where title like ?", (f"PURGE%{STAMP}%",))}
con.close()
check("P1", "8 天前的行被清掉", cases[0][0] not in alive, f"清理 {n} 条；存活={sorted(x[:12] for x in alive)}")
check("P2", "1 天前的行保留", cases[1][0] in alive, cases[1][0])
check("P3", "未满 7 天的行保留（严格小于才删）", cases[2][0] in alive, f"keep_days={RECYCLE_KEEP_DAYS}")
check("P4", "deleted_at 为空的历史行永不清理", f"PURGELEGACY_{STAMP}" in alive, "历史行仍在")

# ---------- P2 调度器注册 ----------
import app.services.scheduler as sched_mod  # noqa: E402

sched_mod.init_scheduler()
job = sched_mod.scheduler.get_job("material_recycle_purge")
check("P5", "调度器已注册 material_recycle_purge（每日 03:00）", job is not None,
      f"trigger={getattr(job, 'trigger', None)}")

# ---------- P3 /my/recycle 的 legacy 标记 ----------
import requests  # noqa: E402

API = "http://127.0.0.1:8001"
j = requests.post(f"{API}/api/auth/login", data={"username": "202516001", "password": "test123456"}, timeout=20).json()
h = {"Authorization": "Bearer " + j["access_token"]}
rc = requests.get(f"{API}/api/materials/my/recycle", headers=h, timeout=20).json()
mine = [it for it in rc.get("items", []) if str(it.get("title", "")).startswith("PURGE")]
lg = [it for it in mine if it.get("legacy")]
check("P6", "回收站接口给历史行打 legacy=true", bool(lg) and all(it.get("deleted_at") in (None, "") for it in lg),
      f"legacy 条目={len(lg)}/{len(mine)}")

# ---------- 清理 ----------
con = sqlite3.connect(DB)
cur = con.cursor()
cur.execute("delete from study_material where title like ?", (f"PURGE%{STAMP}%",))
con.commit()
left = cur.execute("select count(*) from study_material where title like ?", (f"PURGE%{STAMP}%",)).fetchone()[0]
total = cur.execute("select count(*) from study_material").fetchone()[0]
con.close()
check("C1", "测试数据已清理", left == 0, f"残留={left} materials={total}")

ok = sum(res)
print(f"\n合计 {ok}/{len(res)} 通过")
sys.exit(0 if ok == len(res) else 1)
