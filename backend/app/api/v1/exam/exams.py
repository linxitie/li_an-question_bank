import json
import logging
from datetime import datetime
from typing import Optional, List, Dict, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ....core.database import get_db
from ....models.models import (
    ExamPaper,
    ExamRecord,
    ExamAnswerDetail,
    QuestionBank,
    PaperQuestionRelation,
    QuestionType,
    SysUser
)
from ..catalog import contract as catalog_contract
from . import contract as exam_contract
from ....schemas.schemas import (
    ExamRecordResponse,
    AnswerDetailResponse,
    SuccessResponse
)
from ....core.security import get_current_user,require_teacher_or_admin
from ....services.option_utils import is_subjective_question
from ....services.exam_scoring import finalize_record

router = APIRouter(prefix="/api/exams",tags=["考试执行"])
logger = logging.getLogger(__name__)


@router.get("/list", response_model=Dict[str, Any],summary="获取考试列表")
async def get_exams_list(
    paper_type: Optional[str] = Query(None, description="试卷状态"),
    exam_type: Optional[str] = Query(None, description="考试类型"),
    subject_id: Optional[int] = Query(None, description="科目ID"),
    year: Optional[int] = Query(None, description="考试年份"),
    keyword: Optional[str] = Query(None, description="试卷名称关键词"),
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(10, ge=1, le=100, description="每页数量"),
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """获取可参考的考试"""
    query = db.query(ExamPaper).filter(
        ExamPaper.paper_type == "PUBLISHED"
    )

    if exam_type:
        query = query.filter(ExamPaper.exam_type == exam_type)
    if subject_id:
        query = query.filter(ExamPaper.subject_id == subject_id)
    if keyword:
        query = query.filter(ExamPaper.paper_name.ilike(f"%{keyword}%"))
    if year:
        # 筛选包含该年份题目的试卷
        year_paper_ids = db.query(PaperQuestionRelation.paper_id).join(
            QuestionBank, PaperQuestionRelation.question_id == QuestionBank.question_id
        ).filter(QuestionBank.year == year).distinct().subquery()
        query = query.filter(ExamPaper.paper_id.in_(year_paper_ids))

    total = query.count()
    papers = query.order_by(ExamPaper.create_time.desc()
    ).offset((page - 1) * page_size).limit(page_size).all()

    # 手动序列化，避免返回 SQLAlchemy ORM 对象导致 JSON 序列化 500
    items = []
    now = datetime.now()
    for p in papers:
        # P2 补（2026-11-09）：把考试状态（开关/定时窗口/有题）一并下发。
        # 为什么在这里而不只在前端推断：`open_at/close_at` 的判定用**服务器本地时间**，
        # 浏览器时区不同就会算错；原因码也只有后端知道（closed / not_started / expired /
        # no_questions / draft）。口径与资料页的 `paper.exam` 完全一致（同一份 contract）。
        exam_state = exam_contract.exam_state(
            p, now, questions=exam_contract.question_total(db, p),
            answers_missing=exam_contract.answer_gap(db, p))
        items.append({
            "paper_id": p.paper_id,
            "paper_name": p.paper_name,
            "paper_code": p.paper_code,
            "subject_id": p.subject_id,
            "subject_name": p.subject.subject_name if p.subject else "",
            "exam_type": p.exam_type,
            "paper_type": p.paper_type,
            "question_count": p.question_count,
            "duration": p.duration,
            "total_score": float(p.total_score) if p.total_score else 0,
            "difficulty": p.difficulty,
            "create_time": p.create_time.isoformat() if p.create_time else None,
            "publish_time": p.publish_time.isoformat() if p.publish_time else None,
            # 只增不改：老前端不读这两个键，读到的也只是多了两个字段
            "exam": exam_state,
            "answerable": bool(exam_state.get("ready")),
            "exam_hint": exam_contract.exam_block_message(exam_state, now),
        })

    return {"total": total,
            "page": page,
            "page_size": page_size,
            "data": items}



@router.get("/{paper_id:int}", response_model=Dict[str, Any], summary="获取考试详情")
async def get_exam_detail(
        paper_id: int,
        db: Session = Depends(get_db)
):
    """
    获取考试（试卷）详细信息，包含题目列表

    - 考试模式下不返回答案
    """
    paper = db.query(ExamPaper).filter(
        ExamPaper.paper_id == paper_id,
        ExamPaper.paper_type == "PUBLISHED"
    ).first()

    if not paper:
        raise HTTPException(status_code=404, detail="考试不存在或未发布")

    return {
        "paper_id": paper.paper_id,
        "paper_name": paper.paper_name,
        "subject_id": paper.subject_id,
        "duration": paper.duration,
        "total_score": float(paper.total_score),
        "difficulty": paper.difficulty,
        "question_count": paper.question_count,
        "exam_type": paper.exam_type,
        "description": paper.description,
        "start_time": paper.start_time,
        "end_time": paper.end_time,
        "shuffle_questions": bool(paper.shuffle_questions),
        "shuffle_options": bool(paper.shuffle_options),
        "max_attempts": paper.max_attempts,
    }


@router.get("/{paper_id}/questions", response_model=Dict[str, Any], summary="获取试卷题目列表（考试模式）")
async def get_paper_questions(
    paper_id: int,
    db: Session = Depends(get_db)
):
    """
    获取试卷的全部题目（按顺序），用于学生答题。

    - **不含**正确答案和解析（考试模式）
    - 返回试卷基本信息和题目列表
    """
    paper = db.query(ExamPaper).filter(
        ExamPaper.paper_id == paper_id,
        ExamPaper.paper_type == "PUBLISHED"
    ).first()

    if not paper:
        raise HTTPException(status_code=404, detail="试卷不存在或未发布")

    # 获取试卷题目关联（按顺序）
    relations = db.query(PaperQuestionRelation).filter(
        PaperQuestionRelation.paper_id == paper_id
    ).order_by(PaperQuestionRelation.question_order).all()

    if not relations:
        raise HTTPException(status_code=404, detail="该试卷暂无题目")

    question_ids = [r.question_id for r in relations]
    questions = db.query(QuestionBank).filter(
        QuestionBank.question_id.in_(question_ids)
    ).all()

    question_dict = {q.question_id: q for q in questions}
    relation_dict = {r.question_id: r for r in relations}

    # ★ 复合题：一次性把本卷涉及的题组取出来，随题目一起返回。
    #   学生答题页是独立前端（/paper-answer），没有题库详情页可再请求
    #   /questions/group/{id}；若不在这里返回组材料，复合题必然只剩设问。
    group_ids = sorted({int(q.group_id) for q in questions if int(q.group_id or 0) > 0})
    # 题组属 catalog 域，按 P4.1 边界只经 catalog 契约读取（返回纯 dict）
    group_dict = catalog_contract.question_groups_by_ids(db, group_ids)

    # 按顺序组装题目列表（不含答案和解析）
    paper_questions = []
    for relation in relations:
        q = question_dict.get(relation.question_id)
        if not q:
            continue

        # 获取题型名称
        qtype = db.query(QuestionType).filter(
            QuestionType.type_id == q.type_id
        ).first()
        type_name = qtype.type_name if qtype else "单选题"
        is_subjective = is_subjective_question(q, qtype)

        group = group_dict.get(int(q.group_id or 0))
        group_images: List[str] = []
        group_images_raw = (group or {}).get("shared_content_images") or ""
        if group_images_raw:
            try:
                parsed = json.loads(group_images_raw)
                if isinstance(parsed, list):
                    group_images = [str(x) for x in parsed if x]
            except (TypeError, ValueError):
                # 历史坏数据不应让整份试卷 500；材料正文仍可显示
                logger.warning("[exam] 题组%s shared_content_images 非法 JSON",
                               (group or {}).get("id"))

        paper_questions.append({
            "question_id": q.question_id,
            "question_order": relation.question_order,
            "question_score": float(relation.question_score),
            "question_content": q.question_content,
            "options": [] if is_subjective else q.options,
            "type_name": type_name,
            "type_id": q.type_id,
            "is_subjective": is_subjective,
            "difficulty": q.difficulty,
            "subject_id": q.subject_id,
            "year": q.year,
            "source": q.source,
            # ★ 复合题字段（0/空串表示非复合题），前端据此渲染“组内首题材料块”
            "group_id": int(q.group_id or 0),
            "question_level": int(q.question_level or 0),
            "sort_order": int(q.sort_order or 0),
            "group_title": (group or {}).get("title", ""),
            "shared_content": (group or {}).get("shared_content", ""),
            "shared_content_images": group_images,
        })

    return {
        "paper_id": paper.paper_id,
        "paper_name": paper.paper_name,
        "subject_id": paper.subject_id,
        "duration": paper.duration,
        "total_score": float(paper.total_score),
        "question_count": len(paper_questions),
        "questions": paper_questions,
    }


@router.post("/{paper_id}/start", response_model=ExamRecordResponse, summary="开始考试")
async def start_exam(
        paper_id: int,
        current_user: SysUser = Depends(get_current_user),
        db: Session = Depends(get_db)
):
    """
    开始一场考试

    - 检查试卷是否存在且已发布
    - 检查是否超过最大答题次数
    - 创建考试记录
    """
    # 验证试卷
    paper = db.query(ExamPaper).filter(
        ExamPaper.paper_id == paper_id,
        ExamPaper.paper_type == "PUBLISHED"
    ).first()

    if not paper:
        raise HTTPException(status_code=404, detail="考试不存在或未发布")

    # T65（2026-11-26）：统一时间窗判定（exam_open 开关 + exam_open_at/close_at，回落 start/end）。
    # 之前这里只认 start_time/end_time，管理员后台设的"定时开关"实际不生效。
    _block = _exam_window_reason(paper)
    if _block:
        raise HTTPException(status_code=400, detail=_block)
    now = datetime.now()  # 建记录要用（原来这行在时间窗判断里，统一判定后单独给）

    # 未完成记录直接复用：刷新/重新进入时继续原考试，避免一次答题产生多条记录
    # （exam_record 历史库仍有 uk_paper_user 唯一约束时，重复 INSERT 会 500）
    in_progress = db.query(ExamRecord).filter(
        ExamRecord.paper_id == paper_id,
        ExamRecord.user_id == current_user.user_id,
        ExamRecord.is_completed == 0,
    ).order_by(ExamRecord.record_id.desc()).first()
    if in_progress:
        return in_progress

    # ★ P2（2026-11-09）：新开一场要过考试开关 + 定时窗口 + 有题（0 题不可开）。
    # 放在"复用未完成记录"之后是刻意的：S2 决定关闭考试时进行中的仍可继续/交卷。
    # 与 `POST /api/exams/start` 用同一个判定函数，避免两条链路口径漂移。
    from . import contract
    questions = contract.question_total(db, paper)
    missing = contract.answer_gap(db, paper)
    if not contract.exam_ready(paper, questions=questions, answers_missing=missing):
        raise HTTPException(
            status_code=400,
            detail=contract.exam_block_message(
                contract.exam_state(paper, questions=questions, answers_missing=missing)))

    # 检查答题次数
    attempt_count = db.query(ExamRecord).filter(
        ExamRecord.paper_id == paper_id,
        ExamRecord.user_id == current_user.user_id
    ).count()

    # max_attempts 为 NULL 时视为不限次数，避免教师手工建的试卷无法开始
    max_attempts = paper.max_attempts
    if max_attempts is not None and attempt_count >= max_attempts:
        raise HTTPException(
            status_code=400,
            detail=f"已达到最大答题次数({max_attempts}次)"
        )

    # 创建考试记录
    # B1修复: 从试卷启动的统一使用 SELF_TEST（避免SIMULATION/PRACTICE/FORMAL与SELF_TEST/MOCK_EXAM枚举不匹配）
    exam_record = ExamRecord(
        paper_id=paper_id,
        user_id=current_user.user_id,
        exam_type="SELF_TEST",
        start_time=now,
        attempt_count=attempt_count + 1
    )

    db.add(exam_record)
    db.commit()
    db.refresh(exam_record)

    logger.info(f"用户 {current_user.username} 开始考试 ID: {exam_record.record_id}")

    return exam_record


@router.post("/{record_id}/submit", response_model=SuccessResponse, summary="提交答案")
async def submit_answers(
        record_id: int,
        answers: Dict[int, str],
        current_user: SysUser = Depends(get_current_user),
        db: Session = Depends(get_db)
):
    """
    提交考试答案

    - **answers**: 题目ID到答案的映射，如 {1: "A", 2: "B,C"}
    - 自动评分（客观题）
    - 主观题标记为待批改
    """
    # 验证考试记录
    exam_record = db.query(ExamRecord).filter(
        ExamRecord.record_id == record_id,
        ExamRecord.user_id == current_user.user_id
    ).first()

    if not exam_record:
        raise HTTPException(status_code=404, detail="考试记录不存在")

    # T63-a（2026-11-26）：交卷时把"首次开始→现在"的耗时落库（D61，与页面倒计时同口径）。
    # 只填空值，不覆盖已有统计；历史记录不改，看板按 start_time/submit_time 回退算。
    # 2026-11-27 修：单位必须是**秒**（与下方 `duration_used = int(elapsed_seconds)` 一致），
    # 原来这里写的是分钟，虽随后被 444 行覆盖、不影响结果，但口径错误会误导后来人。
    if not exam_record.duration_used and exam_record.start_time:
        exam_record.duration_used = max(0, int((datetime.now() - exam_record.start_time).total_seconds()))
        db.flush()

    if exam_record.is_completed:
        raise HTTPException(status_code=400, detail="考试已提交，不能重复提交")

    # 获取试卷信息
    paper = db.query(ExamPaper).filter(
        ExamPaper.paper_id == exam_record.paper_id
    ).first()

    # 检查是否超时
    now = datetime.now()
    # 超时判定用**分钟**（与 `paper.duration` 同单位），
    # 但落库的 `duration_used` 是**秒**（结果页 formatTime 按秒拆时/分/秒）。
    # ★ 2026-11-09 修：原来这里只算了一个"分钟数"，又直接写进 `duration_used`，
    #   于是任何不足 1 分钟的卷（含 9 秒就交卷的实测）都显示「用时 0 秒」，
    #   而 90 分钟的卷会被记成 90"秒"（少算 60 倍）。
    elapsed_seconds = (now - exam_record.start_time).total_seconds()
    time_elapsed_minutes = elapsed_seconds / 60

    is_late = False
    if time_elapsed_minutes > paper.duration and not paper.allow_late_submit:
        raise HTTPException(status_code=400, detail="考试已超时，不允许迟交")
    elif time_elapsed_minutes > paper.duration:
        is_late = True

    # 获取题目
    question_ids = list(answers.keys())
    questions = db.query(QuestionBank).filter(
        QuestionBank.question_id.in_(question_ids)
    ).all()

    question_dict = {q.question_id: q for q in questions}

    # 评分
    total_score = 0.0
    scored_count = 0
    # 口径 A（2026-11-09）：交卷后由 `exam_scoring.finalize_record()` 统一判定
    # `is_scored`（= 分数已完全确定，无待人工评分项）与三个派生字段。
    created_details: List[ExamAnswerDetail] = []

    for question_id, student_answer in answers.items():
        question = question_dict.get(question_id)
        if not question:
            continue

        is_correct = None
        score_obtained = 0.0

        # 客观题自动评分
        qtype = db.query(QuestionType).filter(
            QuestionType.type_id == question.type_id
        ).first()

        if qtype and qtype.is_objective:
            # 标准化答案对比
            correct_answer = (question.answer or "").strip()
            student_answer_clean = (student_answer or "").strip()

            # 2026-11-28 修（实测 2025 广东卷 40 题真实交卷）：
            #   库里多选题答案存的是 `ABCD`（无逗号），学生端交上来是 `A,B,C,D`。
            #   原逻辑只在"正确答案里带逗号"时才按集合比较，于是 20 道多选题全部
            #   落到整串比较 → `ABCD` != `A,B,C,D` → 全判错（满分 40 的卷只给 20 分）。
            #   现在统一归一成"字母集合"再比，与 `ExamService._check_answer` 同口径；
            #   判断题等非字母答案仍回退到原字符串比较，行为不变。
            def _letters(s: str) -> frozenset:
                return frozenset(ch for ch in (s or "").upper() if ch in "ABCDEFGH")

            _std = _letters(correct_answer)
            _stu = _letters(student_answer_clean)
            if _std:
                is_correct = bool(_stu) and _std == _stu
            else:
                is_correct = correct_answer.upper() == student_answer_clean.upper()

            if is_correct:
                # 按题目分值或平均分
                score_obtained = float(question.score) if question.score else (
                            float(paper.total_score) / len(question_ids))
                total_score += score_obtained

        # 创建答题详情
        answer_detail = ExamAnswerDetail(
            record_id=record_id,
            question_id=question_id,
            student_answer=student_answer,
            is_correct=1 if is_correct else (0 if is_correct is not None else None),
            score_obtained=score_obtained,
            create_time=now
        )
        db.add(answer_detail)
        created_details.append(answer_detail)
        scored_count += 1

    # 更新考试记录
    exam_record.end_time = now
    # `duration_used` 单位为**秒**（结果页按秒拆时/分/秒；统计也按秒累加）
    exam_record.duration_used = int(max(0, elapsed_seconds))
    exam_record.total_score = total_score
    exam_record.is_completed = 1
    # 口径 A：`is_scored` = 分数已完全确定（不是"提交过"）。
    # 原来这里是 `1 if scored_count == len(questions) else 0`，
    # 而 `questions` 就是"提交上来的那批题"，两端同源 → 恒真式（见方案 §1）。
    scoring = finalize_record(exam_record, created_details, paper.question_count)
    exam_record.submit_time = now
    exam_record.is_late = 1 if is_late else 0

    # 自动将错题写入个人错题集
    # 2026-11-12 修（静默失效）：session 是 `autoflush=False`（core/database.py:45），
    # 原来这里在 commit 前用 `query(ExamAnswerDetail)` 查刚 `db.add()` 的明细 → 恒 None，
    # 于是错题本**从来没写进去过**（实测 `wrong_question_personal` 0 行，而明细里有 6 条答错）。
    # 现在直接用内存里的 `created_details`，并按结果页同一口径只收「作答了且答错」：
    # 空白 = 未作答（`is_correct=0` 但答案为空），不进错题本。
    from .practice import _auto_record_wrong
    wrong_booked = 0
    for detail in created_details:
        if detail.is_correct != 0:
            continue
        answer_text = (detail.student_answer or "").strip()
        if not answer_text:
            continue
        question = question_dict.get(detail.question_id)
        if question is None:
            continue
        if _auto_record_wrong(current_user.user_id, detail.question_id,
                              question.subject_id, db, answer_text) in ("new", "updated"):
            wrong_booked += 1
    if wrong_booked:
        logger.info("[exam] record=%s 错题入库 %s 条", record_id, wrong_booked)

    db.commit()

    logger.info(
        f"用户 {current_user.username} 提交考试 ID: {record_id}, "
        f"得分: {total_score}/{paper.total_score}"
    )

    # 2026-11-11（P0）：答题页要显示「正确/错误」与逐题对错，必须由后端给准数。
    # 之前前端拿 `scored_count`（= 参与评分的题数，97）当"答对数"，于是显示成 97/0。
    # 口径：wrong_count 只算"作答了但答错"，空白归 unanswered_count，
    # 这样 correct + wrong + unanswered == question_total（三数互不重叠）。
    correct_count = sum(1 for d in created_details if d.is_correct == 1)
    wrong_count = sum(
        1 for d in created_details
        if d.is_correct == 0 and (d.student_answer or "").strip())
    return SuccessResponse(
        message="提交成功",
        data={
            "record_id": record_id,
            "total_score": total_score,
            "max_score": float(paper.total_score),
            "time_used": int(max(0, elapsed_seconds)),
            "is_late": is_late,
            # `scored_count` 语义 = 参与评分的题数（≠答对/已答），保留只为兼容老前端
            "scored_count": scored_count,
            # 口径 A 的三个派生字段（只增不改；结果页/成绩单可直接用）
            "is_scored": bool(scoring.is_scored),
            "manual_pending_count": scoring.manual_pending_count,
            "answered_count": scoring.answered_count,
            "question_total": scoring.question_total,
            # P0 新增：对/错/未答 三个数（和为 question_total）
            "correct_count": correct_count,
            "wrong_count": wrong_count,
            "unanswered_count": max(scoring.question_total - scoring.answered_count, 0),
            # P0 新增：逐题结果（交卷后回给前端渲染"✓/✗、正确答案、得分"）
            "details": [
                {
                    "question_id": d.question_id,
                    "student_answer": d.student_answer,
                    "correct_answer": question_dict[d.question_id].answer
                    if d.question_id in question_dict else None,
                    "is_correct": (None if d.is_correct is None else bool(d.is_correct)),
                    "score_obtained": float(d.score_obtained or 0),
                }
                for d in created_details
            ],
        }
    )


@router.get("/records", response_model=Dict[str, Any], summary="获取我的考试记录")
async def get_my_exam_records(
        page: int = Query(1, ge=1, description="页码"),
        page_size: int = Query(10, ge=1, le=100, description="每页数量"),
        current_user: SysUser = Depends(get_current_user),
        db: Session = Depends(get_db)
):
    """
    获取当前用户的考试记录
    """
    query = db.query(ExamRecord).filter(
        ExamRecord.user_id == current_user.user_id
    )

    total = query.count()
    records = query.order_by(
        ExamRecord.create_time.desc()
    ).offset((page - 1) * page_size).limit(page_size).all()

    # 手动序列化，避免返回 SQLAlchemy ORM 对象导致 JSON 序列化 500
    # （与上方 /list 同一处理。此前此处直塞 ORM 对象，学生端历年试卷页
    #  loadUserProgress 拿到 500 后对错误对象调 forEach，抛 TypeError）
    items = []
    for r in records:
        items.append({
            "record_id": r.record_id,
            "paper_id": r.paper_id,
            "user_id": r.user_id,
            "exam_type": r.exam_type,
            "start_time": r.start_time.isoformat() if r.start_time else None,
            "end_time": r.end_time.isoformat() if r.end_time else None,
            "submit_time": r.submit_time.isoformat() if r.submit_time else None,
            "create_time": r.create_time.isoformat() if r.create_time else None,
            "duration_used": r.duration_used,
            "total_score": float(r.total_score) if r.total_score is not None else 0,
            "is_completed": r.is_completed,
            "is_scored": r.is_scored,
            # 口径 A 的三个派生字段（只增不改）
            "manual_pending_count": r.manual_pending_count or 0,
            "answered_count": r.answered_count or 0,
            "question_total": r.question_total or 0,
            "is_late": r.is_late,
            "attempt_count": r.attempt_count,
        })

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "data": items
    }


@router.get("/records/{record_id}", response_model=Dict[str, Any], summary="获取考试记录详情")
async def get_exam_record_detail(
        record_id: int,
        current_user: SysUser = Depends(get_current_user),
        db: Session = Depends(get_db)
):
    """
    获取单次考试的详细答题记录

    包含每道题的作答情况和正确答案
    """
    exam_record = db.query(ExamRecord).filter(
        ExamRecord.record_id == record_id,
        ExamRecord.user_id == current_user.user_id
    ).first()

    if not exam_record:
        raise HTTPException(status_code=404, detail="考试记录不存在")

    # 获取试卷信息
    paper = db.query(ExamPaper).filter(
        ExamPaper.paper_id == exam_record.paper_id
    ).first()

    # 获取答题详情
    answer_details = db.query(ExamAnswerDetail).filter(
        ExamAnswerDetail.record_id == record_id
    ).all()

    question_ids = [a.question_id for a in answer_details]
    questions = db.query(QuestionBank).filter(
        QuestionBank.question_id.in_(question_ids)
    ).all()

    question_dict = {q.question_id: q for q in questions}

    # 复合题材料：结果页/错题回顾需要看到「给定资料」，否则只有小题题干。
    # 只查一次 QuestionGroup，按 group_id 建 map，避免 N+1。
    from app.models.models import QuestionGroup
    from app.services.content_gaps import parse_options as _parse_options

    from app.models.models import QuestionType as _QuestionType
    type_map = {}
    type_ids = sorted({q.type_id for q in questions if q and q.type_id})
    if type_ids:
        for tp in db.query(_QuestionType).filter(_QuestionType.type_id.in_(type_ids)).all():
            type_map[tp.type_id] = tp.type_name

    group_ids = sorted({q.group_id for q in questions if q and q.group_id})
    group_map = {}
    if group_ids:
        for grp in db.query(QuestionGroup).filter(QuestionGroup.id.in_(group_ids)).all():
            group_map[grp.id] = grp

    # 组装详细结果
    details = []
    for answer in answer_details:
        question = question_dict.get(answer.question_id)
        group = group_map.get(question.group_id) if question and question.group_id else None
        detail = {
            "question_id": answer.question_id,
            "question_content": question.question_content if question else "",
            "question_type": type_map.get(question.type_id) if question else None,
            "options": _parse_options(question.options) if question else [],
            "group_id": question.group_id if question else None,
            "group": ({
                "id": group.id,
                "title": group.title,
                "type": group.group_type,
                "content": group.shared_content,
            } if group else None),
            "student_answer": answer.student_answer,
            "correct_answer": question.answer if question and exam_record.is_completed else None,
            "is_correct": bool(answer.is_correct) if answer.is_correct is not None else None,
            "score_obtained": float(answer.score_obtained),
            "answer_analysis": question.answer_analysis if question and exam_record.is_completed else None,
        }
        details.append(detail)

    return {
        "record_id": exam_record.record_id,
        "paper_id": exam_record.paper_id,
        "paper_name": paper.paper_name if paper else "",
        "exam_type": exam_record.exam_type,
        "start_time": exam_record.start_time,
        "end_time": exam_record.end_time,
        "duration_used": exam_record.duration_used,
        "total_score": float(exam_record.total_score),
        "max_score": float(paper.total_score) if paper else 0,
        "is_completed": bool(exam_record.is_completed),
        "is_scored": bool(exam_record.is_scored),
        # 口径 A 的三个派生字段（只增不改）
        "manual_pending_count": exam_record.manual_pending_count or 0,
        "answered_count": exam_record.answered_count or 0,
        "question_total": exam_record.question_total or 0,
        "is_late": bool(exam_record.is_late),
        "attempt_count": exam_record.attempt_count,
        "details": details
    }


@router.get("/all", response_model=Dict[str, Any], summary="查看所有考试记录（教师/管理员）")
async def get_all_exam_records(
        paper_id: Optional[int] = Query(None, description="按试卷筛选"),
        user_id: Optional[int] = Query(None, description="按用户筛选"),
        page: int = Query(1, ge=1),
        page_size: int = Query(10, ge=1, le=100),
        current_user: SysUser = Depends(require_teacher_or_admin),
        db: Session = Depends(get_db)
):
    """
    教师/管理员查看所有考试记录

    支持按试卷和用户筛选
    """
    query = db.query(ExamRecord)

    if paper_id:
        query = query.filter(ExamRecord.paper_id == paper_id)
    if user_id:
        query = query.filter(ExamRecord.user_id == user_id)

    total = query.count()
    records = query.order_by(
        ExamRecord.create_time.desc()
    ).offset((page - 1) * page_size).limit(page_size).all()

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "data": records
    }


# ==================== 新增考试接口 ====================

@router.post("/start", response_model=dict, summary="开始/继续考试")
async def start_exam_new(
        paper_id: int,
        exam_type: str = "SELF_TEST",
        current_user: SysUser = Depends(get_current_user),
        db: Session = Depends(get_db)
):
    """
    开始考试（支持继续未完成的考试）
    """
    from ....services.exam_service import ExamService
    try:
        # 2026-11-27 修 P0（管理员上传的卷点「开始考试」全部 500）：
        #   原来这里有一段 T63 遗留代码，查 `ExamRecord.record_id == exam_id`，
        #   而本函数的参数只有 paper_id，**没有 exam_id** → NameError → 全局 500
        #   「系统内部错误，请稍后重试」，学生端从试卷列表点「开始考试」全挂
        #   （实测 POST /api/exams/start?paper_id=8|3|14 均 500）。
        #   而且那段逻辑本身也是错的：`duration_used` 的单位是**秒**
        #   （见下方 submit 里 `int(max(0, elapsed_seconds))`），它却写的是分钟；
        #   真正落库点在交卷（submit），start 阶段不该去补这个值。
        #   故整段删除，不做等价替换。
        result = ExamService.start_exam(db, paper_id, current_user.user_id, exam_type)
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/{exam_id}/submit", response_model=dict, summary="提交考试")
async def submit_exam_new(
        exam_id: int,
        answers: Optional[List[Dict]] = None,
        current_user: SysUser = Depends(get_current_user),
        db: Session = Depends(get_db)
):
    """
    提交考试并自动评分
    """
    from ....services.exam_service import ExamService
    try:
        result = ExamService.submit_exam(db, exam_id, current_user.user_id, answers)
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.put("/{exam_id}/progress", response_model=dict, summary="保存答题进度")
async def save_exam_progress(
        exam_id: int,
        answers: List[Dict],
        current_user: SysUser = Depends(get_current_user),
        db: Session = Depends(get_db)
):
    """
    保存答题进度（断点续答）
    
    answers: [{"question_id": 123, "answer": "A", "time_spent": 45}, ...]
    """
    from ....services.exam_service import ExamService
    try:
        result = ExamService.save_progress(db, exam_id, answers, current_user.user_id)
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/preview/{paper_id}", response_model=dict, summary="预览试卷")
async def preview_exam(
        paper_id: int,
        current_user: SysUser = Depends(get_current_user),
        db: Session = Depends(get_db)
):
    """
    预览试卷（不含答案）

    权限（2026-11-08）：学生（`role_level=0`）只能预览 `PUBLISHED` 的卷；
    教师（1）/管理员（3）可预览未发布卷 —— 与 `catalog/papers.py` 的判据保持一致。
    历史：R8 补丁前本端点**完全没有** `paper_type` 过滤（学生可直读草稿卷题干，
    实测 ENDED 卷返回 200）；D9 之前阈值写成 `>= 2`，把教师（level=1）也挡住了。
    """
    from ....services.exam_service import ExamService
    try:
        result = ExamService.get_exam_preview(
            db, paper_id, allow_unpublished=current_user.role_level >= 1)
        return result
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/records/{record_id}/resume", response_model=Dict[str, Any],
            summary="恢复未完成的答题卡")
async def resume_exam_record(
        record_id: int,
        current_user: SysUser = Depends(get_current_user),
        db: Session = Depends(get_db)
):
    """按 record_id 取回未完成答题卡：题目 + 已保存答案 + 剩余时间。

    - 只允许本人记录；他人记录与不存在一律 404（不泄露存在性）
    - 已完成返回 409
    - 题目顺序与 `GET /{paper_id}/questions` 一致（PaperQuestionRelation.question_order）
    - 已保存答案来自 exam_answer_detail（断点续答由 ExamService.save_progress 写入），
      因此跨设备也能继续，不依赖浏览器 localStorage
    """
    record = db.query(ExamRecord).filter(
        ExamRecord.record_id == record_id,
        ExamRecord.user_id == current_user.user_id
    ).first()
    if not record:
        raise HTTPException(status_code=404, detail="考试记录不存在")
    if record.is_completed:
        raise HTTPException(status_code=409, detail="该记录已完成，无法继续作答")

    paper = db.query(ExamPaper).filter(ExamPaper.paper_id == record.paper_id).first()
    if not paper:
        raise HTTPException(status_code=404, detail="试卷不存在")

    relations = db.query(PaperQuestionRelation).filter(
        PaperQuestionRelation.paper_id == record.paper_id
    ).order_by(PaperQuestionRelation.question_order).all()
    if not relations:
        raise HTTPException(status_code=404, detail="该试卷暂无题目")

    question_ids = [r.question_id for r in relations]
    questions = db.query(QuestionBank).filter(
        QuestionBank.question_id.in_(question_ids)
    ).all()
    qmap = {q.question_id: q for q in questions}

    # 已保存答案
    saved_answers: Dict[str, str] = {}
    for d in db.query(ExamAnswerDetail).filter(ExamAnswerDetail.record_id == record_id).all():
        if d.student_answer:
            saved_answers[str(d.question_id)] = d.student_answer

    # 复合题：一次性取回素材，答题页无需再请求 /questions/group/{id}
    group_ids = sorted({int(q.group_id) for q in questions if int(q.group_id or 0) > 0})
    gmap = {}
    if group_ids:
        for g in db.query(QuestionGroup).filter(QuestionGroup.id.in_(group_ids)).all():
            gmap[int(g.id)] = g

    type_map = {t.type_id: t for t in db.query(QuestionType).all()}

    items = []
    for rel in relations:
        q = qmap.get(rel.question_id)
        if not q:
            # 题目已被删除：跳过该题，而不是让整张答题卡 404
            logger.warning("[exam] resume record=%s 缺少题目 question_id=%s", record_id, rel.question_id)
            continue
        qtype = type_map.get(q.type_id)
        is_subjective = is_subjective_question(q, qtype)
        group = gmap.get(int(q.group_id or 0))
        group_images: List[str] = []
        if group and group.shared_content_images:
            try:
                parsed = json.loads(group.shared_content_images)
                if isinstance(parsed, list):
                    group_images = [str(x) for x in parsed if x]
            except (TypeError, ValueError):
                logger.warning("[exam] 题组%s shared_content_images 非法 JSON", group.id)

        items.append({
            "question_id": q.question_id,
            "question_order": rel.question_order,
            "question_score": float(rel.question_score),
            "question_content": q.question_content,
            "options": [] if is_subjective else q.options,
            "type_name": qtype.type_name if qtype else "单选题",
            "type_id": q.type_id,
            "is_subjective": is_subjective,
            "difficulty": q.difficulty,
            "subject_id": q.subject_id,
            "year": q.year,
            "source": q.source,
            "group_id": int(q.group_id or 0),
            "question_level": int(q.question_level or 0),
            "sort_order": int(q.sort_order or 0),
            "group_title": group.title if group else '',
            "shared_content": group.shared_content if group else '',
            "shared_content_images": group_images,
            "saved_answer": saved_answers.get(str(q.question_id), ''),
        })

    # 剩余时间（秒）：无时长限制的试卷返回 None
    remaining_seconds = None
    if paper.duration and record.start_time:
        elapsed = int((datetime.now() - record.start_time).total_seconds())
        remaining_seconds = max(int(paper.duration) * 60 - elapsed, 0)

    return {
        "record_id": record.record_id,
        "paper_id": paper.paper_id,
        "paper_name": paper.paper_name,
        "subject_id": paper.subject_id,
        "exam_type": record.exam_type,
        "status": "in_progress",
        "duration": paper.duration,
        "remaining_seconds": remaining_seconds,
        "answered_count": len(saved_answers),
        "start_time": record.start_time.isoformat() if record.start_time else None,
        "saved_answers": saved_answers,
        "question_count": len(items),
        "questions": items,
    }

# ============================================================================
# S1（2026-11-26，考试改造）：进入考试前的状态判定
#   GET /api/exams/{paper_id}/session
# 口径（D42/D43 已批）：
#   · 学生私有「考试试卷」→ 忽略时间窗（即进即考）；
#   · 老师/管理员发布的卷 → 严格执行 exam_open_at / exam_close_at；
#   · 有未完成记录 → ongoing（续考），返回 record_id 与累计用时。
# ============================================================================

def _iso_or_none(dt):
    return dt.isoformat() if dt else None

def _exam_window_reason(paper) -> str:
    """T65：返回"为什么现在不能开考"，空串表示可以。

    优先级：管理员开关 `exam_open=0` → 未到 `exam_open_at` → 已过 `exam_close_at`；
    时间优先用 `exam_open_at/exam_close_at`（后台定时设置的就是这两列），
    为空时回落到 `start_time/end_time`（老数据与教师建卷只填了这两个）。
    """
    if paper is None:
        return "试卷不存在"
    try:
        if paper.exam_open is not None and int(paper.exam_open) == 0:
            # 2026-11-28（软门槛 B）：自建卷被置 0 常见于「答案没录全」，
            # 直接说"管理员未开放"会把用户指向错误方向（他没有管理员可找）。
            # 描述里带「待补答案」时给出可操作的提示。
            _desc = (getattr(paper, "description", "") or "")
            if "待补答案" in _desc:
                _head = _desc.split("；", 1)[1] if "；" in _desc else _desc
                return f"这套卷答案没录全，补齐后才能开考（{_head[:60]}）"
            return "考试已关闭（管理员未开放）"
    except (TypeError, ValueError):
        pass
    now = datetime.now()
    open_at = getattr(paper, "exam_open_at", None) or getattr(paper, "start_time", None)
    close_at = getattr(paper, "exam_close_at", None) or getattr(paper, "end_time", None)
    if open_at and now < open_at:
        return f"未到开考时间（{open_at:%m-%d %H:%M} 开考）"
    if close_at and now > close_at:
        return f"考试已结束（{close_at:%m-%d %H:%M} 截止）"
    if getattr(paper, "paper_type", "") != "PUBLISHED":
        return "试卷未发布"
    return ""



def _private_owner_of_paper(db: Session, paper: ExamPaper):
    """这份卷是不是某条**私有资料**的卷？是则返回 (material, owner_id)。"""
    from ....models.models import StudyMaterial  # 局部导入，避免循环

    code = (paper.paper_code or "").strip()
    if not code:
        return None, None
    m = (db.query(StudyMaterial)
         .filter(StudyMaterial.paper_code == code,
                 StudyMaterial.visibility == "private")
         .order_by(StudyMaterial.material_id.desc())
         .first())
    return (m, m.owner_id) if m else (None, None)


@router.get("/{paper_id:int}/session", summary="进入考试前的状态（续考/时间窗/可否进入）")
async def exam_session(
        paper_id: int,
        current_user: SysUser = Depends(get_current_user),
        db: Session = Depends(get_db)
):
    paper = db.query(ExamPaper).filter(ExamPaper.paper_id == paper_id).first()
    if not paper:
        raise HTTPException(status_code=404, detail="试卷不存在")

    material, owner_id = _private_owner_of_paper(db, paper)
    mine_private = bool(material is not None and owner_id == current_user.user_id)

    record = (db.query(ExamRecord)
              .filter(ExamRecord.paper_id == paper_id,
                      ExamRecord.user_id == current_user.user_id)
              .order_by(ExamRecord.record_id.desc())
              .first())

    now = datetime.now()
    open_at = paper.exam_open_at or paper.start_time
    close_at = paper.exam_close_at or paper.end_time
    window_enforced = not mine_private
    in_window = True
    reason = ""
    if window_enforced:
        # T65：与 start 端点共用同一判定，避免"session 说能进、start 报错"
        reason = _exam_window_reason(paper)
        in_window = not reason

    ongoing = record is not None and int(record.is_completed or 0) == 0
    finished = record is not None and int(record.is_completed or 0) == 1

    elapsed = 0
    if ongoing and record.start_time:
        elapsed = max(0, int((now - record.start_time).total_seconds()))
    elif record and record.duration_used:
        elapsed = int(record.duration_used) * 60

    from . import contract
    questions = contract.question_total(db, paper)
    # D74：与 `POST /{paper_id}/start` 用同一个"能不能考"判定（题数 + 答案缺口），
    # 否则 session 说 can_enter=True、点进去 start 却 400「还没有录入正确答案」。
    _missing = contract.answer_gap(db, paper)
    session_ready = contract.exam_ready(paper, questions=questions, answers_missing=_missing)
    ready = questions > 0 and session_ready

    if ongoing:
        status = "ongoing"
        can_enter, reason = True, ""  # 进行中的卷不受时间窗影响（S2 口径：先允许交卷）
    elif not ready:
        status, can_enter = "blocked", False
        if not reason:
            reason = ("该卷暂无题目，暂不能进入考试" if questions <= 0
                      else contract.exam_block_message(
                          contract.exam_state(paper, questions=questions, answers_missing=_missing)))
    elif finished:
        # 已交过卷：允许再考（D44 允许多次提交，统计取最高分）
        status = "finished"
        can_enter = in_window
    else:
        status = "not_started" if in_window else "closed"
        can_enter = in_window

    return {
        "paper_id": paper.paper_id,
        "paper_name": paper.paper_name,
        "status": status,
        "can_enter": can_enter,
        "reason": reason,
        "question_count": questions,
        "duration_minutes": paper.duration,
        "window": {
            "enforced": window_enforced,
            "open_at": _iso_or_none(open_at),
            "close_at": _iso_or_none(close_at),
            "source": "private_material" if mine_private else "paper",
        },
        "record": None if record is None else {
            "record_id": record.record_id,
            "is_completed": int(record.is_completed or 0),
            "score": float(record.total_score or 0),
            "answered_count": int(record.answered_count or 0),
            "question_total": int(record.question_total or questions),
            "elapsed_seconds": elapsed,
            "started_at": _iso_or_none(record.start_time),
            "submitted_at": _iso_or_none(record.submit_time),
        },
        "attempts": db.query(ExamRecord).filter(
            ExamRecord.paper_id == paper_id,
            ExamRecord.user_id == current_user.user_id).count(),
    }

# ============================================================================
# T63（2026-11-26）：学生「考试情况」数据源
#   GET /api/exams/my-report
# 口径（D44）：同一份卷多次交卷取**最高分**；耗时为每次作答的 duration_used 之和；
# 曲线按交卷时间排；错题 TOP 走既有错题本接口（不在这里重复造）。
# ============================================================================

@router.get("/my-report", summary="我的考试情况（得分序列/每卷汇总）")
async def my_exam_report(
        current_user: SysUser = Depends(get_current_user),
        db: Session = Depends(get_db)
):
    rows = (db.query(ExamRecord, ExamPaper)
            .join(ExamPaper, ExamPaper.paper_id == ExamRecord.paper_id)
            .filter(ExamRecord.user_id == current_user.user_id,
                    ExamRecord.is_completed == 1)
            .order_by(ExamRecord.submit_time.asc().nullslast(), ExamRecord.record_id.asc())
            .all())

    series = []
    papers: dict[int, dict] = {}
    total_minutes = 0
    for rec, paper in rows:
        score = float(rec.total_score or 0)
        minutes = int(rec.duration_used or 0)
        if not minutes and rec.start_time and rec.submit_time:
            minutes = max(0, int((rec.submit_time - rec.start_time).total_seconds() // 60))
        total_minutes += minutes
        series.append({
            "record_id": rec.record_id,
            "paper_id": paper.paper_id,
            "paper_name": paper.paper_name,
            "score": round(score, 1),
            "submitted_at": _iso_or_none(rec.submit_time),
            "duration_minutes": minutes,
        })
        p = papers.setdefault(paper.paper_id, {
            "paper_id": paper.paper_id, "paper_name": paper.paper_name,
            "attempts": 0, "best_score": 0.0, "last_score": 0.0,
            "last_submitted_at": None, "total_minutes": 0,
        })
        p["attempts"] += 1
        p["best_score"] = max(p["best_score"], round(score, 1))
        p["last_score"] = round(score, 1)
        p["last_submitted_at"] = _iso_or_none(rec.submit_time)
        p["total_minutes"] += minutes

    best = max((x["score"] for x in series), default=0)
    avg = round(sum(x["score"] for x in series) / len(series), 1) if series else 0
    return {
        "summary": {
            "papers": len(papers),
            "attempts": len(series),
            "best_score": best,
            "avg_score": avg,
            "total_minutes": total_minutes,
        },
        "papers": sorted(papers.values(), key=lambda x: (x["last_submitted_at"] or ""), reverse=True),
        "series": series,
    }

