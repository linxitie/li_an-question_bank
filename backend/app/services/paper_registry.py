# -*- coding: utf-8 -*-
"""试卷资料 ↔ 可作答卷（`exam_paper`）的只读桥（C2/C4，2026-11-08）。

**为什么单独一个服务文件**：
`backend/scripts/gates/check_module_boundary.py` 会拦截「library 域的模块直接 import 他域 ORM」
（`ExamPaper` 的表只被 catalog/exam/platform 域用）。资料预览需要读这套卷的题量/总分/是否可考，
于是把这段跨域读取收敛到服务层一处：`library/materials.py` 只调 `paper_block()`，不再 import ExamPaper。
基线 `boundary_baseline.json` 只有一条历史违规（catalog 分类法契约），本文件保证不新增第二条。

**只读**：这里不写 `exam_paper`。上架联动（`paper_type` 同步，方案 §2.3）属于 C3/P5，
届时同样走这个文件，并按需要评估是否改成 `exam/contract.py` + 基线登记（需用户批准）。
"""
from __future__ import annotations

from typing import Optional
import re

from sqlalchemy.orm import Session

from ..api.v1.exam import contract  # 服务层可读跨域契约（与 material_paper_link 读 catalog.contract 同理）
from ..models.models import ExamPaper, StudyMaterial
from .paper_meta_parser import format_meta_label, parse_paper_file_name

#: 卷描述里的「待补答案」数量。两种文案都要认（上线前后各写过一版）：
#:   新：`待补答案：缺 1 题（第 81 题）。补齐后自动转为可开考`
#:   旧：`待补答案：答案/题干只覆盖 99/100 题（第 81 题没找到答案）；缺 第 81 题。`
_PENDING_FLAG = "待补答案"
_PENDING_COUNT_RE = re.compile(r"缺\s*(\d+)\s*题")
_PENDING_PAIR_RE = re.compile(r"(\d+)\s*/\s*(\d+)\s*题")


def _pending_answer_count(exam: Optional[ExamPaper]) -> Optional[int]:
    """卷是否处于「待补答案」状态；是则返回缺题数，否则 None。

    判据只用卷描述里的稳定片段，不加字段、不做迁移：
    学生/教师上传缺答案的卷时，`my_private_upload` 会把「待补答案」写进 `description`。
    同时校验 `exam_open == 0`：补齐后 `_apply_answers_to_paper` 会置 1，
    避免"已开考但描述还留着旧文案"的卷被误判成待补。
    """
    if exam is None:
        return None
    try:
        if int(getattr(exam, "exam_open", 0) or 0) != 0:
            return None
    except (TypeError, ValueError):
        return None
    desc = getattr(exam, "description", "") or ""
    if _PENDING_FLAG not in desc:
        return None
    m = _PENDING_COUNT_RE.search(desc)
    if m:
        return int(m.group(1))
    m2 = _PENDING_PAIR_RE.search(desc)
    if m2:
        return max(int(m2.group(2)) - int(m2.group(1)), 1)
    return 1  # 有标记但没数字：至少算 1 题待补，UI 显示"缺 ?"也不会崩


def find_exam_by_code(db: Session, code: Optional[str]) -> Optional[ExamPaper]:
    """按 `paper_code` 找可作答卷；空 code 直接返回 None（不查全表）。"""
    code = (code or "").strip()
    if not code:
        return None
    return (db.query(ExamPaper)
            .filter(ExamPaper.paper_code == code).first())


def paper_block(db: Session, material: StudyMaterial) -> dict:
    """预览接口的 `paper` 区块。

    合并优先级（C2b 起）：**管理员显式订正**（`paper_meta`）> 文件名解析 > 可作答卷（`exam_paper`）。
    题量/总分/时长这三项若资料里没订正、而可作答卷有值，就用卷上的（并标 `source` 便于界面解释）。
    `answerable`：`paper_type == 'PUBLISHED'`（学生考试链路只看这个值，见 `exams.py`）。
    """
    from .paper_meta_edit import load_override, merge_meta, meta_label_of

    code = (material.paper_code or material.badge or "").strip()
    override = load_override(material)
    merged = merge_meta(material, override)
    exam = find_exam_by_code(db, code)

    question_count = merged.get("question_count")
    total_score = merged.get("total_score")
    duration = merged.get("duration")
    source = {
        "question_count": "edit" if question_count is not None else None,
        "total_score": "edit" if total_score is not None else None,
        "duration": "edit" if duration is not None else None,
    }
    if exam:
        if question_count is None:
            # P2：`question_count` 是缓存值，用 `question_total()` 兜底成实数，
            # 保证预览里的题量与「能否开考」的判定不会自相矛盾。
            question_count = contract.question_total(db, exam)
            source["question_count"] = "exam"
        if total_score is None:
            total_score = float(exam.total_score) if exam.total_score is not None else None
            source["total_score"] = "exam"
        if duration is None:
            duration = int(exam.duration or 0)
            source["duration"] = "exam"

    meta = parse_paper_file_name(material.title or "")
    # ★ P2（2026-11-09）：`answerable` 从「只看 PUBLISHED」升级为「考试开关 + 定时窗口 + 有题」
    #   的完整判据（`contract.exam_ready`）。原因：P2 之后 PUBLISHED 只是必要条件 ——
    #   管理员可能已关闭这场考试，或卷里还是 0 题；前端若仍显示「开始考试」，
    #   学生点进去只会拿到 400。同时把完整 `exam` 状态块给出，前端不必自己拼文案。
    state = contract.exam_state(exam, questions=contract.question_total(db, exam),
                                answers_missing=contract.answer_gap(db, exam))
    # 2026-11-28（软门槛 B）：自建卷「待补答案」时 `exam_open=0`，`exam_state` 会判成
    # `reason=closed`，与"管理员关考"混在一起 —— 前端只能显示"已关闭"，找不到补答案入口。
    # 这里把它单列成一个原因码，并带上"缺几题"（数量由上传时写进卷描述的「缺 N 题」解析）。
    _pending = _pending_answer_count(exam)
    if _pending is not None:
        state = {**state, "reason": "answers_pending", "ready": False,
                 "answers_pending": True, "answers_pending_count": _pending}
    return {
        "paper_code": code or None,
        "year": merged.get("year"),
        "region_name": merged.get("region_name"),
        "region_code": merged.get("region_code"),
        "book_kind_label": merged.get("book_kind_label"),
        "volume": merged.get("volume"),
        "meta_label": meta_label_of(merged) or format_meta_label(meta),
        "exam_paper_id": exam.paper_id if exam else None,
        "question_count": question_count,
        # `exam_paper.total_score` 是 NUMERIC → Decimal，不转 float 会让 JSON 序列化 500
        "total_score": total_score,
        "duration": duration,
        "source": source,
        # 人工订正过的原始键值（只有这些值该回填进"改信息"表单；
        # 解析出来的值不回填，否则保存一次就把解析结果固化成了订正）
        "override": override,
        "paper_type": exam.paper_type if exam else None,
        "answerable": bool(state.get("ready")),
        # P2：完整考试状态（known/published/open/ready/reason/open_at/close_at/question_count）
        "exam": state,
        "exam_hint": contract.exam_block_message(state),
    }


def type_breakdown(db: Session, exam) -> list:
    """按题型统计一张卷的题量与总分（预览信息卡用）。

    为什么不做成 exam_paper 的字段：题型分布是**派生数据**，卷内题目一变就得重算，
    存字段必然漂移；这里一次 group by 只要毫秒级。
    """
    if exam is None or db is None:
        return []
    from sqlalchemy import func as _f

    from ..models.models import PaperQuestionRelation, QuestionBank, QuestionType
    # 必须显式 select_from(PaperQuestionRelation)：否则 SQLAlchemy 把 QuestionType 当主表，
    # ON 条件引用了尚未进入 FROM 的表 → SQLite 报错，分组结果为空（实测踩过）。
    rows = (db.query(QuestionType.type_name,
                     _f.count(PaperQuestionRelation.relation_id),
                     _f.coalesce(_f.sum(PaperQuestionRelation.question_score), 0))
            .select_from(PaperQuestionRelation)
            .join(QuestionBank, QuestionBank.question_id == PaperQuestionRelation.question_id)
            .join(QuestionType, QuestionType.type_id == QuestionBank.type_id)
            .filter(PaperQuestionRelation.paper_id == exam.paper_id)
            .group_by(QuestionType.type_name)
            .all())
    out = [{"type_label": name, "count": int(cnt or 0), "score": float(score or 0)}
           for name, cnt, score in rows]
    out.sort(key=lambda x: -x["count"])
    return out
