"""把存量金句重映射到 8 类（默认 dry-run）。

用法：
  cd backend && python scripts/taxonomy/apply_quote_categories.py
  cd backend && python scripts/taxonomy/apply_quote_categories.py --apply

--apply 会先用 sqlite3.backup 备份，再在单个事务里更新。
只改 essay_quote.category，不碰 quote_id 与收藏关系。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
DB_PATH = BACKEND_ROOT / "data" / "question_bank.db"
BACKUP_DIR = BACKEND_ROOT / "data" / "backups"
MAP_PATH = REPO_ROOT / "docs" / "design" / "quote_category_map_v1.json"

if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services.taxonomy.quote_taxonomy import (  # noqa: E402
    QUOTE_CATEGORIES,
    classify_quote,
)


def build_map(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "select quote_id, category, source, author, content, status "
        "from essay_quote order by quote_id"
    ).fetchall()
    result = []
    for quote_id, old, source, author, body, status in rows:
        new, reason = classify_quote(body, source, author, old)
        result.append({
            "quote_id": int(quote_id),
            "old": old or "",
            "new": new,
            "reason": reason,
            "status": int(status or 0),
        })
    return result


def validate(items: list[dict]) -> None:
    active = [it for it in items if it["status"] == 1]
    if not active:
        raise SystemExit("没有 status=1 的金句，拒绝执行")
    bad = [it for it in active if it["new"] not in QUOTE_CATEGORIES]
    if bad:
        raise SystemExit(f"存在白名单外分类：{bad[:3]}")
    if len({it["quote_id"] for it in items}) != len(items):
        raise SystemExit("quote_id 重复")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(str(DB_PATH))
    try:
        items = build_map(conn)
        validate(items)
        dist = Counter(it["new"] for it in items if it["status"] == 1)
        print(f"total={len(items)} active={sum(1 for it in items if it['status'] == 1)}")
        print("active_dist=" + json.dumps(dict(dist), ensure_ascii=False))

        MAP_PATH.parent.mkdir(parents=True, exist_ok=True)
        MAP_PATH.write_text(
            json.dumps({
                "generated_at": datetime.now().isoformat(timespec="seconds"),
                "db": str(DB_PATH),
                "categories": QUOTE_CATEGORIES,
                "items": items,
            }, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"map_written={MAP_PATH}")

        if not args.apply:
            print("dry-run：未写数据库。确认分布后加 --apply。")
            return

        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = BACKUP_DIR / f"question_bank_pre_quote_map_{stamp}.db"
        dst = sqlite3.connect(str(backup_path))
        with dst:
            conn.backup(dst)
        dst.close()
        print(f"backup={backup_path}")

        with conn:
            conn.executemany(
                "update essay_quote set category = ? where quote_id = ?",
                [(it["new"], it["quote_id"]) for it in items],
            )
        left = conn.execute(
            "select count(*) from essay_quote where status = 1 and "
            "(category is null or category = '')"
        ).fetchone()[0]
        total_active = conn.execute(
            "select count(*) from essay_quote where status = 1"
        ).fetchone()[0]
        print(f"applied total={len(items)} active={total_active} empty_active={left}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
