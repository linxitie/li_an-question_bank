"""补齐复习排程里真实缺失的考点分类（v13 收尾）。

背景：复习提醒面板出现「未分类 / 未细分考点」。逐题核对后分两类：
1) 题目完全没有分类（point_id / sub_category_id / question_knowledge 全空）；
2) 题目挂在 parent_id=0 的孤儿收容节点 1050 / 1051（名为「其他（未细分）」）。

本脚本按题干与解析逐题给出**真实**考点，不新建、不改名任何知识点；
同时把错挂到「经济常识」下的「自然常识」(180) 归回「生态常识」(9)。

幂等：重复执行只覆盖同一批题，question_knowledge 先删后插，不产生重复行。
用法：
    cd backend
    python scripts/taxonomy/fix_review_gaps.py            # 只打印将改内容
    python scripts/taxonomy/fix_review_gaps.py --apply    # 备份后落库
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sqlite3
from pathlib import Path

DB = Path("data/question_bank.db")
BACKUP_DIR = Path("data/backups")
AUDIT = Path("../docs/design/review_gap_fix_v1.json")

# question_id: (target point_id, expected parent_id, subject_id, sub_category_id, 依据)
MAPPING = {
    4465: (724, 1084, 1, 5, "可可脂/黄油油脂结构 → 判断推理·逻辑推理·日常结论"),
    4615: (657, 7, 1, 2, "重要历史文物 → 常识判断·文化常识·中国历史"),
    4386: (670, 10, 1, 2, "遗产继承 → 常识判断·法律常识·民法"),
    4387: (670, 10, 1, 2, "无因管理 → 常识判断·法律常识·民法"),
    4390: (180, 6, 1, 2, "沧海桑田/斗转星移/日月如梭 → 常识判断·生态常识·自然常识"),
    4395: (657, 7, 1, 2, "中国古建筑群 → 常识判断·文化常识·中国历史"),
    4396: (167, 11, 1, 2, "凹坑球飞行 —— 物理常识 → 常识判断·科技常识·物理常识"),
    4036: (657, 7, 1, 2, "明朝中叶史实 → 常识判断·文化常识·中国历史"),
    4067: (690, 14, 1, 3, "选文细节判断 → 言语理解与表达·片段阅读·细节判断"),
    1114: (910, 64, 3, 13, "警察行为禁止 → 职业素养·人民警察职业纪律·纪律条令"),
    1542: (157, 1, 1, 1, "就业质量与收入分配 → 政治理论·习近平新时代中国特色社会主义思想·社会建设"),
    1625: (65, 1155, 3, 14, "马克思主义对政法工作的指导 → 基础知识·中国特色社会主义·中国特色社会主义法治理论"),
    1735: (963, 74, 3, 14, "派出所警力与岗位配置 → 基础知识·公安队伍建设·组织建设"),
    1813: (274, 1, 1, 1, "四个自信 → 政治理论·习近平新时代中国特色社会主义思想·新思想总论"),
    2191: (688, 14, 1, 3, "信任与本体安全（片段阅读） → 言语理解与表达·片段阅读·主旨概括"),
    2542: (108, 71, 3, 14, "询问被害人家属 → 基础知识·刑事执法基础知识·侦查措施"),
    2552: (947, 71, 3, 14, "辨认笔录签名 → 基础知识·刑事执法基础知识·证据规则"),
    3011: (961, 74, 3, 14, "全面从严治党 → 基础知识·公安队伍建设·政治建设"),
    3110: (409, 1, 1, 1, "毛泽东党内斗争方针 → 政治理论·习近平新时代中国特色社会主义思想·毛泽东思想"),
    3421: (274, 1, 1, 1, "爱国主义本质 → 政治理论·习近平新时代中国特色社会主义思想·新思想总论"),
    3604: (932, 68, 3, 14, "担保物权执行 → 基础知识·民法基础知识·民事权利"),
}

# 历史脏数据：自然常识挂错在「经济常识」下，归回「生态常识」。
REPARENT = {180: 9}


def _validate(c: sqlite3.Connection) -> None:
    """落库前校验每个目标考点存在、父级正确、科目一致，避免把错数据再写一遍。"""
    problems = []
    for qid, (pid, parent, sid, _sc, _why) in MAPPING.items():
        row = c.execute(
            "select point_id, point_name, parent_id, subject_id, level from knowledge_point where point_id=?",
            (pid,),
        ).fetchone()
        if not row:
            problems.append(f"考点 {pid} 不存在（题 {qid}）")
            continue
        if int(row[2] or 0) != parent:
            problems.append(f"考点 {pid} 父级是 {row[2]}，期望 {parent}（题 {qid}）")
        if int(row[3] or 0) != sid:
            problems.append(f"考点 {pid} 属于科目 {row[3]}，期望 {sid}（题 {qid}）")
        if int(row[4] or 0) != 3:
            problems.append(f"考点 {pid} 层级是 {row[4]}，期望 3（题 {qid}）")
        q = c.execute("select question_id from question_bank where question_id=?", (qid,)).fetchone()
        if not q:
            problems.append(f"题 {qid} 不存在")
    if problems:
        raise SystemExit("校验失败：\n" + "\n".join(problems))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="备份后真正写库")
    args = ap.parse_args()
    if not DB.exists():
        raise SystemExit(f"找不到数据库：{DB.resolve()}（请在 backend 目录下运行）")

    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    _validate(c)

    rows = []
    for qid, (pid, parent, sid, sc, why) in MAPPING.items():
        pt = c.execute(
            "select k.point_name, p.point_name from knowledge_point k join knowledge_point p on p.point_id=k.parent_id where k.point_id=?",
            (pid,),
        ).fetchone()
        old = c.execute(
            "select subject_id, sub_category_id, point_id from question_bank where question_id=?", (qid,)
        ).fetchone()
        rows.append(
            {
                "question_id": qid,
                "old": {"subject_id": old[0], "sub_category_id": old[1], "point_id": old[2]},
                "new": {"subject_id": sid, "sub_category_id": sc, "point_id": pid},
                "knowledge_point": pt[1],
                "point": pt[0],
                "reason": why,
            }
        )

    if not args.apply:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        print(f"共 {len(rows)} 题；加 --apply 落库。")
        return

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = BACKUP_DIR / f"question_bank_pre_review_gap_{stamp}.db"
    dst = sqlite3.connect(backup)
    with dst:
        c.backup(dst)
    dst.close()
    print("已备份：", backup)

    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with c:
        for pid, parent in REPARENT.items():
            c.execute(
                "update knowledge_point set parent_id=? where point_id=?",
                (parent, pid),
            )
        for item in rows:
            qid = item["question_id"]
            new = item["new"]
            c.execute(
                """update question_bank
                   set subject_id=?, sub_category_id=?, point_id=?, update_time=?
                 where question_id=?""",
                (new["subject_id"], new["sub_category_id"], new["point_id"], now, qid),
            )
            c.execute(
                """update review_schedule
                   set subject_id=?, point_id=?, update_time=?
                 where question_id=?""",
                (new["subject_id"], new["point_id"], now, qid),
            )
            c.execute("delete from question_knowledge where question_id=?", (qid,))
            c.execute(
                "insert into question_knowledge (question_id, knowledge_point_id) values (?, ?)",
                (qid, new["point_id"]),
            )

    AUDIT.parent.mkdir(parents=True, exist_ok=True)
    AUDIT.write_text(
        json.dumps(
            {
                "generated_at": now,
                "backup": str(backup).replace("\\", "/"),
                "reparented": [{"point_id": k, "new_parent_id": v} for k, v in REPARENT.items()],
                "fixed": rows,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"已修正 {len(rows)} 题；审计文件：{AUDIT}")
    for item in rows:
        print(f"  #{item['question_id']} → {item['knowledge_point']} / {item['point']}")


if __name__ == "__main__":
    main()
