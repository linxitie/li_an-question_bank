# -*- coding: utf-8 -*-
"""D93：把「空选项 + 无答案」的判断题修成可作答（方案 A）。

背景（实测）：
    - `question_type` 只有 单选题/多选题，**没有判断题**；
    - 28 道判断题被存成 `type_id=1 + options=[] + answer=''`，答题页按 options 渲染
      → 一个选项都没有，学生无法作答；
    - 但这 28 题解析末句 100% 是「故表述正确 / 故表述错误」，可自动判定。

方案 A（最小侵入）：
    options ← [{"key":"A","value":"正确"},{"key":"B","value":"错误"}]
    answer  ← 正确→A / 错误→B
    type_id / question_content / 解析 一律不动 → 前端零改动即可渲染成"两个选项的单选"。

安全设计：
    · 只处理 `options` 为空 **且** `answer` 为空 **且** 解析末句命中结论 的题（幂等，重复跑无副作用）；
    · `--dry-run` 只打印清单，不写库；
    · `--apply` 写库前先用 `sqlite3.backup()` 生成整库备份（R10：禁用 shutil.copy2），
      并写一份 JSON 流水（每题 before/after），供 `--revert` 精确回滚；
    · 命不中结论的题**不猜**，单独列「需人工」；
    · 不做审计表写入（脚本无请求上下文，伪造 user 行反而污染审计），审计载体 = JSON 流水 + 备份。

用法：
    python scripts/fix_judge_questions.py --dry-run
    python scripts/fix_judge_questions.py --apply-options          # A′：只补选项（零风险）
    python scripts/fix_judge_questions.py --list-manual            # 产出人工核对清单 CSV
    python scripts/fix_judge_questions.py --answers <csv>          # 按人工确认的答案写入
    python scripts/fix_judge_questions.py --derive-from-pdf <pdf>  # 从官方解析 PDF 反查建议答案
    python scripts/fix_judge_questions.py --revert <journal.json>

A′（2026-11-27 批准）为什么把"补选项"和"写答案"拆成两步：
    dry-run 实测发现 paper 12 的部分判断题**题干与解析本身错位**（qid=488 题干是"传唤通知家属"、
    解析讲的是"搜查"），按解析结论自动填答案会写错。选项与答案无关 → 先补选项；答案必须
    人工按官方答案解析核对后再写，脚本只提供"建议答案 + 匹配置信度"辅助。
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent      # backend/scripts -> backend -> 仓库根
DB = ROOT / "backend" / "data" / "question_bank.db"
JOURNAL_DIR = ROOT / "_run"
OPTIONS_JSON = json.dumps([{"key": "A", "value": "正确"}, {"key": "B", "value": "错误"}],
                          ensure_ascii=False)
VERDICT = re.compile(
    r"故\s*(?:本题|此题|该题)?\s*(?:说法|表述|此说法|本项|该说法)?\s*(?:为|是)?\s*"
    r"(正确|错误|不正确)"
)


def _tail(text: str, n: int = 90) -> str:
    return re.sub(r"\s+", " ", text or "")[-n:]


def scan_pending(con: sqlite3.Connection) -> list[dict]:
    """补完选项后仍有"待填答案"的判断题（选项含「正确」且 answer 为空）。"""
    rows = con.execute(
        "select q.question_id, q.question_content, q.options "
        "from question_bank q "
        "where coalesce(q.options,'') like '%正确%' "
        "  and (q.answer is null or trim(q.answer) = '') "
        "order by q.question_id").fetchall()
    out = []
    for qid, stem, opts in rows:
        papers = [r[0] for r in con.execute(
            "select distinct paper_id from paper_question_relation where question_id=?", (qid,))]
        out.append({"question_id": qid, "papers": papers, "opt_before": opts, "ans_before": "",
                    "stem": _tail(stem, 46), "stem_full": stem or "",
                    "tail": _tail("", ), "answer": "", "confidence": ""})
    return out


def scan(con: sqlite3.Connection) -> tuple[list[dict], list[dict]]:
    """返回 (可修清单, 需人工清单)。

    两类进入清单：
      A. 「没有选项 + 没有答案」的题 —— 选项都还没补，是 D93 早期的形态；
      B. 「已有判断题选项 + 答案为空」的题 —— 选项已补好、只差答案，
         例如广西卷 GZ-2018-GX 因「解析错位」被清空答案的 10 题。
         2026-11-27 补：此前只匹配 A，导致清空答案后 --list-manual 出 0 行。

    注意：这里**不看库里的 answer_analysis 去猜答案**——该卷的解析本身就错位，
    拿它猜等于把错答案再写回去一次。B 类一律进「需人工」，答案列留空等人填。
    """
    rows = con.execute(
        "select q.question_id, q.question_content, coalesce(q.answer_analysis,''), "
        "       coalesce(q.options,''), coalesce(q.answer,'') "
        "from question_bank q "
        "where (q.answer is null or trim(q.answer) = '') "
        "order by q.question_id").fetchall()
    fixable, manual = [], []
    for qid, stem, ana, opts, ans in rows:
        papers = [r[0] for r in con.execute(
            "select distinct paper_id from paper_question_relation where question_id=?", (qid,))]
        base = {"question_id": qid, "papers": papers, "opt_before": opts, "ans_before": ans,
                "stem": _tail(stem, 46), "tail": _tail(ana)}
        has_judge_options = "正确" in (opts or "") and "错误" in (opts or "")
        if has_judge_options:
            # B 类：选项已就位，只差答案 → 必须人工核对，不猜
            base["answer"] = ""
            base["confidence"] = ""
            manual.append(base)
            continue
        if (opts or "").strip() in ("", "[]"):
            m = VERDICT.findall(ana or "")
            if m:
                verdict = m[-1]                 # 取最后一次：解析中途可能出现"…是正确的"
                base["verdict"] = verdict
                base["answer"] = "A" if verdict == "正确" else "B"
                fixable.append(base)
            else:
                manual.append(base)
    return fixable, manual


def print_list(fixable: list[dict], manual: list[dict]) -> None:
    print(f"可自动修：{len(fixable)} 题")
    for it in fixable:
        print(f"  qid={it['question_id']:<5} papers={it['papers']} 判定={it['verdict']:<3} "
              f"→ answer={it['answer']} | 题干…{it['stem']}")
    if manual:
        print(f"\n需人工（解析里找不到结论，未猜）：{len(manual)} 题")
        for it in manual:
            print(f"  qid={it['question_id']:<5} papers={it['papers']} | 解析尾…{it['tail']}")


def backup_db() -> Path:
    ts = time.strftime("%Y%m%d_%H%M%S")
    dst = DB.with_name(f"{DB.name}.bak_judge_{ts}")
    src = sqlite3.connect(str(DB))
    out = sqlite3.connect(str(dst))
    with out:
        src.backup(out)                          # R10：必须用 backup API，WAL 下 copy 不可靠
    out.close()
    src.close()
    return dst


def apply(fixable: list[dict]) -> Path:
    """旧口径：一次写 options + answer（保留，仅在人工确认答案时用 --answers 更安全）。"""
    bak = backup_db()
    journal = JOURNAL_DIR / f"judge_fix_{time.strftime('%Y%m%d_%H%M%S')}.json"
    journal.write_text(json.dumps({"backup": str(bak), "items": fixable}, ensure_ascii=False, indent=2),
                       encoding="utf-8")
    con = sqlite3.connect(str(DB))
    changed = 0
    try:
        for it in fixable:
            cur = con.execute(
                "update question_bank set options=?, answer=? "
                "where question_id=? "
                "  and (options is null or trim(options) in ('', '[]')) "
                "  and (answer is null or trim(answer)='')",
                (OPTIONS_JSON, it["answer"], it["question_id"]))
            changed += cur.rowcount
        con.commit()
    finally:
        con.close()
    print(f"已写入 {changed} 题；备份={bak.name}；流水={journal.name}")
    return journal


def apply_options(fixable: list[dict]) -> Path:
    """A′ 第一步：只补 options（与答案无关），不碰 answer。"""
    bak = backup_db()
    journal = JOURNAL_DIR / f"judge_options_{time.strftime('%Y%m%d_%H%M%S')}.json"
    journal.write_text(json.dumps({"backup": str(bak), "items": fixable}, ensure_ascii=False, indent=2),
                       encoding="utf-8")
    con = sqlite3.connect(str(DB))
    changed = 0
    try:
        for it in fixable:
            cur = con.execute(
                "update question_bank set options=? "
                "where question_id=? and (options is null or trim(options) in ('', '[]'))",
                (OPTIONS_JSON, it["question_id"]))
            changed += cur.rowcount
        con.commit()
    finally:
        con.close()
    print(f"已补选项 {changed} 题（answer 未动）；备份={bak.name}；流水={journal.name}")
    return journal


def list_manual(fixable: list[dict], manual: list[dict]) -> Path:
    """产出人工核对清单（CSV，句柄用 utf-8-sig 便于 Excel 直接打开）。"""
    import csv

    out = JOURNAL_DIR / "judge_manual_checklist.csv"
    rows = fixable + manual
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        with out.open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["paper_id", "题号", "question_id", "题干", "解析尾部120字",
                        "建议答案(待人工确认)", "匹配置信度", "answer(填A=正确/B=错误)"])
            for it in rows:
                order = con.execute(
                    "select min(question_order) from paper_question_relation where question_id=?",
                    (it["question_id"],)).fetchone()[0]
                stem = con.execute("select question_content from question_bank where question_id=?",
                                   (it["question_id"],)).fetchone()[0]
                w.writerow([",".join(str(p) for p in it["papers"]), order, it["question_id"],
                            re.sub(r"<[^>]+>", "", stem or "")[:120],
                            it["tail"][:120],
                            it.get("answer", ""), it.get("confidence", ""), ""])
    finally:
        con.close()
    print(f"人工核对清单已生成：{out}（{len(rows)} 行）")
    return out


def derive_from_pdf(pdf_path: Path, fixable: list[dict]) -> list[dict]:
    """从官方答案解析 PDF 反查**建议答案**：把 PDF 文本切成解析块，逐题找最像的那块并读结论。

    比"按题号取同一行解析"可靠：DB 里部分判断题的解析本来就错位（实测），
    这里改用"题干 ↔ 候选解析块"的文本相似度匹配，并给出匹配置信度供人工判断。
    """
    import difflib

    sys.path.insert(0, str(ROOT / "backend"))
    from app.services.paper_docx_parser import extract_lines_any  # noqa: F401

    lines = extract_lines_any(str(pdf_path))
    # 按「数字、」切块（答案 PDF 的解析块基本都是 `1、…`）
    blocks, cur = [], []
    head = re.compile(r"^\s*(\d{1,3})\s*[、.．]")
    for ln in lines:
        if head.match(ln) and cur:
            blocks.append(" ".join(cur))
            cur = [ln]
        else:
            cur.append(ln)
    if cur:
        blocks.append(" ".join(cur))
    blocks = [re.sub(r"\s+", " ", b) for b in blocks]
    print(f"PDF 切成 {len(blocks)} 个候选解析块")

    out = []
    for it in fixable:
        stem = re.sub(r"<[^>]+>", "", it["stem"] or "")
        best, score = None, 0
        for b in blocks:
            m = difflib.SequenceMatcher(None, stem, b, autojunk=False).find_longest_match(
                0, len(stem), 0, len(b))
            if m.size > score:
                score, best = m.size, b
        verdict = ""
        if best:
            hits = VERDICT.findall(best)
            verdict = hits[-1] if hits else ""
        it = dict(it)
        it["answer"] = ("A" if verdict == "正确" else "B") if verdict else ""
        it["confidence"] = f"lcs={score}" + ("" if score >= 12 else "（偏低，需人工）")
        it["matched_block_tail"] = (best or "")[-120:]
        out.append(it)
    return out


def apply_answers(csv_path: Path) -> None:
    """按人工填好 answer 列的 CSV 写入（只写 answer；空值跳过）。"""
    import csv

    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    bak = backup_db()
    con = sqlite3.connect(str(DB))
    done = skipped = 0
    try:
        for r in rows:
            ans = (r.get("answer(填A=正确/B=错误)") or r.get("answer") or "").strip().upper()
            if ans not in ("A", "B"):
                skipped += 1
                continue
            qid = int(r["question_id"])
            con.execute("update question_bank set answer=? where question_id=?", (ans, qid))
            done += 1
        con.commit()
    finally:
        con.close()
    print(f"已按清单写入答案 {done} 题（跳过 {skipped} 行空答案）；备份={bak.name}")


def revert(journal_path: Path) -> None:
    data = json.loads(journal_path.read_text(encoding="utf-8"))
    items = data.get("items") or []
    con = sqlite3.connect(str(DB))
    n = 0
    try:
        for it in items:
            con.execute("update question_bank set options=?, answer=? where question_id=?",
                        (it["opt_before"], it["ans_before"], it["question_id"]))
            n += 1
        con.commit()
    finally:
        con.close()
    print(f"已回滚 {n} 题的 options/answer（来源流水 {journal_path.name}）")


def answers_from_pdf(pdf_path: Path, paper_code: str) -> None:
    """A′ 第二步（推荐入口）：**按官方解析 PDF 的题号**取判断题结论，写进该卷同题号的题。

    为什么按题号而不是"猜哪段解析像题干"：实测这套 PDF 的判断题块编号与卷内题号完全对应
    （甘肃 55–64 ↔ 卷 Q55–Q64；广西 79–98 ↔ 卷 Q79–Q96，多出 97/98 自然被忽略）。
    而 DB 里保存的解析可能错位（导入时配错行），所以**只信 PDF 的编号**，不信库里的解析。
    """
    sys.path.insert(0, str(ROOT / "backend"))
    from app.services.paper_docx_parser import extract_lines_any

    lines = extract_lines_any(str(pdf_path))
    head = re.compile(r"^\s*(\d{1,3})\s*[、.．]")
    blocks, cur, no = [], [], None
    for ln in lines:
        m = head.match(ln)
        if m:
            if cur:
                blocks.append((no, " ".join(cur)))
            cur, no = [ln], int(m.group(1))
        else:
            cur.append(ln)
    if cur:
        blocks.append((no, " ".join(cur)))

    con = sqlite3.connect(str(DB))
    try:
        row = con.execute("select paper_id, paper_name, question_count from exam_paper "
                          "where paper_code=?", (paper_code,)).fetchone()
        if not row:
            print(f"找不到卷号 {paper_code}")
            return
        paper_id, paper_name, qc = row
        todo = []
        for blk_no, text in blocks:
            if blk_no is None or "表述" not in text and "说法" not in text:
                continue
            hits = VERDICT.findall(re.sub(r"\s+", " ", text))
            if not hits:
                continue
            ans = "A" if hits[-1] == "正确" else "B"
            qid = con.execute(
                "select q.question_id, coalesce(q.answer,''), coalesce(q.options,'') "
                "from paper_question_relation r "
                "join question_bank q on q.question_id=r.question_id "
                "where r.paper_id=? and r.question_order=?", (paper_id, blk_no)).fetchone()
            if not qid:
                print(f"  no={blk_no} 卷内没有这个题号 → 忽略（答案 PDF 比本卷多题）")
                continue
            # 硬护栏：只写「判断题选项」的题（A 正确 / B 错误）。
            # 实测教训（2026-11-27）：不加这道护栏时，选择题解析里出现的「…说法错误」也会命中，
            # 导致 4 道选择题答案被覆盖（已从备份还原）。
            if qid[2] != OPTIONS_JSON:
                print(f"  no={blk_no} qid={qid[0]} 不是判断题选项 → 跳过（保护选择题答案）")
                continue
            todo.append((blk_no, qid[0], ans, qid[1]))
        if not todo:
            print("没有可写入的答案（PDF 里没找到判断题结论，或题号对不上）")
            return

        print(f"卷：{paper_code} / {paper_name}（共 {qc} 题）")
        bak = backup_db()
        n = 0
        for blk_no, qid, ans, old in todo:
            con.execute("update question_bank set answer=? where question_id=?", (ans, qid))
            n += 1
            print(f"  Q{blk_no:<4} qid={qid:<6} {ans}（A=正确 B=错误） 原答案={old or '空'}")
        con.commit()
        print(f"\n已写入 {n} 题答案；备份={bak.name}")
    finally:
        con.close()


def main() -> int:
    ap = argparse.ArgumentParser(description="D93 判断题修复（方案 A′）")
    g = ap.add_mutually_exclusive_group(required=False)
    g.add_argument("--dry-run", action="store_true", help="只打印清单，不写库")
    g.add_argument("--apply-options", action="store_true", help="A′：只补选项（不写答案）")
    g.add_argument("--apply", action="store_true", help="旧口径：一次写选项+答案（需人工已确认）")
    g.add_argument("--list-manual", action="store_true", help="产出人工核对清单 CSV")
    g.add_argument("--answers", metavar="CSV", help="按人工填好的 CSV 写入答案")
    g.add_argument("--derive-from-pdf", metavar="PDF", help="从官方解析 PDF 反查建议答案（按相似度）")
    g.add_argument("--revert", metavar="JOURNAL", help="按 JSON 流水精确回滚")
    ap.add_argument("--answers-from-pdf", metavar="PDF",
                    help="按官方解析 PDF 的**题号**写判断题答案（配合 --paper-code）")
    ap.add_argument("--paper-code", metavar="CODE", help="配合 --answers-from-pdf 指定卷号")
    args = ap.parse_args()

    if not any([args.dry_run, args.apply_options, args.apply, args.list_manual,
                args.answers, args.derive_from_pdf, args.answers_from_pdf, args.revert]):
        ap.error("请指定动作：--dry-run / --apply-options / --list-manual / "
                 "--answers-from-pdf / --answers / --derive-from-pdf / --revert")

    if args.revert:
        revert(Path(args.revert))
        return 0
    if args.answers:
        apply_answers(Path(args.answers))
        return 0
    if args.answers_from_pdf:
        if not args.paper_code:
            print("--answers-from-pdf 需要同时给 --paper-code（例如 GZ-2018-GX）")
            return 2
        answers_from_pdf(Path(args.answers_from_pdf), args.paper_code)
        return 0

    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        fixable, manual = scan(con)
        pending = scan_pending(con)
    finally:
        con.close()

    print(f"数据库：{DB}")
    if args.derive_from_pdf:
        rows = derive_from_pdf(Path(args.derive_from_pdf), pending or (fixable + manual))
        print(f"{'qid':>6} {'建议':>3} {'置信度':<22} 题干片段")
        auto = 0
        for it in rows:
            if it["answer"]:
                auto += 1
            print(f"{it['question_id']:>6} {it['answer'] or '-':>3} {it['confidence']:<22} "
                  f"…{it['stem'][:34]}")
        print(f"\n有建议答案：{auto}/{len(rows)}（lcs≥12 视为可信）")
        return 0
    if args.list_manual:
        list_manual(fixable, manual)
        return 0

    print_list(fixable, manual)
    if args.dry_run:
        print("\n[dry-run] 未写库。确认清单无误后执行 --apply-options（只补选项）。")
        return 0
    if args.apply_options:
        if not fixable:
            print("\n没有需要补选项的题（幂等无副作用）。")
            return 0
        apply_options(fixable)
        return 0
    if args.apply:
        if not fixable:
            print("\n没有可修的题（幂等无副作用）。")
            return 0
        apply(fixable)
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
