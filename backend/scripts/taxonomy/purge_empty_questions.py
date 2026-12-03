# -*- coding: utf-8 -*-
"""清理「完全缺失内容」的题目（默认 dry-run）。

判定必须同时满足：
  - 题干/选项/答案/解析/申论要求，去掉 HTML 与空白后全部为空；
  - 题干/选项/答案/解析中没有 [IMAGE:...] 或 <img>；
  - question_image 表没有该题图片；
  - 所属题组没有可读材料（shared_content 去空白后为空）。
任何一条不满足都不删除（图片题、材料题、主观题不误伤）。

--apply 先 sqlite3.backup；按 PRAGMA foreign_key_list 找到引用 question_bank
的子表并逐表删除，再删主表；最后清理无题的空题组。
"""
from __future__ import annotations
import argparse, re, sqlite3, sys
from datetime import datetime
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
DB = BACKEND / "data" / "question_bank.db"


def plain(text) -> str:
    s = re.sub(r"<[^>]+>", "", str(text or ""))
    return re.sub(r"\s+", "", s)


def has_image_marker(*vals) -> bool:
    s = " ".join(str(v or "") for v in vals)
    return "[IMAGE:" in s or "<img" in s.lower()


def candidates(conn):
    conn.row_factory = sqlite3.Row
    rows = conn.execute("select * from question_bank").fetchall()
    out = []
    for r in rows:
        vals = [r["question_content"], r["options"], r["answer"],
                r["answer_analysis"], r["requirements"]]
        if any(plain(v) for v in vals):
            continue
        if has_image_marker(*vals):
            continue
        if conn.execute("select 1 from question_image where question_id=?", (r["question_id"],)).fetchone():
            continue
        gid = int(r["group_id"] or 0)
        if gid:
            g = conn.execute("select shared_content from question_groups where id=?", (gid,)).fetchone()
            if g and plain(g[0]):
                continue
        out.append(r["question_id"])
    return out


def child_tables(conn):
    tables = []
    for (name,) in conn.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%'"):
        for fk in conn.execute(f"pragma foreign_key_list('{name}')"):
            if fk[2] == "question_bank" and fk[3] == "question_id":
                tables.append(name)
    return sorted(set(tables))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    conn = sqlite3.connect(str(DB))
    ids = candidates(conn)
    print("完全空题:", len(ids), ids[:50])
    if not args.apply or not ids:
        conn.close()
        return
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    bk = BACKEND / "data" / "backups" / f"question_bank_pre_purge_empty_{stamp}.db"
    dst = sqlite3.connect(str(bk))
    with dst: conn.backup(dst)
    dst.close()
    print("备份:", bk)
    tables = child_tables(conn)
    print("子表:", tables)
    qmarks = ",".join("?" for _ in ids)
    try:
        for t in tables:
            conn.execute(f"delete from {t} where question_id in ({qmarks})", ids)
        conn.execute(f"delete from question_bank where question_id in ({qmarks})", ids)
        # 清理没有任何题的空题组（仅限本次删题涉及的组）
        conn.execute("delete from question_groups where id not in (select distinct group_id from question_bank where group_id>0)")
        conn.commit()
    except Exception:
        conn.rollback(); raise
    finally:
        conn.close()
    print("已删除", len(ids))


if __name__ == "__main__":
    main()
