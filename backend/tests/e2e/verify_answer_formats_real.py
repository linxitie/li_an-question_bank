# -*- coding: utf-8 -*-
"""验收：46 套真卷体检里揪出的 6 种「答案/题本格式」都能解析（回归网）。

背景（2026-11-27）：对 `题库/公安题目（打印）` 的 46 份题本 × `题库/答案解析（不用打印）`
的答案做全量配对体检，发现 12 套上传会被卡住。逐份归因后确认**其中 7 套不是内容缺失，
而是解析器认不出它们的排版**，于是逐条补了规则，本用例把每条规则钉死在真实文件上：

  F1 `【解析1—正确答案A】`            2024 广东省考答案          → 40 条（题本 40 题）
  F2 `第【1】题` + `正确答案:【D】`      2023-02-26 多省联考答案     → 100 条
  F3 `1、A本题考查…`（题号+分隔+字母）   2024 国考答案             → 99 条（第 81 题原文断行缺字母）
  F4 `37本题考查…`（题号后无分隔符）     2023-01-07 国考答案        → 69 条（第 43 题原文写明"题目缺失"）
  F5 `……本题37、正确答案是：B`          2020-08-23 多省联考答案     → 100 条（修前 99，缺 37）
  F6 判断题 `故表述正确/错误` → A/B       2018 广西南宁辅警答案       → 98 条（修前 78，卷尾 20 道判断题全丢）
  Q1 整卷只用一个 <w:p>、靠 <w:br/> 换行   2023-02-26 题本           → 100 题（修前 3 题）
  Q2 坏 rels（Target="../NULL"）          2019 深圳辅警《行测》题本    → 100 题（修前抛 KeyError）

口径：**只解析文件、不写库**（与上传判定同源，但零副作用）。
"""
import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(ROOT, "backend"))
os.chdir(os.path.join(ROOT, "backend"))

from app.services.paper_docx_parser import (  # noqa: E402
    extract_lines_any,
    parse_answer_lines,
    split_questions,
)

QB = os.path.join(ROOT, "题库", "公安题目（打印）")
ANS = os.path.join(ROOT, "题库", "答案解析（不用打印）")

res = []


def check(tag, desc, ok, note=""):
    res.append(bool(ok))
    print(("  ✅" if ok else "  ❌"), tag, desc, "|", note)


CASES = [
    ("F1", ANS, "2024年广东省考试录用公务员《公安专业科目》答案+解析.pdf", 40),
    ("F2", ANS, "2023年2月26日多省（市、区）公务员考试《公安专业科目》答案解析.pdf", 100),
    ("F3", ANS, "2024年国考《公安专业科目》真题解析.pdf", 99),
    ("F4", ANS, "2023年1月7号国考公安专业真题答案解析.pdf", 69),
    ("F5", ANS, "2020年8月23日多省（市、区）公务员考试 《公安专业科目》试卷参考答案及解析.pdf", 100),
    ("F6", ANS, "2018年广西南宁市公安机关辅警招聘考试答案及解析.pdf", 98),
]

print("=== 答案文件 6 种格式 ===")
for tag, base, name, want in CASES:
    p = os.path.join(base, name)
    if not os.path.isfile(p):
        check(tag, name, False, "文件不存在")
        continue
    try:
        amap = parse_answer_lines(extract_lines_any(p))
    except Exception as e:  # noqa: BLE001
        check(tag, name, False, f"抛错 {type(e).__name__}: {e}")
        continue
    got = len(amap)
    ks = sorted(amap)
    check(tag, f"{name[:34]} → 抽到 {got} 条（期望 {want}）", got == want,
          f"题号 {ks[:2]}…{ks[-2:]}")

print("\n=== 题本 2 种排版 ===")
QB_CASES = [
    ("Q1", "2023年2月26日多省（市、区）公务员考试《公安专业科目》试题.docx", 100),
    ("Q2", "2019年深圳市公安局第四批公开招聘警务辅助人员考试《行政职业能力测验》真题.docx", 100),
]
for tag, name, want in QB_CASES:
    p = os.path.join(QB, name)
    if not os.path.isfile(p):
        check(tag, name, False, "文件不存在")
        continue
    try:
        qs, st = split_questions(extract_lines_any(p))
    except Exception as e:  # noqa: BLE001
        check(tag, name, False, f"抛错 {type(e).__name__}: {e}")
        continue
    check(tag, f"{name[:34]} → 切出 {len(qs)} 题（期望 {want}）", len(qs) == want,
          f"有选项 {st['with_options']} 题")

print(f"\n合计 {sum(res)}/{len(res)} 通过")
sys.exit(0 if sum(res) == len(res) else 1)
