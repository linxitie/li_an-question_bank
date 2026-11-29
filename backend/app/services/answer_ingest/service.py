# -*- coding: utf-8 -*-
"""答案草稿服务（P4，2026-11-09）：解析 → 校验 → 入库。

分工：
  · `extractor.py`  纯函数（读文本、四层取答案、幻影题号）—— 可单测；
  · 本文件         需要 DB 的部分：与卷的题型对齐、冲突判定、写入 `question_bank`。

**重要：只写答案与解析，不动题干/选项/题型。** 题型以 `question_bank.type_id` 为准，
用来做"单选应 1 个字母、多选应 ≥2"的交叉校验 —— 这条校验是本轮最能抓错的手段
（实测抓到 2017 江苏 #87 被读成 A，真实答案是 ABCD）。

写入策略（用户 2026-11-09 拍板）：
  · **默认只填空位**（`answer` 为空才写）；
  · 库里已有不同答案 → 计入 `kept`，只有显式 `overwrite=True` 才覆盖；
  · `answer_analysis` 一起写（解析正文是现成素材，Q3 要）；
  · **不重算历史成绩**（`exam_record` 不动），只影响之后的新考试。
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Set, Tuple

from sqlalchemy.orm import Session

from ...models.models import (ExamPaper, PaperAnswerDraft, PaperQuestionRelation,
                              QuestionBank)
from .. import paper_meta_parser as _meta
from . import extractor

logger = logging.getLogger(__name__)

#: 保留期（与导题草稿一致：30 天）
RETENTION_DAYS = 30
#: 支持的文件类型
SUPPORTED_EXTS = ("pdf", "docx", "xlsx", "xls", "txt", "csv")
#: 题型 id → 中文（实测库里只有 1=单选 / 2=多选）
TYPE_NAME = {1: "单选", 2: "多选"}
#: 答案扫描件识别 dpi（D10，2026-11-28）：200dpi 会把被斜向水印压住的题号行/结论行整行漏掉
ANSWER_OCR_DPI = 300
#: 扫描件"每页文本"在 meta 里的私有键（2026-11-29 定点二值化用，不返回给前端）
PAGE_TEXTS_KEY = "_ocr_page_texts"
#: 题号行正则：`12.` / `12、` / `12．`（行首）——只用来在页内找"跳号边界"
_Q_NO_LINE = re.compile(r"(?m)^\s*(\d{1,3})\s*[．.、]")

# ==================== 「传错卷」一致性校验（A4，2026-11-24）====================
#
# 用户需求：**系统检测到上传的答案和试卷不符时，不予通过并提示"答案与试卷不符"**。
# 只做高置信度判定（宁可放过、不可错杀），三条硬规则 + 两条软提示：
#   H1 年份矛盾：答案里写 2018、卷是 2019 → 不符
#   H2 地区矛盾：答案里写「浙江」、卷是「北京」→ 不符
#   H3 覆盖率过低：识别题数 < 卷题数 60% → 疑似截断/传错卷
#   H4 冲突率过高：卷已有答案覆盖 ≥80% 且新答案冲突 ≥50% → 疑似传错卷
#   W1 冲突 20%–50% / W2 题号缺失 10%–40% → 放行但提示
# 判定结果写进草稿 message，硬规则命中则 status=failed（不能 apply）。
#: 题号覆盖率低于此值 → 判定不符
MIN_COVER_RATIO = 0.60
#: 卷已有答案覆盖率高于此值才启用"冲突率"判定（否则库里没答案，冲突无意义）
EXISTING_COVER_RATIO = 0.80
#: 与已有答案冲突率 ≥ 此值 → 判定不符
MAX_CONFLICT_RATIO = 0.50
#: 冲突率 ≥ 此值（但未到硬阈值）→ 软提示
WARN_CONFLICT_RATIO = 0.20

#: 标题窗口里取年份（4 位、1990–2100）
_YEAR_RE = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")


def _first_year(probe: str) -> Optional[int]:
    """取标题窗口里**第一个**年份（不取最后一个：正文里的「1997年刑法」会带歪）。"""
    for m in _YEAR_RE.finditer(probe or ""):
        year = int(m.group(1))
        if 1990 <= year <= 2100:
            return year
    return None


def _first_region(probe: str) -> tuple:
    """取标题窗口里**最早出现**的地区（按出现位置，而不是按映射表顺序）。

    为什么不能直接用 `paper_meta_parser.parse_region`：它按 REGIONS 固定顺序匹配，
    只要正文里出现"北京市公安局"就会把浙江答案判成北京。这里改成"谁先出现算谁"。
    """
    text = probe or ""
    best = None
    for code, name, pattern in _meta.REGIONS:
        m = pattern.search(text)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), code, name)
    return (best[1], best[2]) if best else (None, None)


def _paper_identity(db: Session, paper_id: int) -> dict:
    """取卷的"身份三件套"：编号 / 年份 / 地区，供一致性校验比对。"""
    row = db.query(ExamPaper).filter(ExamPaper.paper_id == paper_id).first()
    if row is None:
        return {"code": "", "year": None, "region_code": None, "region_name": None, "name": ""}
    code = (row.paper_code or "").strip()
    year = None
    region_code = None
    for seg in code.split("-"):
        seg = seg.strip().upper()
        if len(seg) == 4 and seg.isdigit():
            year = int(seg)
        elif seg in _meta.REGION_BY_CODE:
            region_code = seg
    return {
        "code": code,
        "year": year,
        "region_code": region_code,
        "region_name": _meta.REGION_BY_CODE.get(region_code or "", ""),
        "name": (row.paper_name or "").strip(),
    }


def check_paper_match(db: Session, *, paper_id: int, text: str, source_name: str,
                      items: List[dict], questions: Dict[int, dict]) -> dict:
    """判断"这份答案是不是这张卷的"。

    返回 `{"ok": bool, "reason": str, "warnings": [str], "detail": dict}`。
    `ok=False` 时调用方把草稿置 failed 并把 reason 写进 message（用户可见"答案与试卷不符"）。
    全部信号都在**解析得到的文本 + 文件名 + 卷编号/卷名 + 题号集合**上判断，不猜内容。
    """
    ident = _paper_identity(db, paper_id)
    # **只看"标题窗口"**（文件名 + 正文前 220 字）：
    # 答案 PDF 的标题一般就写着「2018年浙江省…答案及解析」；正文里的"1997年刑法""北京市公安局"
    # 属于题目内容，不能拿来判年份/地区（第一版就是因为扫全文，把 2018 浙江答案判成了 1997）。
    probe = f"{source_name}\n{text[:220]}"
    ans_year = _first_year(probe)
    ans_region_code, ans_region_name = _first_region(probe)

    detail = {
        "paper_code": ident["code"],
        "paper_year": ident["year"],
        "paper_region": ident["region_name"],
        "answer_year": ans_year,
        "answer_region": ans_region_name,
        "recognized": len({it["no"] for it in items}),
        "questions": len(questions),
    }

    # H1 年份矛盾（两者都有值且不相等）
    if ident["year"] and ans_year and ident["year"] != ans_year:
        return {"ok": False,
                "reason": f"答案年份 {ans_year} 与试卷年份 {ident['year']} 不符"
                          f"（卷 {ident['code']}）",
                "warnings": [], "detail": detail}

    # H2 地区矛盾（两者都有值且不相等；国考/联考与省份互斥）
    if ident["region_code"] and ans_region_code and ident["region_code"] != ans_region_code:
        return {"ok": False,
                "reason": f"答案地区「{ans_region_name}」与试卷地区「{ident['region_name']}」不符"
                          f"（卷 {ident['code']}）",
                "warnings": [], "detail": detail}

    # H3 题号覆盖率过低
    covered = detail["recognized"]
    total_q = len(questions)
    if total_q and covered / total_q < MIN_COVER_RATIO:
        return {"ok": False,
                "reason": f"只识别到 {covered} 题、卷共 {total_q} 题"
                          f"（不足 {int(MIN_COVER_RATIO * 100)}%），疑似截断或传错卷",
                "warnings": [], "detail": detail}

    # H4 / W1 与卷内已有答案的冲突率
    warnings: List[str] = []
    with_answer = [q for q in questions.values() if q["current_answer"]]
    if total_q and len(with_answer) / total_q >= EXISTING_COVER_RATIO:
        same = 0
        differ = 0
        for it in items:
            q = questions.get(it["no"])
            if not q or not q["current_answer"] or not it.get("answer"):
                continue
            if q["current_answer"].upper() == (it.get("answer") or "").upper():
                same += 1
            else:
                differ += 1
        compared = same + differ
        if compared:
            ratio = differ / compared
            detail["conflict_ratio"] = round(ratio, 3)
            if ratio >= MAX_CONFLICT_RATIO:
                return {"ok": False,
                        "reason": f"与卷内已有答案冲突 {differ}/{compared} 题"
                                  f"（{int(ratio * 100)}%），疑似传错卷",
                        "warnings": [], "detail": detail}
            if ratio >= WARN_CONFLICT_RATIO:
                warnings.append(f"与卷内已有答案冲突 {differ}/{compared} 题"
                                f"（{int(ratio * 100)}%），请重点核对是否传错卷")

    # W2 题号缺失（有缺失但未到硬阈值）
    miss = total_q - covered
    if total_q and miss > 0 and miss / total_q >= 0.10:
        warnings.append(f"还差 {miss} 题没在这份文件里（{int(miss / total_q * 100)}%）")

    return {"ok": True, "reason": "", "warnings": warnings, "detail": detail}



class AnswerIngestError(ValueError):
    """可预期的业务错误（调用方转 400/409）。"""


# ------------------------------------------------------------------ 读文件
def pdf_text_layer_empty(abs_path: str, *, sample: int = 3) -> bool:
    """扫描件判定（P4，2026-11-13；D15 2026-11-28 修）。

    为什么要单独一个函数：路由需要**在解析之前**决定"走同步还是异步"，
    而 `read_text_of()` 是重量级操作（扫描件会直接触发 OCR，几分钟）。

    D15：原来只判"前 N 页有没有**一个**非空白字符"。实测 2022-7-10 那份答案 PDF
    每页只有水印 `淘宝搜【和诗教育`（48 页共 299 字 ≈ 6 字/页），于是被判"有文字层"
    → 不 OCR → `_extract_items` 得到 **0 条答案**（上传会报"没识别出任何题号"）。
    现在与 `ocr_service.needs_ocr` **同一口径**：按"每页字符密度 < 40"判定扫描件。
    """
    try:
        from ..ocr_service import needs_ocr

        return bool(needs_ocr(abs_path))
    except Exception:                              # noqa: BLE001  回退到旧的"前 N 页"判据
        pass
    try:
        import pymupdf
    except ImportError:                            # pragma: no cover
        return False
    try:
        doc = pymupdf.open(abs_path)
    except Exception:                              # noqa: BLE001  坏文件交给后面的解析去报错
        return False
    try:
        n = min(sample, doc.page_count)
        for i in range(n):
            if (doc[i].get_text() or "").strip():
                return False
        return n > 0
    finally:
        doc.close()


def read_text_of(abs_path: str, ext: str, *, meta: Optional[dict] = None,
                 progress=None) -> str:
    """把 pdf / docx / xlsx / txt 统一读成文本（分行）。

    `meta`（可选，出参）：调用方传一个 dict 进来，扫描件走 OCR 时会把识别信息
    （页数/耗时/失败页）塞进 `meta["ocr"]`，用于在草稿提示里如实说明"这是 OCR 出来的"。
    文字版链路从不写这个键。
    """
    ext = (ext or "").lower().lstrip(".")
    if ext == "pdf":
        try:
            import pymupdf
        except ImportError as exc:                 # pragma: no cover
            raise AnswerIngestError("当前环境没有 PyMuPDF，无法解析 PDF") from exc
        try:
            doc = pymupdf.open(abs_path)
        except Exception as exc:                   # noqa: BLE001
            raise AnswerIngestError(f"这个 pdf 打不开（可能已加密或损坏）：{exc}") from exc
        try:
            text = "\n".join((doc[i].get_text() or "") for i in range(doc.page_count))
        finally:
            doc.close()
        # D15（2026-11-28）：不能只看"有没有字"——扫描件上常带水印文字层（如 `淘宝搜【和诗教育`），
        #   48 页只有 299 字，会被当成"文字版"直接返回 → 后面 `_extract_items` 得到 0 条答案。
        #   判据改成 `pdf_text_layer_empty`（= 每页字符密度 < 40），命中就转 OCR。
        if text.strip() and not pdf_text_layer_empty(abs_path):
            return text
        # 文字层为空/几乎为空 = 扫描图片版 → OCR sidecar（P1，2026-11-12 批准）
        return _read_scanned_pdf(abs_path, meta, progress=progress)
    if ext == "docx":
        try:
            from docx import Document
            doc = Document(abs_path)
        except Exception as exc:                   # noqa: BLE001
            raise AnswerIngestError(f"这个 docx 打不开：{exc}") from exc
        lines = [p.text for p in doc.paragraphs if (p.text or "").strip()]
        for table in doc.tables:
            for row in table.rows:
                joined = " ".join((c.text or "").strip() for c in row.cells).strip()
                if joined:
                    lines.append(joined)
        return "\n".join(lines)
    if ext in ("xlsx", "xls"):
        try:
            import openpyxl
            wb = openpyxl.load_workbook(abs_path, data_only=True)
        except Exception as exc:                   # noqa: BLE001
            raise AnswerIngestError(f"这个 xlsx 打不开：{exc}") from exc
        out: List[str] = []
        for ws in wb.worksheets:
            for row in ws.iter_rows(values_only=True):
                cells = [str(c).strip() for c in row if c is not None and str(c).strip()]
                if not cells:
                    continue
                # `题号 | 答案 | 解析` 三列 → 拼成一行一题；纯 `1 | A` 也吃得住
                out.append(" ".join(cells[:2]))
        return "\n".join(out)
    if ext in ("txt", "csv"):
        for enc in ("utf-8-sig", "utf-8", "gbk"):
            try:
                with open(abs_path, "r", encoding=enc) as fh:
                    return fh.read()
            except UnicodeDecodeError:
                continue
        raise AnswerIngestError("文本文件编码无法识别（试过 utf-8 / gbk）")
    raise AnswerIngestError(f"暂不支持 .{ext} 的答案解析（支持 pdf / docx / xlsx / txt）")


def _read_scanned_pdf(abs_path: str, meta: Optional[dict], progress=None) -> str:
    """扫描图片版 PDF → OCR 文本（P1）。

    **只有"文字层为空"的 PDF 才会走到这里**，文字版/Word/Excel 一行不受影响。
    `progress(done, total)`：P4 起透传给 sidecar，用于把「OCR 12/24 页」写进草稿。
    OCR 失败时抛 `AnswerIngestError`，消息里已经带页号与原因（由 sidecar 保证），
    不再出现"组件未就绪"这类一句话。
    D10（2026-11-28）：答案扫描件按 300dpi 识别 —— 实测 2025 广东卷在 200dpi 下
    会把被水印压住的题号行整行漏掉（少一题），300dpi 能救回来。
    """
    from .. import ocr_sidecar

    try:
        text, info = ocr_sidecar.read_pdf_text(
            abs_path, dpi=ANSWER_OCR_DPI, progress=progress, keep_pages=True)

    except ocr_sidecar.OcrError as exc:
        raise AnswerIngestError(str(exc)) from exc
    if meta is not None:
        # 2026-11-29 定点二值化：把"每页文本"留给后续 _fill_from_binarize 定位跳号页。
        # 用下划线私有键，避免混进返回给前端的 `meta["ocr"]`。
        page_texts = info.pop("page_texts", None)
        meta["ocr"] = info
        if page_texts:
            meta[PAGE_TEXTS_KEY] = page_texts
    if not (text or "").strip():
        raise AnswerIngestError("这份扫描件 OCR 跑完了但没识别出文字，"
                                "多半是拍照/扫描太糊，建议换清晰的图片版或转成文字版 Word")
    return text


# ------------------------------------------------------------------ 卷的题目
def paper_questions(db: Session, paper_id: int) -> Dict[int, dict]:
    """`{题号: {question_id, type_id, type_name, current_answer, has_analysis}}`（按卷内顺序）。"""
    rows = (db.query(PaperQuestionRelation.question_order,
                     PaperQuestionRelation.question_id,
                     QuestionBank.type_id,
                     QuestionBank.answer,
                     QuestionBank.answer_analysis)
            .join(QuestionBank, QuestionBank.question_id == PaperQuestionRelation.question_id)
            .filter(PaperQuestionRelation.paper_id == paper_id)
            .order_by(PaperQuestionRelation.question_order)
            .all())
    out: Dict[int, dict] = {}
    for order, qid, type_id, answer, analysis in rows:
        out[int(order)] = {
            "question_id": int(qid),
            "type_id": int(type_id or 0),
            "type_name": TYPE_NAME.get(int(type_id or 0), ""),
            "current_answer": (answer or "").strip(),
            "has_analysis": bool((analysis or "").strip()),
        }
    return out


# ------------------------------------------------------------------ 校验
def _validate(items: List[dict], questions: Dict[int, dict]) -> tuple:
    """逐题校验，返回 (items 里补好 flags/current 的列表, conflict_count, empty_count)。

    阻断级问题（题号不在卷里 / 答案字母非法）在解析阶段就报错，不走到这里。
    这里只做"要不要人看一眼"的标记：

      · `题型冲突`：单选却 ≥2 个字母，或多选却只有 1 个字母（最有用的一条，实测抓到 #87）
      · `已有答案不同`：库里已有答案且与本份不同（默认保留，需人工确认）
      · `未识别答案` / `仅推断建议`：见 extractor
    """
    conflict = 0
    empty = 0
    for it in items:
        q = questions.get(it["no"])
        it["question_type"] = q["type_name"] if q else ""
        it["current"] = q["current_answer"] if q else ""
        flags = list(it.get("flags") or [])
        answer = it.get("answer") or ""
        if not answer:
            empty += 1
        if q and answer:
            if q["type_id"] == 1 and len(answer) != 1:
                flags.append("题型冲突")
            elif q["type_id"] == 2 and len(answer) < 2:
                flags.append("题型冲突")
            if q["current_answer"] and q["current_answer"].upper() != answer:
                flags.append("已有答案不同")
        # 去重但保序
        seen = set()
        it["flags"] = [f for f in flags if not (f in seen or seen.add(f))]
        if it["flags"]:
            conflict += 1
    return items, conflict, empty


def _fill_from_block_extras(text: str, items: List[dict]) -> int:
    """块内出现多个结论句时，把多出来的答案回填给**块间缺号**（D9，2026-11-28）。

    场景（实测 2025 广东公安答案扫描件）：水印把第 8 题的题号行「8.」整个盖掉了，
    OCR 出来就是 Q7 的块里有两句结论：
        `…故正确答案为 C。`  ← 第 7 题
        `《公安机关办理行政案件程序规定》…故正确答案为A。`  ← 第 8 题（题号丢了）
    `extract_one()` 只取第一句 → 第 8 题答案凭空消失，草稿显示"缺 2 题"。

    回填规则（**只在能定位时**才补，宁可少补也不补错）：
      · 取块内依序的结论句；第 1 句属于该题号；
      · 多出来的第 k 句，只能填「本题号与下一题号之间」的空缺题号，且该题号当前没答案；
      · 缺口与多出结论数不一致时**不猜**，留给人工补。
    """
    try:
        from . import extractor as _ex

        got = _ex.block_answers(text)
    except Exception:                              # noqa: BLE001 —— 回填失败不影响主流程
        return 0
    if not got:
        return 0
    have = {int(it["no"]) for it in items if it.get("no") is not None}
    order = sorted(got)
    added = 0
    for k, no in enumerate(order):
        answers = got[no]
        if len(answers) < 2:
            continue
        next_no = order[k + 1] if k + 1 < len(order) else None
        upper = next_no if next_no is not None else (max(have | set(order)) + 1)
        gaps = [n for n in range(int(no) + 1, int(upper)) if n not in have]
        extras = answers[1:]
        if not gaps or len(gaps) != len(extras):
            logger.info("[answer_ingest] 第 %s 题块内多出 %s 个结论，但缺号 %s 对不上，跳过回填",
                        no, len(extras), gaps)
            continue
        for gap_no, ans in zip(gaps, extras):
            items.append({"no": gap_no, "answer": ans, "tier": "T3",
                          "suggestion": "",
                          "evidence": f"同块第 {no} 题后多出的结论句回填（题号行被水印盖住）",
                          "analysis": "", "flags": []})
            have.add(gap_no)
            added += 1
    if added:
        items.sort(key=lambda x: int(x.get("no") or 0))
        logger.info("[answer_ingest] 块内多结论回填 %s 题", added)
    return added


def _pages_of_missing(page_texts: List[str], missing: List[int],
                     limit: int = 6) -> List[int]:
    """缺失题号 → "它可能在哪一页"（1 基，去重升序，最多 `limit` 页）。

    为什么要绕一层：题号行被水印整行吞掉时，那一页的**文本里根本没有 `3.`**，
    所以只能靠邻居定位 —— 页里出现 `n-1` 或 `n+1` 的题号行就算候选；只认"邻居与 n
    相差 ≤2"的页，避免把别的区间误当目标页。

    缺号往往**横跨两页**（上一页末尾 / 下一页开头），所以候选页全收（不 break），
    单页二值化只要 1–2 秒，多一页换"不漏"是值得的。找不到就返回空
    （调用方退回"整份重跑"，宁可慢也不漏）。
    """
    picks: List[int] = []
    for n in missing:
        for idx, text in enumerate(page_texts):
            nums = {int(x) for x in _Q_NO_LINE.findall(text or "")}
            near = {v for v in nums if abs(v - n) <= 2}
            if (n - 1) in near or (n + 1) in near:
                picks.append(idx + 1)
    return sorted(set(picks))[:limit]


def parse_answer_file(abs_path: str, ext: str, *, expected: Optional[int] = None,
                      judge_out: Optional[Set[int]] = None) -> Tuple[Dict[int, str], dict]:
    """答案文件 → `{题号: 答案}`（学生端与管理员共用的一套读法）。

    2026-11-29（用户要求"补齐学生端 300dpi + 二值化定点补漏"）：学生上传/解析建卷/改答案
    原先只跑一遍 200dpi 识别，被水印压住的题号行/结论行会整行丢（与管理员补答案实测差
    3–4 题）。现在统一成同一口径：

    1. 文字版 PDF / docx / xlsx / txt：走原链路（`extract_lines_any` + `parse_answer_lines`），
       行为与以前完全一致；
    2. **扫描件 PDF**：`ANSWER_OCR_DPI`（300）识别；
    3. 覆盖不足（题号数 < `expected`）时，只对"缺号所在页"做**二值化重识**（定点补漏），
       **只补缺号、绝不覆盖**已有答案。

    `judge_out`：判断题题号集合（出参，与 `parse_answer_lines` 同口径）。
    返回 `(amap, meta)`；meta 里 `via=text|ocr`、`binarize_filled`、`binarize_pages` 等。
    """
    from ..paper_docx_parser import extract_lines_any, parse_answer_lines

    ext = (ext or "").lower().lstrip(".")
    judge = judge_out if judge_out is not None else set()

    def _text_path(why: str) -> Tuple[Dict[int, str], dict]:
        lines = extract_lines_any(abs_path)
        amap = parse_answer_lines(lines, judge_out=judge)
        return amap, {"via": "text", "lines": len(lines), "why": why}

    if ext != "pdf":
        return _text_path("non-pdf")
    try:
        if not pdf_text_layer_empty(abs_path):
            return _text_path("text-layer")
    except Exception:                              # noqa: BLE001 —— 判不出来就当文字版，保持旧行为
        return _text_path("probe-failed")

    # ---- 扫描件：300dpi + 定点二值化补漏 ----
    from .. import ocr_sidecar

    try:
        text, info = ocr_sidecar.read_pdf_text(
            abs_path, dpi=ANSWER_OCR_DPI, keep_pages=True)
    except ocr_sidecar.OcrError:
        raise
    page_texts = info.pop("page_texts", None) or []
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    amap = parse_answer_lines(lines, judge_out=judge)
    meta: dict = {"via": "ocr", "dpi": ANSWER_OCR_DPI,
                  "pages": info.get("pages_done") or info.get("pages"),
                  "secs": info.get("seconds"), "binarize_filled": 0,
                  "binarize_pages": []}
    if not expected or len(amap) >= int(expected) or not page_texts:
        return amap, meta

    missing = [n for n in range(1, int(expected) + 1) if n not in amap]
    pages = _pages_of_missing(page_texts, missing)
    try:
        sub_text, _sub = ocr_sidecar.read_pdf_text(
            abs_path, dpi=ANSWER_OCR_DPI, binarize=True, pages=pages or None)
    except Exception as exc:                       # noqa: BLE001 —— 补漏失败不影响主结果
        logger.warning("[answer_ingest] 学生端定点补漏失败（不影响主结果）：%s", exc)
        return amap, meta
    sub_lines = [ln.strip() for ln in (sub_text or "").splitlines() if ln.strip()]
    sub_judge: Set[int] = set()
    sub_map = parse_answer_lines(sub_lines, judge_out=sub_judge)
    filled = 0
    for no, ans in sub_map.items():
        if no not in amap and (ans or "").strip():
            amap[no] = ans
            filled += 1
    if filled:
        judge |= sub_judge
        logger.info("[answer_ingest] 学生端定点补漏补上 %s 题（页 %s）", filled, pages)
    meta["binarize_filled"] = filled
    meta["binarize_pages"] = pages
    return amap, meta


def _fill_from_binarize(abs_path: str, ext: str, items: List[dict],
                        ocr_meta: Optional[dict] = None,
                        expected: Optional[int] = None) -> int:
    """扫描件：去水印（二值化）再识一遍，把**仍然空着**的答案补上（D10，2026-11-28）。

    实测：2025 广东答案扫描件第 11 题结论句 `本题为选非题，故正确答案为D。` 被斜向水印
    压住，原样 OCR 整行漏检（`故正确答案为` 一行都没有）；二值化后水印抹平、该行可识别。
    原则：**只补空、不覆盖**；二次识别失败只记日志，不影响第一次的结果。
    """
    if not (ocr_meta or {}).get("ocr"):
        return 0
    if not items:
        return 0
    # 触发条件（B 方案 A/B 实测补充）：除了"有空答案"，还要覆盖**整题丢失**——
    #   小模型（tiny）会把被水印压住的题号行整行漏掉，那一题根本不在 items 里，
    #   "有没有空答案"永远为假，二次识别就永远不跑（实测 2025 广东第 3 题）。
    _covered = len({int(it["no"]) for it in items if it.get("no") is not None})
    _has_empty = any(not (it.get("answer") or "").strip() for it in items)
    if not _has_empty and not (expected and _covered < int(expected)):
        return 0
    # 2026-11-29 定点二值化：只在"缺号"所在的页上重跑，而不是整份 20 页再来一遍。
    # 缺号来源 = 题号集合的空洞；页来源 = 主识别留下的"每页文本"（_read_scanned_pdf 存的）。
    page_texts = (ocr_meta or {}).get(PAGE_TEXTS_KEY) or []
    target_pages: Optional[List[int]] = None
    if page_texts and expected:
        missing = [n for n in range(1, int(expected) + 1)
                   if n not in {int(it["no"]) for it in items if it.get("no") is not None}]
        target_pages = _pages_of_missing(page_texts, missing) or None
    try:
        from .. import ocr_sidecar as _side

        sub_text, _sub_meta = _side.read_pdf_text(
            abs_path, dpi=ANSWER_OCR_DPI, binarize=True, pages=target_pages)
        sub_items = _extract_items(sub_text, ext)
        if target_pages:
            logger.info("[answer_ingest] 定点二值化：只重识第 %s 页（缺号 %s）",
                        target_pages, missing[:8])
    except Exception as exc:                       # noqa: BLE001 —— 补漏失败不影响主结果
        logger.warning("[answer_ingest] 去水印二次识别失败（不影响主结果）：%s", exc)
        return 0
    finally:
        if ocr_meta is not None:
            ocr_meta.pop(PAGE_TEXTS_KEY, None)
    by_no = {int(it.get("no")): it for it in sub_items if it.get("no") is not None}
    filled = 0
    for it in items:
        if (it.get("answer") or "").strip():
            continue
        cand = by_no.get(int(it.get("no") or 0))
        if cand and (cand.get("answer") or "").strip():
            it["answer"] = cand["answer"]
            it["tier"] = "T4"
            it["evidence"] = "去水印二次识别（原行被水印压住）"
            filled += 1
    # 2026-11-28（B 方案实测）：小模型会把被水印压住的**题号行**整行丢掉，
    #   那一题在 items 里根本不存在（不是"空答案"），上面的循环补不到。
    #   二次识别若认出了这个题号，就直接把整条补进来（只补缺号，不改已有）。
    have = {int(it["no"]) for it in items if it.get("no") is not None}
    for no, cand in sorted(by_no.items()):
        if no in have or not (cand.get("answer") or "").strip():
            continue
        if expected and no > int(expected):
            continue
        items.append({"no": no, "answer": cand["answer"], "tier": "T4",
                      "suggestion": "", "evidence": "去水印二次识别（题号行被水印压住，整题补回）",
                      "analysis": cand.get("analysis") or "", "flags": []})
        have.add(no)
        filled += 1
    if filled:
        items.sort(key=lambda x: int(x.get("no") or 0))
    if filled:
        logger.info("[answer_ingest] 去水印二次识别补上 %s 题", filled)
        ocr_meta.setdefault("ocr", {})["binarize_filled"] = filled
    return filled


def _extract_items(text: str, ext: str) -> List[dict]:
    ext = (ext or "").lower().lstrip(".")
    if ext in ("txt", "csv", "xlsx", "xls"):
        plain = extractor.parse_plain(text)
        # Excel 里可能同时有"解析"列，用整段再跑一遍解析式，取更完整的
        rich = extractor.parse_text(text)
        if len(rich) >= len(plain):
            return rich
        return plain
    items = extractor.parse_text(text)
    if items:
        # 2026-11-28 修（两条链路解析不一致，实测 2023 国考答案 PDF）：
        #   `extractor.split_blocks` 要求「题号在**行首**」才切块，题号藏在段落中间
        #   （典型形态：「…故正确答案为B。」）的那几题会整块丢掉 —— 本文件实测
        #   extractor 只出 67 条（缺 37/38/62），而 `parse_answer_lines` 出 69 条
        #   （只缺原文里写明「43. 题目缺失」的那一题）。
        #   原来这里 `if items: return items` 直接返回，**下面的 parse_answer_lines 兜底
        #   永远跑不到**。现在改为：拿到 extractor 结果后再跑一次行内解析，**只补空缺**，
        #   不覆盖 extractor 已给出的答案与解析（解析文本只有 extractor 有）。
        try:
            from ..paper_docx_parser import parse_answer_lines

            inline = parse_answer_lines(text.splitlines())
        except Exception:  # noqa: BLE001 —— 兜底失败不影响主结果
            inline = {}
        if inline:
            by_no = {}
            for it in items:
                try:
                    by_no[int(it.get("no"))] = it
                except (TypeError, ValueError):
                    continue
            added = 0
            for no, ans in inline.items():
                cur = by_no.get(int(no))
                if cur is None:
                    items.append({"no": int(no), "answer": ans, "tier": "T2",
                                  "suggestion": "",
                                  "evidence": "行内解析兜底（题号不在行首）",
                                  "analysis": "", "flags": []})
                    added += 1
                elif not (cur.get("answer") or "").strip() and ans:
                    cur["answer"] = ans
                    cur["tier"] = "T2"
                    cur["evidence"] = "行内解析兜底（extractor 未取到）"
                    added += 1
            if added:
                logger.info("[answer_ingest] 行内解析兜底补齐 %s 题（extractor 漏取）", added)
            items.sort(key=lambda x: int(x.get("no") or 0))
        # D9（2026-11-28）：题号行被水印盖住时，答案会落在上一题的块里（块内两句结论）。
        # 只补"块间缺号"，补不到就留给人工，绝不猜。
        _fill_from_block_extras(text, items)
        return items
    # 2026-11-26（D87 实测）：`extractor` 认「逐题 1．A」和「解析体 故正确答案为A」，
    # 但**不认整段答案表**「1-5 ABACD」——学生端解析器认，管理端不认，同一份答案文件
    # 两条链路能力不一致（实测报「没有从这份文件里识别出任何题号」）。
    # 这里兜底复用 `paper_docx_parser.parse_answer_lines()`（它支持答案表 / 逐题 / 解析体三种），
    # 保持两条链路格式能力一致。
    try:
        from ..paper_docx_parser import parse_answer_lines

        amap = parse_answer_lines(text.splitlines())
    except Exception:  # noqa: BLE001
        return []
    if not amap:
        # D12（2026-11-28 实测 Word）：表格两列（题号 | 答案）导出成文本是 `1 A` / `1 正确`
        # 这种"没有 . 、 分隔符"的一行一题，`parse_answer_lines` 不认 → 整份表格答案 0 条。
        # 兜底用纯文本通道（`parse_plain`，Excel/粘贴同款），命中就返回。
        try:
            plain = extractor.parse_plain(text)
        except Exception:                          # noqa: BLE001
            plain = []
        if plain:
            logger.info("[answer_ingest] 纯文本/表格通道兜底 %s 题", len(plain))
            return plain
        return []
    return [{"no": no, "answer": ans, "tier": "T", "suggestion": "",
             "evidence": "整段答案表", "analysis": "", "flags": []}
            for no, ans in sorted(amap.items())]


def _ocr_note(meta: Optional[dict]) -> str:
    """扫描件的"这是 OCR 出来的"提示（非扫描件返回空串）。"""
    info = (meta or {}).get("ocr") or {}
    if not info:
        return ""
    note = (f"扫描件已 OCR {info.get('pages_done', '?')}/{info.get('pages', '?')} 页"
            f"（{info.get('seconds', '?')}s，{info.get('dpi', '?')}dpi），识别文字请逐题核对")
    if info.get("pages_failed"):
        note += f"，另有 {info['pages_failed']} 页识别失败"
    return note


# ------------------------------------------------------------------ 解析入口
def create_answer_draft(db: Session, *, paper_id: int, ext: str,
                        source_name: str = "", actor_id: Optional[int] = None,
                        status: str = "pending", message: str = "") -> PaperAnswerDraft:
    """建一份空草稿（同卷旧 `pending`/`parsing` 先作废）。**不 commit、不解析**。

    P4（2026-11-13）：扫描答案件 OCR 要 3–7 分钟，路由先建 `status="parsing"` 的草稿
    并立刻返回，再由后台 `fill_answer_draft()` 填内容；xlsx/docx/文字版 PDF 仍走
    `parse_answers()`（同步，行为不变）。
    """
    paper = db.query(ExamPaper).filter(ExamPaper.paper_id == paper_id).first()
    if paper is None:
        raise AnswerIngestError("试卷不存在")
    questions = paper_questions(db, paper_id)
    if not questions:
        raise AnswerIngestError("这张卷还没有题目：先导题，再补答案")

    for old in (db.query(PaperAnswerDraft)
                  .filter(PaperAnswerDraft.paper_id == paper_id,
                          PaperAnswerDraft.status.in_(("pending", "parsing"))).all()):
        old.status = "discarded"
        old.message = "被新的解析覆盖"
        old.update_time = datetime.now()

    draft = PaperAnswerDraft(
        paper_id=paper_id,
        status=status,
        source_ext=(ext or "").lower().lstrip("."),
        source_name=(source_name or "")[:255],
        created_by=actor_id,
        message=(message or None),
        create_time=datetime.now(),
        expires_at=datetime.now() + timedelta(days=RETENTION_DAYS),
    )
    db.add(draft)
    db.flush()
    return draft


def fill_answer_draft(db: Session, draft: PaperAnswerDraft, *, ext: str, abs_path: str,
                      progress_cb=None, allow_extra: bool = False) -> PaperAnswerDraft:
    """读文件 → 抽答案 → 校验 → 回写草稿（成功置 `pending` / 失败置 `failed`）。**不 commit**。

    `progress_cb(文本)`：扫描件 OCR 时逐段回调（调用方负责落库+commit，用于前端进度）。
    """
    if draft.status == "discarded":                 # 已人工放弃：后台任务别再把它救活
        return draft
    questions = paper_questions(db, draft.paper_id)
    if not questions:                               # 卷被清空/题被删：说清楚而不是写脏数据
        draft.status = "failed"
        draft.message = "这张卷现在已经没有题目了，无法校验答案"
        draft.update_time = datetime.now()
        return draft

    cb = None
    if progress_cb is not None:
        def cb(done: int, total: int) -> None:      # noqa: ANN001
            progress_cb(f"OCR {done}/{total} 页")

    try:
        ocr_meta: dict = {}
        text = read_text_of(abs_path, ext, meta=ocr_meta, progress=cb)
    except AnswerIngestError as exc:
        draft.status = "failed"
        draft.message = str(exc)[:500]
        draft.update_time = datetime.now()
        return draft
    except Exception as exc:                       # noqa: BLE001
        logger.exception("[answer_ingest] 解析失败 paper=%s", draft.paper_id)
        draft.status = "failed"
        draft.message = f"解析失败：{exc}"[:500]
        draft.update_time = datetime.now()
        return draft

    items = _extract_items(text, ext)
    # D10（2026-11-28）：扫描件补漏 —— 斜向水印压在结论句上时，整行会被原样 OCR 漏掉
    #   （实测 2025 广东答案第 11 题：`本题为选非题，故正确答案为D。` 整行消失）。
    #   去水印（二值化）后再识一遍，把**仍然空着**的答案补上；只补空，不覆盖已有答案。
    _fill_from_binarize(abs_path, ext, items, ocr_meta,
                        expected=len(questions) if questions else None)
    if not items:
        draft.status = "failed"
        draft.message = "没有从这份文件里识别出任何题号（是不是传错了文件？）"
        note = _ocr_note(ocr_meta)
        if note:
            draft.message = f"{note}；但没识别出任何题号"
        draft.update_time = datetime.now()
        return draft

    # 阻断级：题号必须都落在该卷的题号范围内
    bad = sorted({it["no"] for it in items if it["no"] not in questions})
    extra_note = ""
    if bad and allow_extra:
        # 2026-11-27（T101 实测）：官方答案 PDF 可能比库里这套卷多几题（例如答案到 98 题、
        # 卷里只录了 96 题）。管理员显式传 allow_extra=true 时**剔除越界题号**后继续，
        # 并照常跑下面的"是否同一套卷"校验（check_paper_match），不会放过传错卷的情况。
        items = [it for it in items if it["no"] in questions]
        extra_note = (f"已忽略 {len(bad)} 个不属于本卷的题号（{bad[:10]}"
                      f"{' 等' if len(bad) > 10 else ''}）；")
        if not items:
            draft.status = "failed"
            draft.message = (extra_note + "剔除后没有可写入的题，请检查答案文件是否属于这张卷")[:500]
            draft.update_time = datetime.now()
            return draft
    elif bad:
        draft.status = "failed"
        draft.message = (f"有 {len(bad)} 个题号不属于这张卷（{bad[:10]}"
                         f"{' 等' if len(bad) > 10 else ''}）：多半传了别的卷的答案")[:500]
        note = _ocr_note(ocr_meta)
        if note:
            draft.message = f"{note}；{draft.message}"[:500]
        draft.update_time = datetime.now()
        return draft

    items, conflict, empty = _validate(items, questions)

    # A4（2026-11-24）：先判"是不是这张卷的答案"——不符就不予通过（草稿置 failed，不能 apply）
    match = check_paper_match(db, paper_id=draft.paper_id, text=text,
                              source_name=draft.source_name or "", items=items,
                              questions=questions)
    if not match["ok"]:
        draft.status = "failed"
        draft.message = f"答案与试卷不符：{match['reason']}"[:500]
        draft.item_count = len(items)
        draft.update_time = datetime.now()
        logger.info("[answer_ingest] 答案与试卷不符 paper=%s: %s",
                    draft.paper_id, match["reason"])
        return draft

    covered = len({it["no"] for it in items})
    draft.items_json = json.dumps(items, ensure_ascii=False)
    draft.item_count = len(items)
    draft.conflict_count = conflict
    draft.empty_count = empty
    next_yet = len(questions) - covered
    msgs = [f"识别 {len(items)} 题 / 卷共 {len(questions)} 题"]
    if extra_note:
        msgs.append(extra_note.rstrip("；"))
    # 扫描件：把"这是 OCR 出来的"说清楚，并把失败页数带上（P1）
    note = _ocr_note(ocr_meta)
    if note:
        msgs.insert(0, note)
    if next_yet > 0:
        msgs.append(f"还差 {next_yet} 题没在这份文件里")
    if conflict:
        msgs.append(f"{conflict} 题需确认")
    # A4：软提示（冲突较多 / 缺题较多）——放行但要人重点看
    for w in match.get("warnings") or []:
        msgs.append(w)
    draft.status = "pending"
    draft.message = "；".join(msgs)[:500]
    draft.update_time = datetime.now()
    return draft


def parse_answers(db: Session, *, paper_id: int, ext: str, abs_path: str,
                  source_name: str = "", actor_id: Optional[int] = None,
                  allow_extra: bool = False) -> PaperAnswerDraft:
    """同步壳：建草稿 + 立刻解析（docx/xlsx/文字版 PDF/txt 走这条）。**不 commit**。"""
    draft = create_answer_draft(db, paper_id=paper_id, ext=ext,
                                source_name=source_name, actor_id=actor_id)
    return fill_answer_draft(db, draft, ext=ext, abs_path=abs_path, allow_extra=allow_extra)


def paper_brief(db: Session, paper_id: int) -> Optional[dict]:
    """卷的最小信息（编号/名称）。**放在服务层**：library 域不能直接 import `ExamPaper`
    （门禁 `check_module_boundary` 的 cross_write 规则），端点只调本函数拿展示用的字段。
    """
    paper = db.query(ExamPaper).filter(ExamPaper.paper_id == paper_id).first()
    if paper is None:
        return None
    return {"paper_id": paper.paper_id, "paper_code": paper.paper_code,
            "paper_name": paper.paper_name,
            "question_count": int(paper.question_count or 0)}


def draft_payload(db: Session, draft: PaperAnswerDraft, *,
                  with_items: bool = False) -> dict:
    """草稿的统一回包（端点只需调这一个，不必自己去查卷）。"""
    info = paper_brief(db, draft.paper_id) or {}
    data = draft_brief(draft,
                       type("P", (), {
                           "paper_code": info.get("paper_code"),
                           "paper_name": info.get("paper_name"),
                       })())
    if with_items:
        data["items"] = items_of(draft)
        data["can_edit"] = draft.status == "pending"
    return data


def items_of(draft: PaperAnswerDraft) -> List[dict]:
    try:
        return json.loads(draft.items_json or "[]")
    except (TypeError, ValueError):
        return []


def draft_brief(draft: PaperAnswerDraft, paper: Optional[ExamPaper] = None) -> dict:
    return {
        "draft_id": draft.draft_id,
        "paper_id": draft.paper_id,
        "paper_code": getattr(paper, "paper_code", None),
        "paper_name": getattr(paper, "paper_name", None),
        "status": draft.status,
        "source_ext": draft.source_ext,
        "source_name": draft.source_name,
        "item_count": int(draft.item_count or 0),
        "conflict_count": int(draft.conflict_count or 0),
        "empty_count": int(draft.empty_count or 0),
        "message": draft.message,
        "created_at": draft.create_time.strftime("%Y-%m-%d %H:%M:%S") if draft.create_time else None,
        "expires_at": draft.expires_at.strftime("%Y-%m-%d %H:%M:%S") if draft.expires_at else None,
    }


def latest_of(db: Session, paper_id: int) -> Optional[PaperAnswerDraft]:
    return (db.query(PaperAnswerDraft)
            .filter(PaperAnswerDraft.paper_id == paper_id)
            .order_by(PaperAnswerDraft.draft_id.desc()).first())


# ------------------------------------------------------------------ 改草稿
def update_items(db: Session, draft: PaperAnswerDraft, items: List[dict]) -> PaperAnswerDraft:
    """整表覆盖（与导题一致：一次校验"题号重复/字母非法"，避免半套数据）。"""
    if draft.status != "pending":
        raise AnswerIngestError("只有「待确认」的答案草稿可以修改")
    questions = paper_questions(db, draft.paper_id)
    clean: List[dict] = []
    seen = set()
    for raw in items:
        if not isinstance(raw, dict):
            raise AnswerIngestError("题目格式不对")
        try:
            no = int(raw.get("no"))
        except (TypeError, ValueError):
            raise AnswerIngestError("题号必须是数字")
        if no in seen:
            raise AnswerIngestError(f"题号重复：{no}")
        if no not in questions:
            raise AnswerIngestError(f"题号 {no} 不属于这张卷")
        seen.add(no)
        answer = extractor.normalize_letters(raw.get("answer"))
        suggestion = extractor.normalize_letters(raw.get("suggestion"))
        clean.append({
            "no": no,
            "answer": answer,
            "tier": raw.get("tier") or ("M" if answer else ""),
            "suggestion": suggestion,
            "evidence": (raw.get("evidence") or "")[:80],
            "analysis": (raw.get("analysis") or "")[:4000],
            "flags": raw.get("flags") or [],
        })
    if not clean:
        raise AnswerIngestError("至少保留一题")
    clean.sort(key=lambda x: x["no"])
    clean, conflict, empty = _validate(clean, questions)
    draft.items_json = json.dumps(clean, ensure_ascii=False)
    draft.item_count = len(clean)
    draft.conflict_count = conflict
    draft.empty_count = empty
    draft.update_time = datetime.now()
    return draft


def discard_draft(db: Session, draft: PaperAnswerDraft, *, reason: str = "") -> PaperAnswerDraft:
    if draft.status == "applied":
        raise AnswerIngestError("已写入的草稿不能放弃（要改答案请重新解析）")
    draft.status = "discarded"
    draft.message = (reason or "人工放弃")[:500]
    draft.update_time = datetime.now()
    return draft


# ------------------------------------------------------------------ 写入
def apply_draft(db: Session, draft: PaperAnswerDraft, *,
                overwrite: bool = False) -> dict:
    """把草稿里的答案写进 `question_bank`。**不 commit**（与审计同事务）。

    只写两列：`answer` 与 `answer_analysis`；题干/选项/题型/分值一概不动。

    返回 `{"filled": n, "overwritten": n, "kept": n, "skipped": n,
           "analysis_only": n, "kept_numbers": [...]}`

    `filled` **只算答案**；"没答案但有解析"的题单独计入 `analysis_only`（素材不浪费，但不装作补了答案）。
    """
    if draft.status == "applied":
        raise AnswerIngestError("这份答案已经写入过了")
    if draft.status != "pending":
        raise AnswerIngestError("只有「待确认」的答案草稿可以写入")

    questions = paper_questions(db, draft.paper_id)
    if not questions:
        raise AnswerIngestError("这张卷还没有题目")

    filled = overwritten = kept = skipped = analysis_only = 0
    conflicts: List[int] = []
    for it in items_of(draft):
        q = questions.get(int(it["no"]))
        if q is None:
            skipped += 1
            continue
        answer = extractor.normalize_letters(it.get("answer"))
        analysis = (it.get("analysis") or "").strip()
        if not answer:
            # 没有答案但有解析：只补解析（学生仍看不到答案，但至少不丢素材）
            if analysis and not q["has_analysis"]:
                row = db.query(QuestionBank).filter(
                    QuestionBank.question_id == q["question_id"]).first()
                if row is not None:
                    row.answer_analysis = analysis
                    analysis_only += 1
                    continue
            skipped += 1
            continue
        row = db.query(QuestionBank).filter(
            QuestionBank.question_id == q["question_id"]).first()
        if row is None:
            skipped += 1
            continue
        current = (row.answer or "").strip().upper()
        if current and current != answer:
            if not overwrite:
                kept += 1
                conflicts.append(int(it["no"]))
                continue
            row.answer = answer
            overwritten += 1
        elif current == answer:
            kept += 1                     # 已经一致，不算改动
        else:
            row.answer = answer
            filled += 1
        if analysis and not (row.answer_analysis or "").strip():
            row.answer_analysis = analysis

    draft.status = "applied"
    draft.message = (f"写入答案 {filled} 题"
                     + (f"、覆盖 {overwritten} 题" if overwritten else "")
                     + (f"、仅补解析 {analysis_only} 题" if analysis_only else "")
                     + (f"、保留原有 {kept} 题" if kept else "")
                     + (f"、跳过 {skipped} 题" if skipped else ""))[:500]
    draft.update_time = datetime.now()
    return {"filled": filled, "overwritten": overwritten, "kept": kept,
            "skipped": skipped, "analysis_only": analysis_only,
            "kept_numbers": conflicts[:50]}


def cleanup_expired(db: Session, *, days: int = RETENTION_DAYS,
                    now: Optional[datetime] = None) -> dict:
    """30 天清理：applied 只清 items_json（可追溯），其余标 discarded。"""
    now = now or datetime.now()
    cutoff = now - timedelta(days=days)
    rows = db.query(PaperAnswerDraft).filter(PaperAnswerDraft.create_time < cutoff).all()
    cleared = 0
    for row in rows:
        if row.status == "applied":
            if row.items_json:
                row.items_json = None
                cleared += 1
            continue
        row.items_json = None
        if row.status == "pending":
            row.status = "discarded"
            row.message = f"超过 {days} 天未确认，已自动清理"
        cleared += 1
    return {"scanned": len(rows), "cleared": cleared}
