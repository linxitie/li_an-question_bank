# -*- coding: utf-8 -*-
"""停用广西卷（GZ-2018-GX）+ 清除 10 道错位判断题的不可信答案。

背景（2026-11-27 核查）：
  该卷 18 道判断题里，Q87–Q96 这 10 题的「解析」讲的都是别的题的内容
  （例如 Q91 题干「传唤不必通知家属」，塞进来的解析在讲「搜查」），
  说明当初按 PDF 块题号直取答案时整体错位，这 10 题的答案不可信。

做法（两步，都可逆）：
  1. exam_open 置 0        —— 学生进不来，且不影响已有关联数据
  2. Q87–Q96 的 answer 清空 —— 不留「看起来有答案其实是错的」的坑

安全措施（守 R10 / R8）：
  · 写库前用 sqlite3.backup() 备份整库（不是 shutil.copy2）
  · 所有改动写 JSON 流水，可精确回滚
  · 默认 --dry-run；必须显式 --apply 才写
"""
import argparse
import datetime
import json
import os
import sqlite3
import sys

sys.stdout.reconfigure(encoding="utf-8")

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(BACKEND, "data", "question_bank.db")
JOURNAL_DIR = os.path.join(BACKEND, "data", "audit")

PAPER_CODE = "GZ-2018-GX"
# 经过内容比对确认「解析讲的不是本题」的题序（1 基，卷内题号）
BAD_ORDERS = list(range(87, 97))


def backup():
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    dst = f"{DB}.bak_gx_disable_{stamp}"
    src = sqlite3.connect(DB)
    out = sqlite3.connect(dst)
    with out:
        src.backup(out)
    out.close()
    src.close()
    return dst, stamp


def main():
    ap = argparse.ArgumentParser(description="停用广西卷并清除错位答案")
    ap.add_argument("--dry-run", action="store_true", help="只看清单不写库（默认）")
    ap.add_argument("--apply", action="store_true", help="真正写库（停用+清答案）")
    ap.add_argument("--restore", action="store_true", help="按最近流水恢复（开回考试 + 还原答案）")
    ap.add_argument("--open", action="store_true",
                    help="只开考（exam_open=1），用于答案已人工补全并校验通过之后")
    a = ap.parse_args()

    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    cur = con.cursor()

    paper = cur.execute("select paper_id,paper_code,exam_open from exam_paper where paper_code=?",
                        (PAPER_CODE,)).fetchone()
    if not paper:
        print(f"找不到卷 {PAPER_CODE}")
        return 1
    pid = paper["paper_id"]

    rows = cur.execute(
        "select r.question_order, q.question_id, q.answer "
        "from paper_question_relation r join question_bank q on q.question_id=r.question_id "
        "where r.paper_id=? and r.question_order between 87 and 96 order by r.question_order",
        (pid,)).fetchall()

    print(f"=== 目标卷 === {paper['paper_code']} (paper_id={pid}) 当前 exam_open={paper['exam_open']}")

    # --open：只把考试开关打开（答案补全并校验通过后用）
    if a.open:
        backup_path, _ = backup()
        print(f"已备份：{backup_path}")
        cur.execute("update exam_paper set exam_open=1 where paper_id=?", (pid,))
        con.commit()
        con.close()
        print("已开考：exam_open=1")
        return 0

    print(f"=== 将清空答案的题（{len(rows)} 道）===")
    for r in rows:
        print(f"  Q{r['question_order']:>2} qid={r['question_id']} 现答案={r['answer'] or '(空)'}")

    plan = {
        "paper_id": pid,
        "paper_code": PAPER_CODE,
        "exam_open_before": paper["exam_open"],
        "answers_cleared": [{"order": r["question_order"], "qid": r["question_id"],
                             "answer_before": r["answer"]} for r in rows],
    }

    if a.restore:
        jp = sorted([f for f in os.listdir(JOURNAL_DIR) if f.startswith("gx_disable_")])[-1]
        data = json.load(open(os.path.join(JOURNAL_DIR, jp), encoding="utf-8"))
        backup_path, _ = backup()
        print(f"已备份：{backup_path}")
        for it in data["answers_cleared"]:
            cur.execute("update question_bank set answer=? where question_id=?",
                        (it["answer_before"], it["qid"]))
        cur.execute("update exam_paper set exam_open=? where paper_id=?",
                    (data["exam_open_before"], data["paper_id"]))
        con.commit()
        con.close()
        print(f"已按 {jp} 恢复：exam_open={data['exam_open_before']}，"
              f"还原 {len(data['answers_cleared'])} 题答案")
        return 0

    if not a.apply:
        print("\n[dry-run] 未写库。加 --apply 执行。")
        print(json.dumps(plan, ensure_ascii=False, indent=2)[:600])
        con.close()
        return 0

    # ---- 真正写库 ----
    backup_path, stamp = backup()
    print(f"\n已备份：{backup_path}")

    cur.execute("update exam_paper set exam_open=0 where paper_id=?", (pid,))
    for r in rows:
        cur.execute("update question_bank set answer='' where question_id=?", (r["question_id"],))
    con.commit()

    os.makedirs(JOURNAL_DIR, exist_ok=True)
    jp = os.path.join(JOURNAL_DIR, f"gx_disable_{stamp}.json")
    plan["backup"] = backup_path
    plan["applied_at"] = stamp
    with open(jp, "w", encoding="utf-8") as f:
        json.dump(plan, f, ensure_ascii=False, indent=2)

    print(f"已流水：{jp}")
    print(f"结果：exam_open=0，清空 {len(rows)} 题答案")
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
