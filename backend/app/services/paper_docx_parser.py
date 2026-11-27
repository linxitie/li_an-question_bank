# -*- coding: utf-8 -*-
"""docx 试卷解析器（T67 / B2 原型，2026-11-26）

只做"文本层 → 结构化题目"这一步，入库/建卷由后续 B3 负责。
设计原则（与方案 v2 一致）：
  · 规则优先，输出**置信度与原文片段**，不追求"一次全对"；
  · 不猜：答案找不到就留空并标 `answer_missing`，交给人工在预览页补；
  · 可度量：`stats` 里直接给"切出多少题 / 有选项的题 / 有答案的题"，用于决定 AI 兜底阈值。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

Q_NO = re.compile(r"^\s*(\d{1,3})\s*[．.、]\s*")
OPT = re.compile(r"^\s*[（(]?([A-Da-d])[）)]?\s*[．.、:：]\s*(.*)$")
OPT_INLINE = re.compile(r"([A-D])[．.、]\s*([^A-D]{1,120})")
ANSWER_LINE = re.compile(r"^\s*(?:参考答案|答案|【答案】)\s*[:：]?\s*(.+)$")
EXPLAIN_LINE = re.compile(r"^\s*(?:解析|答案解析|【解析】)\s*[:：]?\s*(.+)$")
GLOBAL_ANSWER = re.compile(r"^\s*(\d{1,3})\s*[-—~]\s*(\d{1,3})\s*[:：]?\s*([A-Da-d\s]{2,})$")
ANSWER_ONLY = re.compile(r"^\s*([A-Da-d](?:\s*[,，、]?\s*[A-Da-d]){0,3})\s*$")
# 2026-11-26：真实答案 PDF 多是「逐题解析体」——`1、本题考查…` 一大段解析，答案只在
# 段末用一句话给出：`故正确答案为D。` / `因此正确答案是C` / `故本题选B`。
# 只认「答案/选」这类关键词后面紧跟的选项字母，避免把解析里的「A项正确」当答案。
ANSWER_INLINE = re.compile(
    r"(?:正确答案|参考答案|答案)\s*(?:应该|应|均)?\s*(?:为|是|选)?\s*[：:]?\s*([A-H]{1,6})(?![A-Za-z])"
)
PICK_INLINE = re.compile(r"故\s*(?:本题|此题|该题)?\s*(?:应)?\s*选\s*[：:]?\s*([A-H]{1,6})(?![A-Za-z])")


def _paragraphs(path: Path) -> list[str]:
    from docx import Document

    doc = Document(str(path))
    out: list[str] = []
    for p in doc.paragraphs:
        t = (p.text or "").replace("\u3000", " ").strip()
        if t:
            out.append(t)
    # 表格里的题干也收（很多真卷用两列表格排版）
    for tb in doc.tables:
        for row in tb.rows:
            cells = [(c.text or "").strip() for c in row.cells]
            line = " ".join([c for c in cells if c])
            if line:
                out.append(line)
    return out


def _clean_option(text: str) -> str:
    t = re.sub(r"\s+", " ", text or "").strip()
    return t[:200]


def _parse_options(line: str) -> list[tuple[str, str]]:
    """一行里可能有多个选项（A.甲 B.乙 C.丙 D.丁），全部拆出来。"""
    found = OPT_INLINE.findall(line or "")
    out: list[tuple[str, str]] = []
    for label, body in found:
        body = body.strip(" ，,；;")
        if body:
            out.append((label.upper(), _clean_option(body)))
    if not out:
        m = OPT.match(line or "")
        if m:
            out.append((m.group(1).upper(), _clean_option(m.group(2))))
    return out


def split_questions(lines: Iterable[str]) -> tuple[list[dict], dict]:
    """把段落序列切成题目。返回 (questions, stats)。"""
    lines = list(lines)
    questions: list[dict] = []
    cur: dict | None = None
    pending_answer: list[str] = []
    global_answers: dict[int, str] = {}
    in_explain = False

    def flush():
        nonlocal cur
        if cur is not None:
            questions.append(cur)
            cur = None

    for raw in lines:
        line = raw.strip()
        if not line:
            continue

        # 卷末统一答案表：1-5 ABCDA
        gm = GLOBAL_ANSWER.match(line)
        if gm:
            a, b, seq = int(gm.group(1)), int(gm.group(2)), re.sub(r"\s+", "", gm.group(3)).upper()
            if b >= a and len(seq) == (b - a + 1):
                for i, ch in enumerate(seq):
                    global_answers[a + i] = ch
                continue

        m = Q_NO.match(line)
        if m:
            flush()
            in_explain = False
            cur = {
                "index": int(m.group(1)),
                "stem": Q_NO.sub("", line).strip(),
                "options": [],
                "answer": "",
                "explanation": "",
                "raw": [line],
            }
            continue

        if cur is None:
            continue

        cur["raw"].append(line)

        am = ANSWER_LINE.match(line)
        if am:
            val = am.group(1).strip()
            if not ANSWER_ONLY.match(val) and "解析" in val:
                val = val.split("解析")[0].strip()
            cur["answer"] = re.sub(r"[^A-Da-d]", "", val).upper()[:4]
            in_explain = False
            continue

        em = EXPLAIN_LINE.match(line)
        if em:
            cur["explanation"] = (cur["explanation"] + " " + em.group(1)).strip()
            in_explain = True
            continue

        opts = _parse_options(line) if (not cur["answer"] and len(cur["options"]) < 8) else []
        if opts and not cur["explanation"]:
            existing = {k for k, _ in cur["options"]}
            for label, body in opts:
                if label not in existing:
                    cur["options"].append((label, body))
            continue

        if in_explain:
            cur["explanation"] = (cur["explanation"] + " " + line).strip()[:600]
        elif not cur["options"]:
            cur["stem"] = (cur["stem"] + " " + line).strip()[:800]

    flush()

    # 用统一答案表回填空缺
    for q in questions:
        if not q["answer"] and q["index"] in global_answers:
            q["answer"] = global_answers[q["index"]]

    for q in questions:
        q["stem"] = re.sub(r"\s+", " ", q["stem"]).strip()
        q["options"] = [{"label": k, "text": v} for k, v in q["options"]]
        q["confidence"] = (
            "high" if (len(q["options"]) >= 2 and q["answer"]) else
            "mid" if (len(q["options"]) >= 2 or q["answer"]) else
            "low"
        )
        q.pop("raw", None) if False else None  # 保留原文片段便于人工对照

    stats = {
        "questions": len(questions),
        "with_options": sum(1 for q in questions if len(q["options"]) >= 2),
        "with_answer": sum(1 for q in questions if bool(q["answer"])),
        "high": sum(1 for q in questions if q["confidence"] == "high"),
        "mid": sum(1 for q in questions if q["confidence"] == "mid"),
        "low": sum(1 for q in questions if q["confidence"] == "low"),
        "global_answers": len(global_answers),
    }
    return questions, stats


def extract_lines(path: str | Path) -> list[str]:
    """对外暴露的文本抽取（供接口层复用，勿直接依赖 _paragraphs）。"""
    return _paragraphs(Path(path))


def parse_docx(path: str | Path) -> dict:
    p = Path(path)
    lines = _paragraphs(p)
    questions, stats = split_questions(lines)
    stats["lines"] = len(lines)
    return {"file": p.name, "questions": questions, "stats": stats}


def parse_answer_lines(lines: Iterable[str]) -> dict[int, str]:
    """把"答案文件"解析成 {题号: 答案}。

    支持三种真实格式：
      1. 卷末/整段全局答案表：`1-5 ABACD`、`6-10 BCDAB`（也支持 `1—5`、逗号分隔）；
      2. 逐题：`1．A`、`2：B`、`答案：C`（取最近一次出现的题号）；
      3. **逐题解析体**（真实答案 PDF 的主流形态，2026-11-26 补）：
         `1、本题考查法理学。……（一大段解析）……故正确答案为D。`
         答案在段末，靠 `故正确答案为X` / `因此正确答案是X` / `故本题选X` / `【答案】X` 取。
    """
    out: dict[int, str] = {}
    last_no: int | None = None
    for raw in lines:
        line = (raw or "").strip()
        if not line:
            continue

        gm = GLOBAL_ANSWER.match(line)
        if gm:
            a, b = int(gm.group(1)), int(gm.group(2))
            seq = re.sub(r"[^A-Da-d]", "", gm.group(3)).upper()
            if b >= a and len(seq) == (b - a + 1):
                for i, ch in enumerate(seq):
                    out[a + i] = ch
                continue

        m = Q_NO.match(line)
        if m:
            n = int(m.group(1))
            # ★ 2026-11-27 修（真实事故）：解析正文里的**编号枚举**会被误当成新题号。
            #   典型：C 项枚举「…2.违规制造、销售枪支案3.非法持有…」中有一行以
            #   「5.丢失枪支不报案6.…」开头 → Q_NO 命中 5 → last_no 从 27 被拽到 5，
            #   于是该题结尾的「故正确答案为D。」归给了第 5 题，**第 27 题永远缺答案**
            #   （实测 2016 多省联考《公安基础知识》卷：100 题里恰缺第 27 题，
            #    上传时被判「答案只覆盖 99/100 题」而拦下）。
            #   判定依据：答案文件的题号是**递增**的，故只接受比当前更大的编号。
            #   为什么不放行 n == 1：枚举项本身常以「1、」「1.」开头（实测天津卷第 22 题、
            #   广西卷第 57 题、2019 国考第 74 题等 6 份文件都卡在这条），放行 1 等于
            #   把劫持口重新打开。严格递增后才能把这些题的结论归还给正确的题号。
            if last_no is not None and n <= last_no:
                pass          # 正文里的枚举编号，不重置 last_no
            else:
                last_no = n
                rest = Q_NO.sub("", line).strip()
                letters = re.findall(r"[A-Da-d]", rest)
                # 只在"题号 后面就是答案字母"时才认（避免把题干里的 A、B 当答案）
                if letters and len(rest) <= 12:
                    out[last_no] = "".join(letters).upper()[:4]
                    continue
                # 题号行本身也可能带答案：`3、答案：D`
                im = ANSWER_INLINE.search(rest)
                if im and last_no not in out:
                    out[last_no] = im.group(1).upper()[:4]
                continue

        am = ANSWER_LINE.match(line)
        if am and last_no is not None:
            val = am.group(1).strip()
            letters = re.sub(r"[^A-Da-d]", "", val).upper()
            if letters and len(letters) <= 4:
                out[last_no] = letters
                continue

        # 逐题解析体：答案写在解析段末，归属到最近的题号
        if last_no is not None and last_no not in out:
            for pat in (ANSWER_INLINE, PICK_INLINE):
                hm = pat.search(line)
                if hm:
                    out[last_no] = hm.group(1).upper()[:4]
                    break
    return out

def _pdf_paragraphs(path: Path) -> list[str]:
    """PDF 取文本：pdfplumber 优先（换行/空白更干净），失败退 PyMuPDF，再退 PyPDF2。

    为什么要三档：真卷 PDF 有的是文字层、有的带表格排版、有的字体异常；
    单一库在个别文件上会返回空文本，多一档就多救一份卷。
    """
    out: list[str] = []
    try:
        import pdfplumber  # type: ignore

        with pdfplumber.open(str(path)) as pdf:
            for page in pdf.pages:
                text = page.extract_text() or ""
                out.extend([ln.strip() for ln in text.splitlines() if ln.strip()])
        if out:
            return out
    except Exception:
        pass

    try:
        import fitz  # type: ignore  # PyMuPDF

        with fitz.open(str(path)) as doc:
            for page in doc:
                text = page.get_text("text") or ""
                out.extend([ln.strip() for ln in text.splitlines() if ln.strip()])
        if out:
            return out
    except Exception:
        pass

    try:
        from PyPDF2 import PdfReader  # type: ignore

        reader = PdfReader(str(path))
        for page in reader.pages:
            text = page.extract_text() or ""
            out.extend([ln.strip() for ln in text.splitlines() if ln.strip()])
    except Exception:
        pass
    return out


def extract_lines_any(path: str | Path) -> list[str]:
    """按扩展名取文本：docx 走 python-docx，pdf 走 PDF 三档解析。"""
    p = Path(path)
    if p.suffix.lower() == ".pdf":
        return _pdf_paragraphs(p)
    return _paragraphs(p)

