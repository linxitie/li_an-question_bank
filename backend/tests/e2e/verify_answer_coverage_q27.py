# -*- coding: utf-8 -*-
"""回归：答案解析必须覆盖全部题（2026-11-27 第 27 题事故）。

事故背景：题本 100 题、答案 PDF 也有 100 段解析，但上传被判
「答案只覆盖 99/100 题（第 27 题没找到答案）」。

根因：`parse_answer_lines()` 把解析正文里的**枚举编号**当成了新题号。
第 27 题正文里有一行以「5.丢失枪支不报案…」开头 → 游标从 27 被拽到 5 →
该题结尾「故正确答案为D。」归给了第 5 题，27 静默缺答案。
修法：题号必须**严格递增**才认。

本脚本只测解析器（不写库、不需去重、可重复跑），断言：
  1. 2016 联考卷：答案 100 条、无缺号、第 27 题 = D
  2. 同类"枚举劫持"文件（天津 / 2019 国考 / 2020 届）也已修好
  3. 对照：2019 广东 / 2016 江西 不受影响
"""
import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

# 本脚本位于 backend/tests/e2e/ → parents[3] 是仓库根
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
BACKEND = os.path.join(ROOT, "backend")
sys.path.insert(0, BACKEND)
os.chdir(BACKEND)          # settings.DATABASE_URL 是相对 cwd 的（本脚本其实不连库）

from app.services.paper_docx_parser import (  # noqa: E402
    extract_lines_any,
    parse_answer_lines,
    split_questions,
)

ANS_DIR = os.path.join(ROOT, "题库", "答案解析（不用打印）")
QB_DIR = os.path.join(ROOT, "题库", "公安题目（打印）")

res = []


def check(tag, desc, ok, note=""):
    res.append(bool(ok))
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


def parse_pair(qb_file, ans_file):
    """返回 (题本题数, 答案 dict, 题本有但答案缺的题号)。"""
    qs, _stats = split_questions(extract_lines_any(os.path.join(QB_DIR, qb_file)))
    amap = parse_answer_lines(extract_lines_any(os.path.join(ANS_DIR, ans_file)))
    idx = [q["index"] for q in qs]
    return len(qs), amap, [i for i in idx if i not in amap]


# ---- 1. 事故本体：2016 多省联考 ----
qb = "2016年多省（市、区）公务员联考 《公安基础知识》试卷.docx"
ans = "2016年多省（市、区）公务员联考 《公安基础知识》试卷答案及解析.pdf"
n_q, amap, missing = parse_pair(qb, ans)
check("A1", "2016 联考：答案覆盖全部 100 题（修前缺 27）",
      len(amap) == 100 and not missing,
      f"答案 {len(amap)} 条, 题本 {n_q} 题, 缺 {missing}")
check("A2", "2016 联考：第 27 题答案 = D（PDF 为「故正确答案为D」）",
      amap.get(27) == "D", f"实际 {amap.get(27)!r}")
# 第 5 题不应被第 27 题的结论污染（正是当时"顺手写错"的方向）
check("A3", "2016 联考：第 5 题答案未被第 27 题劫持污染",
      amap.get(5) in ("A", "B", "C", "D"), f"第 5 题 = {amap.get(5)!r}")

# ---- 2. 同类劫持文件（都因正文枚举「1、」「5.」触发）----
HijackCases = [
    ("2018年8月天津市公安机动勤务中心考试《公安专业知识》真题.docx",
     "2018年8月天津市公安机动勤务中心考试《公安专业知识》真题参考答案及解析.pdf", 100),
    ("2019年国家公务员考试《公安专业科目》真题.docx",
     "2019年国家公务员考试《公安专业科目》真题答案及解析.pdf", 100),
    ("2020届公安院校公安专业联考考试《公安专业科目》真题.docx",
     "2020届公安院校公安专业联考考试《公安专业科目》真题参考答案及解析.pdf", 100),
]
for i, (qbf, ansf, want) in enumerate(HijackCases, 1):
    if not (os.path.isfile(os.path.join(QB_DIR, qbf))
            and os.path.isfile(os.path.join(ANS_DIR, ansf))):
        check(f"A4-{i}", f"{ansf[:22]} 文件存在", False, "文件缺失，跳过")
        continue
    _n, m, miss = parse_pair(qbf, ansf)
    check(f"A4-{i}", f"{ansf[:24]} 无缺号（修前有）",
          len(m) == want and not miss, f"答案 {len(m)} 条, 缺 {miss[:6]}")

# ---- 3. 对照组：不应受影响 ----
Ctrl = [
    ("2019年广东省考公务员考试《公安专业科目》真题.docx",
     "2019年广东省考公务员考试《公安专业科目》真题答案及解析.pdf", 100),
]
for i, (qbf, ansf, want) in enumerate(Ctrl, 1):
    if not os.path.isfile(os.path.join(ANS_DIR, ansf)):
        continue
    _n, m, miss = parse_pair(qbf, ansf)
    check(f"A5-{i}", f"对照组 {ansf[:22]} 仍为 {want} 条",
          len(m) == want and not miss, f"答案 {len(m)} 条, 缺 {miss[:6]}")

# 江西招警（用户真实卷，97 题）
jx = "2016江西招警考试《人民警察基础知识》真题答案及解析（部分）.pdf"
if os.path.isfile(os.path.join(ANS_DIR, jx)):
    am = parse_answer_lines(extract_lines_any(os.path.join(ANS_DIR, jx)))
    check("A6", "用户真实卷（江西招警）仍为 97 条", len(am) == 97, f"实际 {len(am)} 条")

print(f"\n合计 {sum(res)}/{len(res)} 通过")
sys.exit(0 if sum(res) == len(res) else 1)
