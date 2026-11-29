# -*- coding: utf-8 -*-
"""
收藏卡指标迁移：阅读时长 + 笔记数（幂等）

新增列：
  news_read.reading_seconds       新闻累计阅读时长（秒）
  favorite_question.reading_seconds / note_count
  news_favorite.reading_seconds / note_count

设计要点：
  1. 先 sqlite3.backup() 全库备份，再 ALTER；WAL 模式下不能只复制主库。
  2. 仅 ADD COLUMN，不改既有列；默认 0，旧数据回填由聚合查询完成。
  3. 回填不覆盖已大于 0 的缓存值，避免重复执行把新数据冲掉。
  4. 幂等：PRAGMA table_info 已存在则跳过建列。

用法：
  cd backend
  python scripts/migrate/migrate_favorite_card_metrics.py --dry-run
  python scripts/migrate/migrate_favorite_card_metrics.py --apply
"""
import argparse
import os
import sqlite3
from datetime import datetime

_HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(_HERE, "..", "..", "data", "question_bank.db")
BACKUP_DIR = os.path.join(_HERE, "..", "..", "data", "backups")

NEW_COLUMNS = [
    ("news_read", "reading_seconds", "INTEGER NOT NULL DEFAULT 0", "新闻累计阅读时长（秒）"),
    ("favorite_question", "reading_seconds", "INTEGER NOT NULL DEFAULT 0", "题目累计作答时长（秒）"),
    ("favorite_question", "note_count", "INTEGER NOT NULL DEFAULT 0", "该题笔记数"),
    ("news_favorite", "reading_seconds", "INTEGER NOT NULL DEFAULT 0", "新闻累计阅读时长（秒）"),
    ("news_favorite", "note_count", "INTEGER NOT NULL DEFAULT 0", "该新闻笔记数"),
]

BACKFILL = {
    "favorite_question_reading": """
        UPDATE favorite_question
           SET reading_seconds = COALESCE((
                SELECT SUM(pr.time_spent) FROM practice_record pr
                 WHERE pr.user_id = favorite_question.user_id
                   AND pr.question_id = favorite_question.question_id
           ), 0)
         WHERE reading_seconds = 0
    """,
    "favorite_question_notes": """
        UPDATE favorite_question
           SET note_count = (
                SELECT COUNT(*) FROM question_note qn
                 WHERE qn.user_id = favorite_question.user_id
                   AND qn.question_id = favorite_question.question_id
           )
    """,
    "news_favorite_reading": """
        UPDATE news_favorite
           SET reading_seconds = COALESCE((
                SELECT nr.reading_seconds FROM news_read nr
                 WHERE nr.user_id = news_favorite.user_id
                   AND nr.news_id = news_favorite.news_id
           ), 0)
         WHERE reading_seconds = 0
    """,
    "news_favorite_notes": """
        UPDATE news_favorite
           SET note_count = (
                SELECT COUNT(*) FROM news_note nn
                 WHERE nn.user_id = news_favorite.user_id
                   AND nn.news_id = news_favorite.news_id
           )
    """,
}


def table_exists(conn, table):
    row = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    return row is not None


def columns(conn, table):
    return {row[1] for row in conn.execute("PRAGMA table_info(%s)" % table).fetchall()}


def backup(db_path):
    os.makedirs(BACKUP_DIR, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = os.path.join(BACKUP_DIR, "question_bank_pre_fav_metrics_%s.db" % stamp)
    src = sqlite3.connect(db_path)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
        dst.commit()
    finally:
        dst.close()
        src.close()
    return target


def main():
    parser = argparse.ArgumentParser(description="收藏卡指标迁移（幂等）")
    parser.add_argument("--apply", action="store_true", help="实际执行；缺省为 dry-run")
    parser.add_argument("--dry-run", action="store_true", help="显式预览（与缺省行为一致）")
    parser.add_argument("--db", default=DB_PATH)
    args = parser.parse_args()
    db_path = os.path.abspath(args.db)
    if not os.path.exists(db_path):
        print("[错误] 数据库不存在: %s" % db_path)
        return 1

    print("=" * 68)
    print("收藏卡指标迁移 · %s" % ("执行" if args.apply else "预览(dry-run)"))
    print("数据库: %s" % db_path)
    print("=" * 68)

    if args.apply:
        saved = backup(db_path)
        print("[备份] %s" % saved)

    conn = sqlite3.connect(db_path)
    try:
        for table, _, _, _ in NEW_COLUMNS:
            if not table_exists(conn, table):
                print("[错误] 表 %s 不存在" % table)
                return 1

        added = []
        for table, col, ddl, comment in NEW_COLUMNS:
            if col in columns(conn, table):
                print("  [跳过] %s.%s 已存在 —— %s" % (table, col, comment))
                continue
            sql = "ALTER TABLE %s ADD COLUMN %s %s" % (table, col, ddl)
            print("  [新增] %s" % sql)
            if args.apply:
                conn.execute(sql)
                added.append((table, col))
            else:
                print("         (dry-run 未执行)")

        if args.apply:
            for name, sql in BACKFILL.items():
                cur = conn.execute(sql)
                print("  [回填] %-28s 影响 %d 行" % (name, cur.rowcount))
            conn.commit()

            for table, col, _, _ in NEW_COLUMNS:
                if col not in columns(conn, table):
                    print("[失败] 迁移后仍缺列 %s.%s" % (table, col))
                    return 1
            sample = conn.execute(
                "SELECT fav_id, reading_seconds, note_count FROM favorite_question ORDER BY fav_id LIMIT 3"
            ).fetchall()
            print("[校验] favorite_question 抽样: %s" % sample)
            print("[完成] 新增 %d 列" % len(added))
        else:
            print("-" * 68)
            print("[预览完成] 未做任何改动；确认后加 --apply。")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
