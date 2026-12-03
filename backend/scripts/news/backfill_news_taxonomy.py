"""新闻 2.0 业务类/地域回填。

用法（在 backend 目录执行）：
  python scripts/news/backfill_news_taxonomy.py                 # dry-run + 200 条抽样
  python scripts/news/backfill_news_taxonomy.py --apply         # 备份后写库
  python scripts/news/backfill_news_taxonomy.py --revert BATCH  # 按审计回滚
"""
from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import settings  # noqa: E402
from app.services.news_taxonomy_v2 import BUSINESS_CATEGORIES, classify_news  # noqa: E402


def _db_path() -> Path:
    raw = Path(settings.SQLITE_PATH)
    return raw if raw.is_absolute() else (BACKEND_DIR / raw)


def _backup(db_path: Path) -> Path:
    out_dir = BACKEND_DIR / "data" / "backups"
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"question_bank_pre_news_taxonomy_{datetime.now():%Y%m%d_%H%M%S}.db"
    src = sqlite3.connect(str(db_path))
    dst = sqlite3.connect(str(target))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return target


def _ensure_audit(conn: sqlite3.Connection) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS news_taxonomy_audit (
            audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
            batch_id TEXT NOT NULL,
            news_id INTEGER NOT NULL,
            old_business TEXT,
            new_business TEXT,
            old_region TEXT,
            new_region TEXT,
            old_region_level TEXT,
            new_region_level TEXT,
            tier TEXT,
            confidence REAL,
            reason TEXT,
            created_at TEXT
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS ix_news_audit_batch ON news_taxonomy_audit(batch_id)")


def _load_rows(conn: sqlite3.Connection):
    return conn.execute(
        "SELECT news_id,title,summary,content,source,category_code,business_category,region,region_level,region_code "
        "FROM news_article ORDER BY news_id"
    ).fetchall()


def build_plan(rows):
    plan = []
    for (nid, title, summary, content, source, old_code,
         old_business, old_region, old_level, region_code) in rows:
        result = classify_news(title or "", summary or "", content or "", source or "",
                               old_code or "", region_code)
        plan.append({
            "news_id": nid,
            "old_business": old_business,
            "old_region": old_region,
            "old_region_level": old_level,
            "new_business": result["business_category"],
            "new_region": result["region"],
            "new_region_level": result["region_level"],
            "tier": result["tier"],
            "confidence": result["confidence"],
            "reason": result["reason"],
            "title": (title or "")[:80],
        })
    return plan


def _write_report(plan, batch_id):
    out_dir = BACKEND_DIR.parent / "docs" / "design"
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "news_taxonomy_backfill_report_v1.json"
    json_path.write_text(json.dumps({
        "batch_id": batch_id,
        "total": len(plan),
        "business": dict(Counter(p["new_business"] for p in plan)),
        "region_level": dict(Counter(p["new_region_level"] for p in plan)),
        "review": sum(1 for p in plan if p["tier"] == "review"),
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    # 分层抽样：每类最多 40 条，供 400 条金标准人工复核。
    seen = Counter()
    sample = []
    for p in plan:
        if seen[p["new_business"]] >= 40:
            continue
        seen[p["new_business"]] += 1
        sample.append({
            "news_id": p["news_id"],
            "title": p["title"],
            "business_category": p["new_business"],
            "region": p["new_region"],
            "region_level": p["new_region_level"],
            "confidence": p["confidence"],
            "人工判定_业务类": "",
            "人工判定_地域": "",
            "备注": "",
        })
    csv_path = out_dir / "新闻分类金标准_v1.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(sample[0].keys()) if sample else [])
        writer.writeheader()
        writer.writerows(sample)
    return json_path, csv_path, len(sample)


def apply_plan(db_path: Path, batch_id: str) -> None:
    conn = sqlite3.connect(str(db_path), timeout=60)
    conn.execute("PRAGMA busy_timeout=60000")
    try:
        print("开始写入：建审计表", flush=True)
        _ensure_audit(conn)
        rows = _load_rows(conn)
        print(f"读取 {len(rows)} 条，开始分类", flush=True)
        plan = build_plan(rows)
        print(f"分类完成：{len(plan)} 条，开始事务", flush=True)
        now = datetime.now().isoformat(timespec="seconds")
        with conn:
            for offset in range(0, len(plan), 200):
                chunk = plan[offset:offset + 200]
                for i, p in enumerate(chunk, 1):
                    conn.execute(
                        "UPDATE news_article SET business_category=?, region=?, region_level=? WHERE news_id=?",
                        (p["new_business"], p["new_region"], p["new_region_level"], p["news_id"]),
                    )
                    conn.execute(
                        """INSERT INTO news_taxonomy_audit
                        (batch_id,news_id,old_business,new_business,old_region,new_region,
                         old_region_level,new_region_level,tier,confidence,reason,created_at)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (batch_id, p["news_id"], p["old_business"], p["new_business"],
                         p["old_region"], p["new_region"], p["old_region_level"],
                         p["new_region_level"], p["tier"], p["confidence"], p["reason"], now),
                    )
                print(f"已写入 {offset + len(chunk)} 条", flush=True)
    finally:
        conn.close()


def revert(db_path: Path, batch_id: str) -> int:
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute(
            "SELECT news_id,old_business,old_region,old_region_level FROM news_taxonomy_audit WHERE batch_id=?",
            (batch_id,),
        ).fetchall()
        with conn:
            for nid, ob, orr, ol in rows:
                conn.execute(
                    "UPDATE news_article SET business_category=?, region=?, region_level=? WHERE news_id=?",
                    (ob, orr, ol, nid),
                )
            conn.execute("DELETE FROM news_taxonomy_audit WHERE batch_id=?", (batch_id,))
        return len(rows)
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--revert", default="")
    parser.add_argument("--skip-backup", action="store_true", help="使用已有备份，不再复制 445MB 主库")
    args = parser.parse_args()
    db_path = _db_path()
    if not db_path.exists():
        print(f"数据库不存在：{db_path}")
        return 2
    if args.revert:
        n = revert(db_path, args.revert)
        print(f"已回滚 {n} 条（batch={args.revert}）")
        return 0

    conn = sqlite3.connect(str(db_path))
    try:
        plan = build_plan(_load_rows(conn))
    finally:
        conn.close()

    batch_id = "news-v2-" + datetime.now().strftime("%Y%m%d-%H%M%S")
    business = Counter(p["new_business"] for p in plan)
    levels = Counter(p["new_region_level"] for p in plan)
    print(f"总数 {len(plan)}")
    print("业务类", dict(business))
    print("地域层级", dict(levels))
    missing = [p for p in plan if not p["new_business"] or not p["new_region"]]
    print("空分类", len(missing))
    print("抽样", *[f'{p["news_id"]}:{p["new_business"]}/{p["new_region"]}' for p in plan[:8]], sep="\n  ")

    if not args.apply:
        print("dry-run：未写库。加 --apply 执行。")
        return 0
    if not args.skip_backup:
        backup = _backup(db_path)
        print(f"备份：{backup}", flush=True)
    else:
        print("跳过备份（--skip-backup）", flush=True)
    apply_plan(db_path, batch_id)
    json_path, csv_path, n = _write_report(plan, batch_id)
    print(f"已回填 {len(plan)} 条，batch={batch_id}")
    print(f"报告：{json_path}")
    print(f"金标准样本 {n} 条：{csv_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
