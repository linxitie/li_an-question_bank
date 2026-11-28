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
import unicodedata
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
    r"(?:正确答案|参考答案|正确选项|答案)\s*(?:应该|应|均)?\s*(?:为|是|选)?\s*[：:]?\s*[【\[]?\s*([A-H]{1,6})(?![A-Za-z])"
)
PICK_INLINE = re.compile(r"故\s*(?:本题|此题|该题)?\s*(?:应)?\s*选\s*[：:]?\s*([A-H]{1,6})(?![A-Za-z])")

# ── 2026-11-27 补（46 套真卷「题本+答案」全量体检的结论）──────────────────────────
# 体检发现 4 套答案文件**有完整文字层**却抽不出答案，全是格式没认出来，不是 OCR 问题：
#   A. `【解析1—正确答案A】`            2024年广东省考 / 2024年3月17日多省联考
#   B. `第【1】题` + `正确答案:【D】`      2023年2月26日多省联考
#   C. `1、A本题考查…`（题号+分隔符+答案字母）  2024年国考
#   D. `37本题考查…`（题号后**没有**分隔符）    2023年1月7日国考
# 另有两类既有漏抽：
#   E. `……本题37、正确答案是：B`（题号与答案挤在一行中间）2020年8月23日多省联考
#   F. 判断题只有 `故表述正确。/故表述错误。` 没有 A-D 字母（广西南宁/甘肃兰州/深圳两份
#      的卷尾判断题共 50 题全丢）——按 D93 已确立的口径映射：正确→A、错误→B。
Q_NO_SOFT = re.compile(r"^\s*(\d{1,3})(?=\s*本题考查|本题解析)")
Q_NO_BRACKET = re.compile(r"第\s*[【\[]\s*(\d{1,3})\s*[】\]]\s*题")
EXPLAIN_ANS = re.compile(
    r"【\s*解析\s*(\d{1,3})\s*[—\-–－~～]\s*正确答案\s*[：:]?\s*([A-H]{1,6})\s*】"
)
ANS_NUM_INLINE = re.compile(
    r"(?<!\d)(\d{1,3})\s*[、.．]\s*正确答案\s*(?:是|为)?\s*[：:]?\s*[【\[]?\s*([A-H]{1,6})(?![A-Za-z])"
)
JUDGE_INLINE = re.compile(
    r"^\s*(?:综上(?:所述)?|故|因此|所以)?\s*[，,]?\s*(?:本题|该题|此题)?\s*(?:的)?"
    r"(?:表述|说法|判断|结论)\s*(?:为|是)?\s*(不正确|正确|错误)"
)
# 判断题的另一种结论写法：把「正确/错误」直接写在答案位上
#   实测：甘肃兰州卷 `故本题说法为错误。`、深圳辅警卷 `本题为判断题，故正确答案为错误。`
JUDGE_VERDICT = re.compile(r"(?:正确答案|答案)\s*(?:是|为)\s*[：:]?\s*[【\[]?\s*(不正确|正确|错误)")
# 「题号后面只有一个纯答案」的行（如补写在末尾的 `69.A`、`69、正确`）——
# 这类行可以突破"题号必须递增"的守卫，因为正文枚举不可能长这样。
_BARE_ANSWER = re.compile(
    r"^(?:正确答案\s*(?:是|为)?\s*[:：]?\s*)?[【\[]?\s*([A-Ha-h]{1,6})\s*[】\]]?\s*(?:正确|错误)?\s*$"
)

# 段落内软换行（<w:br/>、<w:cr/>）当行分隔用：真卷里有整卷只用一个 <w:p>、
# 靠 <w:br/> 换行的排版，python-docx 的 p.text 会把这些行拼成一行、只留 10 行。
_BR_SPLIT = re.compile(r"<w:(?:br|cr)\b[^>]*/?>")
_WT = re.compile(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>")


def _xml_lines(fragment: str) -> list[str]:
    """把一段 w:p 的 XML 拆成若干行（尊重 <w:br/> 软换行）。"""
    out: list[str] = []
    for part in _BR_SPLIT.split(fragment or ""):
        texts = _WT.findall(part)
        if not texts:
            continue
        t = "".join(texts).replace("\u3000", " ")
        t = re.sub(r"\s+", " ", t).strip()
        if t:
            out.append(t)
    return out


def _paragraphs_from_zip(path: Path) -> list[str]:
    """python-docx 打不开时的兜底：直接读 word/document.xml 按 </w:p> 切段。

    为什么要它：2019 年深圳辅警《行政职业能力测验》真题.docx 的
    word/_rels/document.xml.rels 里有一条 `Target="../NULL"`（制作工具留下的坏关系），
    python-docx 一 open 就抛 `KeyError: "There is no item named 'NULL' in the archive"`，
    整份卷子被判"题本解析失败"。这类文件正文其实是好的，直读 XML 就能救回来。
    """
    import zipfile

    try:
        with zipfile.ZipFile(str(path)) as z:
            xml = z.read("word/document.xml").decode("utf-8", "ignore")
    except Exception:  # noqa: BLE001
        return []
    out: list[str] = []
    for frag in xml.split("</w:p>"):
        out.extend(_xml_lines(frag))
    return out


def _synth_numbers(lines: list[str], numpr: list[bool]) -> list[str]:
    """Word **自动编号**的题号重建（D14，2026-11-28 实测）。

    背景：`2021年12月12日江苏省…（网友回忆版）.docx` 前 50 道题用的是 Word 自动编号
    （`<w:numPr>`），`python-docx` 的段落文本里**不含编号**（编号只存在于 numbering.xml，
    且该文件的编号起始值被复制粘贴搞成 78/74/9/1/86/96/15/99 一堆乱值，没法按 XML 还原）。
    结果：前 50 题没有题号 → 被并进上一题题干，整卷只切出 40 题且题号错乱。

    修法（只在这种"自动编号占多数"的文档上启用）：按文档顺序，把
      · 已有显式题号的行，和
      · 自动编号且**紧随其后是选项行**（A./B./C./D.）的段落
    统一重排成 1..N 的连续题号。判据要求"后面有选项"，所以解析正文里的编号枚举、
    项目符号列表不会被误判成题目。
    """
    numbered = 0
    flagged = 0
    for i, ln in enumerate(lines):
        if numpr[i] and not Q_NO.match(ln or ""):
            flagged += 1
        elif Q_NO.match(ln or ""):
            numbered += 1
    # 只处理"自动编号明显多于显式题号"的文档，避免影响正常卷
    if flagged < 10 or flagged <= numbered:
        return lines

    def _has_options_after(idx: int) -> bool:
        for j in range(idx + 1, min(idx + 4, len(lines))):
            t = (lines[j] or "").strip()
            if not t:
                continue
            return bool(re.match(r"^\s*A\s*[.．、]", t)) or (
                "A." in t and "B." in t)
        return False

    counter = 0
    out = list(lines)
    for i, ln in enumerate(out):
        text = (ln or "").strip()
        if not text:
            continue
        m = Q_NO.match(text)
        is_stem = bool(numpr[i]) and not m and _has_options_after(i)
        if m or is_stem:
            counter += 1
            body = Q_NO.sub("", text) if m else text
            out[i] = f"{counter}. {body.strip()}"
    return out


def _paragraphs(path: Path) -> list[str]:
    out: list[str] = []
    numpr: list[bool] = []
    try:
        from docx import Document

        doc = Document(str(path))
    except Exception:  # noqa: BLE001
        return _paragraphs_from_zip(path)

    for p in doc.paragraphs:
        flag = "<w:numPr>" in p._p.xml
        for line in _xml_lines(p._p.xml):
            out.append(line)
            numpr.append(flag)
    # 表格里的题干也收（很多真卷用两列表格排版）
    for tb in doc.tables:
        for row in tb.rows:
            cells = [(c.text or "").replace("\u3000", " ").strip() for c in row.cells]
            line = " ".join([c for c in cells if c])
            if line:
                out.append(line)
                numpr.append(False)
    try:
        return _synth_numbers(out, numpr)
    except Exception:                              # noqa: BLE001 —— 重建失败退回原文
        return out


#: 题型标记（D8，2026-11-28）：学生端原来完全不分单选/多选，一律按单选入库。
#: 卷面三种写法都要认：章标题「二、多项选择题」、逐题「（多选题）」、`【题型】多选`。
_TYPE_MARK = re.compile(r"^[\s【\[]*题\s*型[\s】\]]*[:：]?\s*(单选|多选|不定项|判断|复合)")
_SECTION_TYPE = re.compile(
    r"^\s*[一二三四五六七八九十]+\s*[、.]\s*(单项选择|多项选择|不定项选择|单选|多选|判断)")
_INLINE_TYPE = re.compile(
    r"[（(【\[]\s*(单选题|多选题|不定项选择题|判断题|单选|多选|不定项|判断)\s*[）)】\]]")


def _norm_qtype(raw: str | None, default: str = "单选") -> str:
    """卷面题型写法 → 单选 / 多选 / 判断（带「题」字后缀也认）。"""
    t = (raw or "").strip()
    if not t:
        return default
    if "多选" in t or "多项" in t or "不定项" in t:
        return "多选"
    if "判断" in t:
        return "判断"
    if "单选" in t or "单项" in t:
        return "单选"
    return default


def _line_type(line: str) -> str | None:
    """这一行是不是题型标记行（章标题/【题型】）→ 返回题型；不是返回 None。

    `NFKC` 归一后再匹配：PDF 里的「二、」常是**康熙部首**U+2F02，直接匹配普通汉字会漏
    （实测 2025 广东卷两道题都因此被打成单选）。
    """
    try:
        norm = unicodedata.normalize("NFKC", line or "")
    except (TypeError, ValueError):              # pragma: no cover
        norm = line or ""
    m = _TYPE_MARK.match(norm)
    if m:
        return _norm_qtype(m.group(1))
    m = _SECTION_TYPE.match(norm)
    if m:
        return _norm_qtype(m.group(1))
    return None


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
    state_type = "单选"          # 章标题/【题型】决定的"当前默认题型"

    def flush():
        nonlocal cur
        if cur is not None:
            questions.append(cur)
            cur = None

    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        _mark = _line_type(line)
        if _mark:
            state_type = _mark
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
            _im = _INLINE_TYPE.search(line)
            _qtype = _norm_qtype(_im.group(1)) if _im else state_type
            _stem = Q_NO.sub("", line).strip()
            if _im:
                _stem = _INLINE_TYPE.sub("", _stem).strip()   # 题型标记不进题干
            cur = {
                "index": int(m.group(1)),
                "type": _qtype,
                "stem": _stem,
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


#: 判断题短写（D12，2026-11-28 实测 Word 答案）：`1.正确` / `1.√` / `1.对` 这类一行一题，
#: 原来只认 A-D 字母 → 整份判断题答案会被当成"没有题号"而全丢。
_JUDGE_TRUE = {"正确", "对", "√", "✓", "是", "t", "true", "y", "yes"}
_JUDGE_FALSE = {"错误", "错", "×", "✗", "x", "否", "f", "false", "n", "no"}
JUDGE_LINE = re.compile(
    r"^\s*(\d{1,3})\s*[\s.、．:：]+\s*(正确|错误|对|错|√|✓|×|✗|[TtFf](?![A-Za-z]))\s*[。.]?\s*$")


def judge_letter(token: str) -> str:
    """判断题结论 → 题库字母（D93 口径：正确=A、错误=B）；认不出返回空串。"""
    t = re.sub(r"\s+", "", (token or "")).lower()
    if t in _JUDGE_TRUE:
        return "A"
    if t in _JUDGE_FALSE:
        return "B"
    return ""


def parse_answer_lines(lines: Iterable[str], judge_out: set[int] | None = None) -> dict[int, str]:
    """把"答案文件"解析成 {题号: 答案}。

    支持三种真实格式：
      1. 卷末/整段全局答案表：`1-5 ABACD`、`6-10 BCDAB`（也支持 `1—5`、逗号分隔）；
      2. 逐题：`1．A`、`2：B`、`答案：C`（取最近一次出现的题号）；
      3. **逐题解析体**（真实答案 PDF 的主流形态，2026-11-26 补）：
         `1、本题考查法理学。……（一大段解析）……故正确答案为D。`
         答案在段末，靠 `故正确答案为X` / `因此正确答案是X` / `故本题选X` / `【答案】X` 取。
      4. 2026-11-27 再补 6 种（46 套真卷体检结论，见文件上方 Q_NO_SOFT 一段注释）：
         `【解析1—正确答案A】`、`第【1】题`、`1、A本题考查…`、`37本题考查…`、
         `……本题37、正确答案是：B`、判断题结论 `故表述正确/错误`（正确→A、错误→B）。

    `judge_out`（2026-11-27 新增，可选）：把**由判断题结论推出**的题号收进这个集合。
    为什么需要它：判断题的答案文件只写「故表述正确/错误」，题本里也没有 A/B/C/D 选项，
    入库后就是"有答案、无选项"，答题页渲染不出按钮。上层拿到这个集合才能把
    `[A=正确, B=错误]` 两个选项补上（见 `attach_judge_options()`）。
    默认 None 时不改变任何既有行为。
    """
    out: dict[int, str] = {}
    last_no: int | None = None
    for raw in lines:
        line = (raw or "").strip()
        if not line:
            continue

        # D12（2026-11-28）：判断题短写一行一题，如 `1.正确` / `2.×` / `3.对`
        jm = JUDGE_LINE.match(line)
        if jm:
            n = int(jm.group(1))
            _jl = judge_letter(jm.group(2))
            if _jl:
                out[n] = _jl
                if judge_out is not None:
                    judge_out.add(n)
                if last_no is None or n > last_no:
                    last_no = n
                continue

        gm = GLOBAL_ANSWER.match(line)
        if gm:
            a, b = int(gm.group(1)), int(gm.group(2))
            seq = re.sub(r"[^A-Da-d]", "", gm.group(3)).upper()
            if b >= a and len(seq) == (b - a + 1):
                for i, ch in enumerate(seq):
                    out[a + i] = ch
                continue

        # A. `【解析1—正确答案A】`：题号与答案在同一行，直接落库
        em = EXPLAIN_ANS.search(line)
        if em:
            n = int(em.group(1))
            out[n] = em.group(2).upper()[:6]
            if last_no is None or n > last_no:
                last_no = n
            continue

        # B. `第【1】题`：题号带书名号/方括号，且与答案分行
        bm = Q_NO_BRACKET.search(line)
        if bm:
            n = int(bm.group(1))
            if last_no is None or n > last_no:
                last_no = n
            continue

        # D. `37本题考查…`：题号后**没有**分隔符，只认紧跟「本题考查」的写法
        sm = Q_NO_SOFT.match(line)
        if sm:
            n = int(sm.group(1))
            if last_no is not None and n <= last_no:
                pass
            else:
                last_no = n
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
                # 正文里的枚举编号，不重置 last_no。
                # ★ 2026-11-28 例外（实测需求）：用户常常在答案文件**末尾**补一行
                #   `69.A` 来填掉"题目缺失"那种坑，但此时 last_no 已经是 100，
                #   69 <= 100 就会被这条守卫忽略 → 补了也白补（实测：追加到末尾无效，
                #   就地替换才有效）。
                #   只有在「整行去掉题号后就是一个纯答案」时才放行 —— 这种行不可能是
                #   正文里的枚举（枚举形如 `5.丢枪不报案6.…`，题号后面跟着一长串文字）。
                _bare = Q_NO.sub("", line).strip()
                if _BARE_ANSWER.match(_bare):
                    out.setdefault(n, _BARE_ANSWER.match(_bare).group(1).upper()[:6])
            else:
                last_no = n
                rest = Q_NO.sub("", line).strip()
                # C. `1、A本题考查…`：题号后紧跟答案字母再跟「本题/此题/故」
                #    多选写成 `98.AB本题考查…`，故字母允许 1-6 个；
                #    必须是「字母 + 本题/此题/该题/故/因此」，否则 `A项正确` 会被误认。
                cm = re.match(r"^([A-Ha-h]{1,6})(?=\s*(?:本题|此题|该题|故|因此))", rest)
                if cm:
                    out[last_no] = cm.group(1).upper()
                    continue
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

        # E. `……本题37、正确答案是：B`：题号+答案挤在行中间（2020-8-23 卷的 37 题）
        nm = ANS_NUM_INLINE.search(line)
        if nm:
            n = int(nm.group(1))
            out[n] = nm.group(2).upper()[:6]
            if last_no is None or n > last_no:
                last_no = n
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
            hm = None
            for pat in (ANSWER_INLINE, PICK_INLINE):
                hm = pat.search(line)
                if hm:
                    break
            if hm:
                out[last_no] = hm.group(1).upper()[:4]
                continue
            # F. 判断题：只有「故表述正确/错误」，没有 A-D 字母 → 按 D93 口径映射
            jm = JUDGE_INLINE.match(line) or JUDGE_VERDICT.search(line)
            if jm:
                out[last_no] = "A" if jm.group(1) == "正确" else "B"
                if judge_out is not None:
                    judge_out.add(last_no)
    return out


# 判断题的两个选项：与 D93 已上线的口径完全一致（A=正确 / B=错误）。
# 用户口径（2026-11-27）：判断题在试卷里就是"A/B 双选项选择题"，所以建卷时必须把这
# 两个选项真的挂上，否则学生在答题页看不到任何按钮。
JUDGE_OPTIONS: list[dict] = [{"key": "A", "value": "正确"}, {"key": "B", "value": "错误"}]


def attach_judge_options(questions: list[dict], judge_nums: Iterable[int]) -> int:
    """给「判断题」补上 A=正确 / B=错误 两个选项；返回补了几题。

    只补 `options` 为空的题（题本里本来就有选项的绝不覆盖），并把题目标 `judge=True`
    便于预览页/管理端显示。questions 用 `split_questions()` 的产出形态
    （options 是 `[{"label","text"}]`）。
    """
    nums = {int(n) for n in (judge_nums or [])}
    fixed = 0
    for q in questions:
        try:
            idx = int(q.get("index"))
        except (TypeError, ValueError):
            continue
        if idx not in nums or (q.get("options") or []):
            continue
        q["options"] = [{"label": o["key"], "text": o["value"]} for o in JUDGE_OPTIONS]
        q["judge"] = True
        fixed += 1
    return fixed

def _pdf_paragraphs(path: Path) -> list[str]:
    """PDF 取文本：**与管理端同一套抽取器**（`paper_ingest.readers.read_pdf`）。

    D7 统一（2026-11-28）：学生端原先走 pdfplumber、管理端走 PyMuPDF，两条链
    各行其是。6 份真卷实测：切题数（70/100/100）与答案条数（69/99/100）两边
    **完全一致**，差别只在阅读顺序——PyMuPDF 把题号「1.」单独成块排在题干段之后，
    学生端按"题号行之后取题干"就会抓到 63/70 个空题干；pdfplumber 按视觉行聚合，
    题干不缺。因此**文本统一到 pdfplumber**（放在 `read_pdf` 里，图片归属与扫描件
    OCR 仍由 PyMuPDF 负责），学生端直接复用，两边不会再出现两套结果。

    保留 pdfplumber / PyMuPDF / PyPDF2 三档兜底：readers 自身失败（例如依赖装坏）
    时仍能出文本，不至于让整份卷解析崩掉。
    """
    out: list[str] = []

    # 第 1 档（主路径）：统一抽取器（内部 pdfplumber 优先）
    try:
        from .paper_ingest.readers import read_pdf

        lines = read_pdf(str(path)).get("lines") or []
        out = [ln.strip() for ln in lines if ln and ln.strip()]
        if out:
            return out
    except Exception:
        out = []

    # 第 2 档：pdfplumber（换行/空白更干净）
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

