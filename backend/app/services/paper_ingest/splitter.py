# -*- coding: utf-8 -*-
"""试卷文本 → 题目草稿（P3，2026-11-09）。

**为什么是纯函数**：拆题规则最容易被"换一份卷子"打穿，必须可单测、可回归、可回放。
输入只有一个"带行的文本流"（docx 段落 / pdf 每页文本都归一成行），
输出是题目草稿列表；写库、落图、挂卷都在 `service.py`，本文件不碰数据库。

规则来源：`_run/smoke_2024_gk_parse_v3.py`（2024 国考那套卷实测 100 题/选项齐全/28 图），
把当时的踩坑原样搬过来：

  ① **题型是"段落状态"**：卷面只在少数地方写 `【题型】多选`，或章标题写「一、单项选择题」；
     从该处起，后续题默认这个题型，遇到逐题内联标记 `（多选）` 再覆盖。
  ② **内联标记会被换行切断**（`（多\\n选）`）：判定前先把整块空白去掉再匹配。
  ③ **情境材料**：`根据以下情境材料，回答 91~100 题` → 这一组题共享同一段材料，
     材料文本只挂在组内第一题上（避免 30 题重复 30 份材料）。
  ④ **PDF 换行会把汉字拆开带空格**（`会议指 出`）：`clean_cn()` 只在两个汉字之间删空格，
     英文单词与数字之间的空格保留（否则 `A 选项`、`2023 年` 会被粘错）。
"""
from __future__ import annotations

import os
import re
import unicodedata
from statistics import median
from typing import Dict, List, Optional, Sequence, Tuple

#: 题号行：`1.` / `1．` / `1、` / `第1题`（行首，最多三位数）
QNO_RE = re.compile(r"^\s*(?:第\s*)?(\d{1,3})\s*(?:题\s*)?[.．、]?\s*")
#: 更严格的一版：必须带分隔符或"第N题"，避免把 "2023 年" 当成题号
QNO_STRICT_RE = re.compile(r"^\s*(?:第\s*(\d{1,3})\s*题|(\d{1,3})\s*[.．、])\s*")
#: 宽松版：行首数字**紧跟汉字**（P1-4，2026-11-15）。这份卷里第 27、45 题印的就是
#: 「27在公安队伍建设中…」「45东江市人民群众业余文化生活十分丰富…」——**没有分隔符**，
#: 严格正则看不见它们。宽松版只在"与已识别题号连续"时才会被采纳（见 `guard_qno_starts`）。
QNO_LOOSE_RE = re.compile(r"^\s*(\d{1,3})\s*(?=[\u4e00-\u9fff])")
#: 选项行内切分：`A.` / `A、` / `A．`（含全角字母）
OPT_RE = re.compile(r"([A-DＡ-Ｄ])\s*[.．、]\s*")
#: `【题型】单选题`
MARK_RE = re.compile(r"^[\s【\[]*题\s*型[\s】\]]*[:：]?\s*(单选|多选|不定项|判断|复合)")
#: 章标题式题型：`一、单项选择题` / `二、多项选择题`
SECTION_TYPE_RE = re.compile(
    r"^\s*[一二三四五六七八九十]+\s*[、.]\s*(单项选择|多项选择|不定项选择|单选|多选|判断)")
#: 情境材料标题：`根据以下情境材料，回答 91~100 题`
SHARED_RE = re.compile(
    r"(?:根据)?(?:以下|下面|下列)?\s*情境材料\s*[，,：:]?\s*回\s*[答签]\s*"
    r"(\d{1,3})\s*[—~\-－至]+\s*(\d{1,3})\s*题")
#: 内联题型标记：`（多选）` / `（多选题）` / `【多选题】`
#: D8（2026-11-28）：2025 广东卷逐题写成 `17.（多选题）…`，旧正则只认 `（多选）`，
#: 多出来的「题」字让整条标记匹配失败 → 多选题被打成单选。
INLINE_TYPE_RE = re.compile(
    r"[（(【\[]\s*(单选题|多选题|不定项选择题|判断题|单选|多选|不定项|判断)\s*[）)】\]]")

#: 依赖图/表的措辞（用于给草稿打 `依赖图` 标记，提示管理员核对图片是否抽到）
FIGURE_HINT_RE = re.compile(r"如图|下图|上图|见表|下表|如图\d|图\s*\d")

CJK = "\u4e00-\u9fff"
#: 题型归一：卷面写法 → 内部值（与 `question_type` 的中文名对齐）
TYPE_ALIAS = {
    "单项选择": "单选", "多项选择": "多选", "不定项选择": "多选", "不定项": "多选",
    "单选": "单选", "多选": "多选", "判断": "判断",
}
#: 默认分值（卷面没写时）与默认难度（与既有真题一致：难度 3）
DEFAULT_SCORE = 1.0
DEFAULT_DIFFICULTY = 3


def _nfkc(text: str) -> str:
    """只用于**匹配**的归一：康熙部首（`⼀`U+2F00 / `⼆`U+2F02）→ 普通汉字、全角 → 半角。

    为什么不直接改原文：原文要原样入库给学生看；这里只把归一结果喂给正则。
    """
    try:
        return unicodedata.normalize("NFKC", text or "")
    except (TypeError, ValueError):                  # pragma: no cover
        return text or ""


def clean_cn(text: str) -> str:
    """删掉 PDF 换行造成的"汉字之间空格"，但保留数字/英文两侧的空格。"""
    if not text:
        return ""
    s = re.sub(rf"(?<=[{CJK}，。；：、（）“”《》！？])\s+(?=[{CJK}，。；：、（）“”《》！？])", "", text)
    s = re.sub(r"(?<=[0-9])\s+(?=[年月日时分秒题页条款项分])", "", s)
    # `2023 年 5 月` → 年份说完紧跟月份，中间的空格也一起去掉（中文排版惯例）
    s = re.sub(r"(?<=[年月日])\s+(?=[0-9])", "", s)
    return re.sub(r"[ \t]{2,}", " ", s).strip()


def _is_structural(line: str) -> bool:
    """是不是"结构性行"（题型标记 / 章标题 / 情境材料标题 / 下一个题号）。

    这些行**不能**被当成上一个选项的续行 —— 否则题型标题会被拼进选项文本里
    （实测：`2、…A．警告 B．拘役 …` 后面的 `二、多项选择题（每题 2 分）`
    会被接到 D 选项尾巴上）。
    """
    text = line or ""
    if MARK_RE.match(text) or SECTION_TYPE_RE.match(text):
        return True
    if SHARED_RE.search(text) or qno_of(text) is not None:
        return True
    # `一、…` / `（一）…` 这种章节序号行也视作结构行
    return bool(re.match(r"^\s*[（(]?\s*[一二三四五六七八九十]+\s*[）)]?\s*[、.]", text))


def _norm_type(raw: Optional[str], default: str = "单选") -> str:
    if not raw:
        return default
    for key, value in TYPE_ALIAS.items():
        if key in raw:
            return value
    # D8（2026-11-28）：兼容带「题」字后缀的写法（多选题 / 单选题 / 判断题）
    tail = raw.rstrip("题")
    if tail and tail != raw:
        for key, value in TYPE_ALIAS.items():
            if key in tail:
                return value
    return default


def qno_of(line: str) -> Optional[int]:
    """这一行是不是题号起始行？是就返回题号，否则 None。

    为什么要两套正则：`1.` 这种宽松规则会把「2023 年 5 月」当成第 2023 题，
    所以**必须**带分隔符或写成「第 N 题」；`QNO_RE` 只用于从题号行里"切掉"题号前缀。
    """
    m = QNO_STRICT_RE.match(line or "")
    if not m:
        return None
    raw = m.group(1) or m.group(2) or ""
    if not raw.isdigit():
        return None
    no = int(raw)
    return no if 1 <= no <= 999 else None


def _strip_qno(line: str) -> str:
    m = QNO_STRICT_RE.match(line or "")
    if m:
        return line[m.end():]
    m2 = QNO_LOOSE_RE.match(line or "")
    return line[m2.end():] if m2 else (line or "")


def qno_of_loose(line: str) -> Optional[int]:
    """行首「数字+汉字」→ 题号（宽松版，仅供 `guard_qno_starts` 在连续位置采纳）。"""
    m = QNO_LOOSE_RE.match(line or "")
    if not m:
        return None
    no = int(m.group(1))
    return no if 1 <= no <= 999 else None


#: 行内任意位置的题号（`的46.为提升…` 这种：OCR 框从半句开始）
QNO_ANY_RE = re.compile(r"(?<!\d)(\d{1,3})\s*[.．、]")


def locate_qno_in_line(text: str, allowed, *, max_prefix: int = 8) -> Optional[str]:
    """题号不在行首时把它削到行首（Q5 实测缺陷③）。`allowed` 是允许的题号集合。

    为什么需要：300dpi 条带重跑有时从半句开始出框（`的46.为提升地铁站…`），
    这种行 `qno_of()` 看不见，于是**补回了却仍不成题**（第 45 题吞掉第 46 题就是这样）。
    只在前缀很短（≤`max_prefix` 字）时动手，避免把正常句子削掉。
    """
    body = text or ""
    for m in QNO_ANY_RE.finditer(body):
        no = int(m.group(1))
        if no in set(allowed or ()) and m.start() <= max_prefix:
            return body[m.start():]
    return None


def looks_like_question_start_loose(line: str) -> bool:
    """宽松题号版"像不像题干行"（判据与严格版一致，只是去前缀的正则不同）。"""
    if qno_of_loose(line) is None:
        return False
    m = QNO_LOOSE_RE.match(line or "")
    tail = (line or "")[m.end():].strip() if m else ""
    if len(tail) < QNO_MIN_TAIL:
        return False
    return len(CJK_RE.findall(tail)) >= QNO_MIN_CJK


# ==================== P1：题号自洽（2026-11-15）====================
# 41 页真卷实测：题号 8 个缺号、5 组重号。重号里 1 / 4 是**图内数字**被当成题号
# （p28「1.12-2」楼层图标注、p12「4.小时以内数封定神」流程图串读），79/80 是**影印重复页**，
# 98 是**题号行被拆成两框**。所以除了「页级去重」（readers），行级还要三条约束。
#: 题号后至少这么多字符（"1.12-2" 去掉 "1." 只剩 5 个，挡掉）
QNO_MIN_TAIL = 6
#: 题号后至少这么多汉字（"33.40%" "125.60%" 一个汉字都没有，挡掉）
QNO_MIN_CJK = 3
#: 一键关掉题号自洽（`PAPER_QNO_GUARD=0`），回到"行首有题号就当新题"的旧行为
QNO_GUARD_ENV = "PAPER_QNO_GUARD"
#: 折行题号合并：两行 y 差上限（200dpi 下正文行距约 60px）
HALF_LINE_MAX_GAP = 60.0
#: 宽松题号只允许出现在"上一个已识别题号 +1 ~ +N"的窗口里（防止把 `2024年` 当题号）
LOOSE_WINDOW = 3


def qno_guard_enabled() -> bool:
    """题号自洽开关（`PAPER_QNO_GUARD=0/off/false` 关闭，默认开）。"""
    raw = (os.environ.get(QNO_GUARD_ENV) or "1").strip().lower()
    return raw not in ("0", "off", "false", "no")


def looks_like_question_start(line: str) -> bool:
    """行首题号**且**像一句真题干的开头（P1）。

    只挡"看起来一定不是题干"的行：题号后面太短（`1.12-2`）、或者几乎没有汉字
    （`125.60%` / `685`）。宁松勿紧——真正的题干哪怕短，只要≥3 个汉字就放行。
    """
    if qno_of(line) is None:
        return False
    tail = _strip_qno(line).strip()
    if len(tail) < QNO_MIN_TAIL:
        return False
    return len(CJK_RE.findall(tail)) >= QNO_MIN_CJK


def _is_section_header(line: str) -> bool:
    """题型标记 / 章节标题行（`二、多项选择题` / `【题型】单选` / `（一）…`）。"""
    text = (line or "").strip()
    if not text:
        return False
    if MARK_RE.match(text) or SECTION_TYPE_RE.match(text):
        return True
    return bool(re.match(r"^\s*[（(]?\s*[一二三四五六七八九十]+\s*[）)]?\s*[、.]", text))


def guard_qno_starts(rows: List[dict]) -> tuple:
    """按行做题号自洽 → `(starts, issues)`。

    `rows` 是按阅读顺序、已去噪、**保留坐标**的行（`[{"text": ...}, ...]`）。
    `starts` 是 `[(行下标, 题号)]`，直接交给 `split_questions(starts=...)`。

    三条规则（被挡的行**不删**，只是不当成新题起点，文字仍归到上一题）：
      1. 必须 `looks_like_question_start`（挡图内数字/百分比）；
      2. 同一题号只能出现一次（挡影印重复页与折行重复）；
      3. 唯一的例外是**分段重新编号**：中间出现过题型/章节标题，则允许小号重启（记 `restarts`）。

    外加 P1-4 的"宽松题号"：原卷把第 27、45 题印成「27在…」「45东江市…」（没有分隔符），
    严格正则看不见。仅在**紧接上一个已识别题号（+1 ~ +LOOSE_WINDOW）**且未被占用时才采纳，
    命中记进 `loose`，便于事后核对。
    """
    starts: List[tuple] = []
    rejected: List[dict] = []
    dup_dropped: List[dict] = []
    restarts: List[int] = []
    loose_used: List[int] = []
    first_seen: Dict[int, int] = {}      # 题号 → 首次出现时的"段号"
    last_no: Optional[int] = None
    section = 0
    for idx, row in enumerate(rows):
        text = (row.get("text") or "").strip()
        if _is_section_header(text):
            section += 1
            continue
        no = qno_of(text)
        is_loose = False
        if no is None:
            cand = qno_of_loose(text)
            if (cand is not None and last_no is not None
                    and last_no < cand <= last_no + LOOSE_WINDOW
                    and cand not in first_seen
                    and looks_like_question_start_loose(text)):
                no, is_loose = cand, True
        if no is None:
            continue
        if not is_loose and not looks_like_question_start(text):
            rejected.append({"no": no, "text": text[:48]})
            continue
        prev_section = first_seen.get(no)
        if prev_section is not None and prev_section >= section:
            dup_dropped.append({"no": no, "text": text[:48]})
            continue
        if prev_section is not None:
            restarts.append(no)
        first_seen[no] = section
        starts.append((idx, no))
        last_no = no
        if is_loose:
            loose_used.append(no)
    return starts, {"rejected": rejected, "dup_dropped": dup_dropped,
                    "restarts": restarts, "loose": loose_used}


def merge_split_qno_rows(rows: List[dict]) -> tuple:
    """同一题号在**相邻两行**各出一次（题号行被 OCR 拆成两框）→ 合并成一行，取长的那行。

    实测 p40：y=1081「98.为了提高反诈室」（半行）+ y=1125「98.为了提高反诈宣传的精准性…」（完整行）。
    合并后题号只出现一次，`split_questions` 拿到的题干就是完整那句。
    """
    out: List[dict] = []
    merged: List[dict] = []
    i = 0
    while i < len(rows):
        cur = rows[i]
        nxt = rows[i + 1] if i + 1 < len(rows) else None
        no = qno_of((cur or {}).get("text") or "")
        same_no = (
            nxt is not None
            and no is not None
            and qno_of(nxt.get("text") or "") == no
            and int(nxt.get("page") or 0) == int(cur.get("page") or 0)
            and abs(float(nxt.get("y") or 0.0) - float(cur.get("y") or 0.0)) <= HALF_LINE_MAX_GAP
        )
        if same_no:
            keep = cur if len(cur["text"]) >= len(nxt["text"]) else nxt
            out.append(keep)
            merged.append({"no": no, "kept": keep["text"][:48]})
            i += 2
            continue
        out.append(cur)
        i += 1
    return out, merged


def split_options(block: List[str], *, body_from: Optional[set] = None) -> tuple:
    """把一块内容拆成 (题干, {A..D})。

    - 选项可以一行多个（`A.甲 B.乙 C.丙 D.丁`），也可以每行一个；
    - 选项文本跨行时会**续接到当前选项**（PDF 经常把长选项折行）；
    - 第一个选项之前的行都算题干。

    :param body_from: 块内**行下标**集合：这些行虽然长得像题号行，但题号自洽判定它们
        不是新题起点（`1.12-2` 这类图内标注）。把它们**当正文**处理而不是当结构性行丢掉
        —— 否则"被挡掉的假题号"会连文字一起消失（P1，2026-11-15）。
    """
    skip_structural = body_from or set()
    stem: List[str] = []
    options: Dict[str, str] = {"A": "", "B": "", "C": "", "D": ""}
    current: Optional[str] = None
    for idx, raw in enumerate(block):
        line = (raw or "").strip()
        if not line or MARK_RE.match(line):
            continue
        if idx in skip_structural:
            if current:
                options[current] = f"{options[current]} {line}".strip()
            else:
                stem.append(line)
            continue
        if _is_structural(line):
            # 结构性行终止"选项续行"状态；否则标题会被吸进上一个选项
            current = None
            continue
        hits = list(OPT_RE.finditer(line))
        if hits:
            head = line[:hits[0].start()].strip()
            if head:
                if current is None:
                    stem.append(head)
                else:
                    options[current] = f"{options[current]} {head}".strip()
            for i, m in enumerate(hits):
                key = m.group(1).translate(str.maketrans("ＡＢＣＤ", "ABCD"))
                if key not in options:       # 只认 A–D，E 及以后当作正文
                    current = None
                    continue
                end = hits[i + 1].start() if i + 1 < len(hits) else len(line)
                options[key] = line[m.end():end].strip()
                current = key
        elif current:
            options[current] = f"{options[current]} {line}".strip()
        else:
            stem.append(line)
    return clean_cn("".join(stem)), {k: clean_cn(v) for k, v in options.items()}


def option_overwrites(block: List[str]) -> List[str]:
    """同一题号块里出现**第二组**同名选项字母 → 返回被覆盖的字母（T6，2026-11-15）。

    这是「下一题的题号行被 OCR 整行漏掉、两题并成一块」的直接症状：
    `split_options` 里 `options[key] = ...` 是直接赋值，后一组会**静默覆盖**前一组，
    于是题面看起来"四选项齐全"、一个 flag 都没有（第 5 题吃掉第 6 题就是这样）。
    这里**只检测、不改拆题行为**：拆错比不拆更难查，先让人一眼看见。
    """
    seen = set()
    dup: List[str] = []
    for raw in block or []:
        line = (raw or "").strip()
        if not line or MARK_RE.match(line) or _is_structural(line):
            continue
        for m in OPT_RE.finditer(line):
            key = m.group(1).translate(str.maketrans("ＡＢＣＤ", "ABCD"))
            if key in seen and key not in dup:
                dup.append(key)
            seen.add(key)
    return dup


def repair_option_tags(items: List[dict], *, band_px: float = 40.0) -> List[dict]:
    """T3（2026-11-14）：把**丢了 `A-D` 标签**的选项行按缩进带补回标签。

    真机缺陷：第 3 题 C 行 OCR 输出成 `坚持以人民安全为宗旨`（标签被吃掉），
    `split_options` 把它当成 B 的续行 → C 空、B 变长。这里在拆题前修：

    1. 按题号把行分块；取本题**已有标签选项**的 `x` 中位数当缩进带（实测 264.3）；
    2. 块内无标签行若 `x` 落在缩进带 ±`band_px`（C 行 278.4，差 12–14px）→ 判为新选项；
    3. 按 `A→B→C→D` 里**缺的字母顺序**补标签（不猜内容，只补字母）。

    输入输出都是带 `x` 的行字典（`readers._layout_lines` 的产物）；没有坐标时不要调用。
    """
    starts = [i for i, it in enumerate(items) if qno_of(it.get("text") or "")]
    if not starts:
        starts = [0]                                # 一页里没有题号行（题目从上一页续过来）
    elif starts[0] != 0:
        starts.insert(0, 0)                         # 页首那段也要成块，否则开头几行永远修不到

    for k, start in enumerate(starts):
        end = starts[k + 1] if k + 1 < len(starts) else len(items)
        block = range(start, end)
        tagged = []
        for i in block:
            text = (items[i].get("text") or "").strip()
            m = OPT_RE.match(text)
            if m:
                tagged.append((items[i].get("x") or 0.0,
                               m.group(1).translate(str.maketrans("ＡＢＣＤ", "ABCD"))))
        if not tagged:
            continue
        band = median([x for x, _ in tagged])
        have = {letter for _, letter in tagged}
        missing = [c for c in "ABCD" if c not in have]
        if not missing:
            continue
        for i in block:
            if not missing:
                break
            text = (items[i].get("text") or "").strip()
            if not text or OPT_RE.match(text) or MARK_RE.match(text) or _is_structural(text):
                continue
            x = items[i].get("x")
            if x is None or abs(float(x) - band) > band_px:
                continue                            # 缩进不符：多半是题干续行，别动
            tag = missing.pop(0)
            items[i]["text"] = f"{tag}.{text}"
    return items


def _scan_type_state(lines: List[str]) -> Dict[int, str]:
    """扫一遍题型标记，产出「行号 → 从这行起默认题型」。

    D8（2026-11-28 实测：2025 广东公安卷）：PDF 里的中文数字常用**康熙部首**字符
    （`⼀` U+2F00 / `⼆` U+2F02 / `⼩` U+2F29）而不是普通汉字（`一` U+4E00）。
    正则 `[一二三…]` 匹配不到 → 「二、多项选择题」整行被忽略 → 全卷题型停在"单选"，
    于是 24 道多选题被打成单选答案被判"题型冲突"。
    修法：匹配前统一做 `NFKC` 归一（康熙部首 → 普通汉字），**原文不动**（只用归一结果判断）。
    """
    marks: Dict[int, str] = {}
    for i, line in enumerate(lines):
        raw = line or ""
        norm = _nfkc(raw)
        m = MARK_RE.match(norm)
        if m:
            marks[i] = _norm_type(m.group(1))
            continue
        m = SECTION_TYPE_RE.match(norm)
        if m:
            marks[i] = _norm_type(m.group(1))
    return marks


def _default_type_for(line_no: int, marks: Dict[int, str]) -> str:
    state = "单选"
    for at in sorted(marks):
        if at < line_no:
            state = marks[at]
        else:
            break
    return state


def split_questions(lines: List[str], *, default_type: str = "单选",
                    starts: Optional[Sequence[Tuple[int, int]]] = None) -> List[dict]:
    """文本行 → 题目草稿列表。**不做任何 IO**，纯内存。

    :param starts: 可选的"题号起点"清单 `[(行下标, 题号)]`。给了就用它，不再自己扫行首
        （P1，2026-11-15：`readers.read_pdf_ocr` 有坐标，能在**行级**做题号自洽，
        挡掉图内数字/重复页/折行重复；纯文本调用方不传 → 行为与旧版完全一致）。
    """
    norm = [(ln or "").replace("\u3000", " ").rstrip() for ln in lines]
    if starts is None:
        start_pairs = [(i, no) for i, ln in enumerate(norm) for no in [qno_of(ln)] if no]
    else:
        start_pairs = [(int(i), int(no)) for i, no in starts if 0 <= int(i) < len(norm)]
    if not start_pairs:
        return []
    marks = _scan_type_state(norm)

    # 情境材料：从"回答 X~Y 题"那一行起，到下一个题号行为止的正文
    shared_spans: List[tuple] = []      # (起始行, 题号下限, 上限, 材料文本)
    for i, ln in enumerate(norm):
        m = SHARED_RE.search(ln or "")
        if not m:
            continue
        lo, hi = int(m.group(1)), int(m.group(2))
        if hi < lo:
            lo, hi = hi, lo
        nxt = next((s for s, _ in start_pairs if s > i), len(norm))
        body = " ".join(x.strip() for x in norm[i + 1:nxt]
                        if x.strip() and not qno_of(x))
        shared_spans.append((i, lo, hi, clean_cn(body)))

    items: List[dict] = []
    # 只在"调用方给了 starts"时才区分"假题号行"：没给就不改旧行为（纯文本调用方）
    start_lines = {i for i, _ in start_pairs}
    fake_lines = ({i for i, ln in enumerate(norm) if qno_of(ln) is not None} - start_lines
                  if starts is not None else set())
    for idx, (line_no, no) in enumerate(start_pairs):
        end = start_pairs[idx + 1][0] if idx + 1 < len(start_pairs) else len(norm)
        block = [norm[j] for j in range(line_no, end)]
        # 块里如果出现了下一段情境材料的标题（"根据以下情境材料，回答 4~5 题"），
        # 从那一行起的内容属于**下一组**，不属于本题 —— 截断，否则材料正文会被吸进上一题题干
        for k, ln in enumerate(block):
            if k > 0 and SHARED_RE.search(ln or ""):
                block = block[:k]
                break
        block[0] = _strip_qno(block[0])
        # 假题号行（题号自洽挡掉的）当正文，不丢字
        body_from = {j - line_no for j in fake_lines if line_no <= j < end} if fake_lines else None
        stem, options = split_options(block, body_from=body_from)
        # D8（2026-11-28）：题型标记是"排版信息"，不该留在题干里给学生看
        #   （实测 2025 广东卷每题题干都带「（多选题）」，会一路显示到答题页和解析页）
        stem = INLINE_TYPE_RE.sub("", stem or "").strip()

        joined = re.sub(r"\s+", "", " ".join(x.strip() for x in block))
        m = INLINE_TYPE_RE.search(joined)
        qtype = _norm_type(m.group(1)) if m else _default_type_for(line_no, marks)
        if not m and _default_type_for(line_no, marks) == "单选" and default_type != "单选":
            qtype = default_type

        shared, section = "", 0
        for s_idx, (sec_line, lo, hi, body) in enumerate(shared_spans, 1):
            if lo <= no <= hi and sec_line < line_no:
                shared, section = body, s_idx
                break

        flags: List[str] = []
        if not all(options[k] for k in "ABCD"):
            missing = [k for k in "ABCD" if not options[k]]
            flags.append(f"选项不全({'/'.join(missing)})")
        # T3（2026-11-14）：某选项比同题其它选项长 3 倍以上 → 可能把两行/两题粘在一起，
        # 给个标记让人一眼看到（不自动切，切错比不切更难查）
        lens = [len(options[k]) for k in "ABCD" if options[k]]
        if len(lens) >= 3:
            med = median(lens)
            if med and max(lens) > max(3 * med, 120):
                flags.append("选项可能粘连")
        # T6（2026-11-15）：同一块里选项字母重复 = 后一组覆盖前一组（多半是下一题的题号行被漏）
        dups = option_overwrites(block)
        if dups:
            flags.append(f"选项被覆盖({'/'.join(dups)})")
        if FIGURE_HINT_RE.search(stem + shared):
            flags.append("依赖图")
        if len(stem) < 4:
            flags.append("题干过短")

        items.append({
            "no": no,
            "type": qtype,
            "stem": stem,
            "options": options,
            "shared": shared,
            "section": section,
            "images": [],
            "flags": flags,
        })
    return items


CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def is_junk_item(item: dict) -> bool:
    """这条"题"是不是图表/答案行凑出来的假题（F3，2026-11-15）。

    整卷里图表页/答案页的标签（`800`、`125.60%`、`C.` 这种）会被拆成"题号 + 题干"，
    整页过滤（F1/F2）挡掉大部分，但混排在正常页里的零星标签还得按**题**兜底。
    只做两条安全判定，不清洗正文：
      ①题干里一个中文都没有（纯数字/符号/英文 —— 图表数据行的典型形态）；
      ②四个选项全空 **且** 题干不足 15 字（长材料题允许暂时没选项；有选项的一律保留）。
    """
    stem = (item.get("stem") or "").strip()
    if not CJK_RE.search(stem):
        return True
    options = item.get("options") or {}
    return (not any(options.values())) and len(stem) < 15


def drop_junk_items(items: List[dict]) -> tuple:
    """丢掉假题 → `(保留的题, 丢掉几条)`。"""
    kept = [it for it in items if not is_junk_item(it)]
    return kept, len(items) - len(kept)


def draft_warnings(items: List[dict], *, expected: Optional[int] = None) -> List[str]:
    """整卷级告警（给管理员一眼看质量，不要埋在 100 行里）。"""
    out: List[str] = []
    if not items:
        return ["没有拆出题目：请确认文件是「题本」（不是答案/解析），或这份排版需要人工处理"]
    numbers = [it["no"] for it in items]
    if len(numbers) != len(set(numbers)):
        dup = sorted({n for n in numbers if numbers.count(n) > 1})
        out.append(f"题号重复：{dup[:10]}{' 等' if len(dup) > 10 else ''}")
    top = max(numbers)
    # 缺号下界用**卷内最小题号**而不是 1：拆分上传（只传从 p15 起的片段）时，
    # 从 1 算会把 1–43 全报成缺号（Q5 探针实测 3 页片段报过"缺号 44 个"，完全误导）。
    lo = min(numbers)
    missing = sorted(set(range(lo, top + 1)) - set(numbers))
    if missing:
        out.append(f"题号缺号 {len(missing)} 个：{missing[:12]}{' 等' if len(missing) > 12 else ''}")
    if expected:
        if len(items) != expected:
            out.append(f"题量 {len(items)} 与预期 {expected} 不一致")
    bad = [it["no"] for it in items if any(f.startswith("选项不全") for f in it["flags"])]
    if bad:
        out.append(f"选项不全 {len(bad)} 题：{bad[:12]}{' 等' if len(bad) > 12 else ''}")
    figures = [it["no"] for it in items if "依赖图" in it["flags"]]
    if figures:
        out.append(f"依赖图/表 {len(figures)} 题（确认前请核对图片是否抽到）：{figures[:12]}")
    sections = {it["section"] for it in items if it["section"]}
    if sections:
        out.append(f"情境材料 {len(sections)} 组（材料挂在组内第一题上）")
    return out
