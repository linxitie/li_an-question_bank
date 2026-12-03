"""考点关联 + 科目/题型取建（I-7：pure move 自 backend/app/api/v1/question_import.py，任务 42）

三个函数体逐字节原样搬迁，**零逻辑变更**：
  · `_link_knowledge_points` —— 分类引擎 → QuestionKnowledge 关联（幂等、异常不阻断）
  · `_get_or_create_subject` —— 科目取建（强制走 SUBJECT_NAME_MAP 预定义 subject_id）
  · `_get_or_create_type`    —— 题型取建（type_code 带 subject_id 前缀，跨科目唯一）

依赖方向单向：本模块只依赖 models / question_classifier / text_parser / .tags，
**不反向依赖 api.v1.question_import**，故 `question_ingest/__init__.py` 可直接 eager re-export。
"""
import json
import logging

from fastapi import HTTPException
from sqlalchemy import and_
from sqlalchemy.orm import Session

from ...models.models import QuestionGroup, QuestionKnowledge, QuestionSubject, QuestionType
from .tags import SUBJECT_NAME_MAP
from typing import Optional

logger = logging.getLogger(__name__)


def _sc_id_for(subject_id: int, name: str) -> Optional[int]:
    """把 sub_categories 名称映射为规范 ID；名称不合法返回 None。"""
    try:
        from ..taxonomy.canonical import sub_categories
        for sc in sub_categories().values():
            if int(sc.get("subject_id") or 0) == int(subject_id) and str(sc.get("name") or "") == str(name or ""):
                return int(sc["id"])
    except Exception:
        return None
    return None


def _canonical_sc_name(question) -> str:
    """从 question_bank 的三个子科目文本列取当前科目对应的名称。"""
    sid = int(getattr(question, "subject_id", 0) or 0)
    field_name = {1: "xingce_subcategory", 2: "shenlun_subcategory", 3: "gongzhuan_subcategory"}.get(sid)
    return str(getattr(question, field_name, "") or "") if field_name else ""


def _fallback_point(subject_id: Optional[int], sub_category_id: Optional[int]) -> Optional[dict]:
    """分类器完全无信号时的收容：先同知识点第一个考点，再同科目第一个考点。

    只作为 need_review=1 的临时落点，避免学生端出现「未分类」；
    审计里必须留下 source=fallback，禁止当成已判定。
    """
    try:
        from ..taxonomy.canonical import by_subject, children_of_subcategory
        pool = children_of_subcategory(int(sub_category_id)) if sub_category_id else []
        if not pool and subject_id:
            pool = by_subject(int(subject_id))
        return pool[0] if pool else None
    except Exception:
        return None


def _link_knowledge_points(db: Session, questions, stats: Optional[dict] = None) -> int:
    """对导入题目运行三层分类 v3，写 point_id/sub_category_id/need_review。

    与旧实现的关键差异（P3 导入闸门）：
      · 不再只写 QuestionKnowledge —— 学生在题库/练习页读的是
        question_bank.point_id + sub_category_id，只写关联表等于没分类；
      · 低置信（review/blocked）**仍然落 best 考点**，但 need_review=1，
        既不把题静默塞进「其他」，也不因分类不确定就丢题；
      · 完全无信号时按知识点/科目兜底，保证 0 未分类，审计 source=fallback。

    仅 db.add / 字段赋值，不 commit，由调用方提交。
    返回成功建立考点关联的题目数。
    """
    if not questions:
        return 0
    try:
        from ..taxonomy.classifier_v3 import default_classifier
        from ..taxonomy.canonical import by_subject, children_of_subcategory
        classifier = default_classifier()
    except Exception as e:
        logger.warning(f"classifier_v3 不可用，回退旧分类器: {e}")
        classifier = None

    if stats is not None:
        stats.setdefault("tier", {})
        stats.setdefault("source", {})

    linked = 0
    for q in questions:
        try:
            sc_id = getattr(q, "sub_category_id", None)
            sc_name_text = _canonical_sc_name(q)
            if not sc_id and sc_name_text:
                sc_id = _sc_id_for(int(q.subject_id or 0), sc_name_text)

            context_text = ""
            if getattr(q, "group_id", None):
                group = db.get(QuestionGroup, int(q.group_id))
                context_text = str(getattr(group, "shared_content", "") or "")

            result = None
            if classifier is not None:
                options_text = json.dumps(q.options, ensure_ascii=False) if q.options else None
                result = classifier.classify(
                    question_text=q.question_content or "",
                    subject_id=q.subject_id,
                    sub_category_id=sc_id,
                    options_text=options_text,
                    context_text=context_text,
                )

            source = "classifier"
            if not result or not result.get("point_id"):
                fb = _fallback_point(q.subject_id, sc_id)
                if not fb:
                    q.need_review = 1
                    if stats is not None:
                        stats["tier"]["blocked"] = stats["tier"].get("blocked", 0) + 1
                        stats["source"]["unclassified"] = stats["source"].get("unclassified", 0) + 1
                    continue
                result = {
                    "point_id": int(fb["id"]),
                    "sub_category_id": int(fb["sub_category_id"]),
                    "tier": "blocked",
                    "score": 0.0,
                    "reason": "无文本信号，按知识点兜底",
                }
                source = "fallback"

            q.point_id = int(result["point_id"])
            q.sub_category_id = int(result["sub_category_id"])
            if result.get("tier") != "auto":
                q.need_review = 1

            # 旧字段同步：三端旧页面仍读 xingce/shenlun/gongzhuan_subcategory
            try:
                from ..taxonomy.canonical import sc_name as _sc_name
                new_name = _sc_name(q.sub_category_id)
                if new_name:
                    if int(q.subject_id) == 1:
                        q.xingce_subcategory = new_name
                    elif int(q.subject_id) == 2:
                        q.shenlun_subcategory = new_name
                    elif int(q.subject_id) == 3:
                        q.gongzhuan_subcategory = new_name
            except Exception:
                pass

            existing = db.query(QuestionKnowledge).filter(
                QuestionKnowledge.question_id == q.question_id,
                QuestionKnowledge.knowledge_point_id == q.point_id,
            ).first()
            if not existing:
                db.add(QuestionKnowledge(
                    question_id=q.question_id,
                    knowledge_point_id=q.point_id,
                ))
                linked += 1

            if stats is not None:
                tier = str(result.get("tier") or "blocked")
                stats["tier"][tier] = stats["tier"].get(tier, 0) + 1
                stats["source"][source] = stats["source"].get(source, 0) + 1
        except Exception as e:
            logger.warning(f"考点关联失败 question_id={getattr(q, 'question_id', None)}: {e}")
            try:
                q.need_review = 1
            except Exception:
                pass
    return linked

def _get_or_create_subject(db: Session, name: str) -> QuestionSubject:
    """获取或创建科目（强制使用预定义 subject_id 映射）"""
    # 首先尝试预定义的 subject_id 查找
    sid = SUBJECT_NAME_MAP.get(name)
    if sid:
        subject = db.query(QuestionSubject).filter(
            QuestionSubject.subject_id == sid
        ).first()
        if subject:
            return subject

    # 按名称查找
    subject = db.query(QuestionSubject).filter(
        QuestionSubject.subject_name == name
    ).first()
    if subject:
        return subject

    # 创建新科目（使用预定义 ID 或自增）
    if sid:
        subject = QuestionSubject(
            subject_id=sid,
            subject_name=name,
            subject_code=f"auto_{name}"
        )
    else:
        subject = QuestionSubject(subject_name=name, subject_code=f"auto_{name}")
    try:
        db.add(subject)
        db.flush()
    except Exception:
        db.rollback()
        subject = db.query(QuestionSubject).filter(
            QuestionSubject.subject_name == name
        ).first()
    return subject


def _get_or_create_type(db: Session, type_name: str, subject_id: int) -> QuestionType:
    """
    获取或创建题型（处理并发重复插入与跨科目 type_code 冲突）。

    根因修复：原 type_code=f"auto_{type_name}" 在跨科目（如行测与公专都有"单选题"）时
    违反 type_code 的 UNIQUE 约束 → commit 失败 → rollback → 再查询 (type_name, subject_id)
    仍返回 None → qtype.type_id 抛 AttributeError。
    修复：type_code 改为带 subject_id 前缀，确保跨科目唯一；并加 fallback 防止返回 None。
    """
    # 规范化 type_name（防止脏数据）
    if not type_name:
        type_name = '选择题'

    # 1. 主查询：(type_name, subject_id)
    qtype = db.query(QuestionType).filter(
        and_(
            QuestionType.type_name == type_name,
            QuestionType.subject_id == subject_id
        )
    ).first()
    if qtype:
        return qtype

    # 2. 兼容旧数据：按 type_code 查询（旧格式 "auto_{type_name}"，可能跨科目存在）
    legacy_code = f"auto_{type_name}"
    qtype = db.query(QuestionType).filter(
        QuestionType.type_code == legacy_code
    ).first()
    if qtype:
        # 旧记录存在但 subject_id 不匹配 → 复用其 type_id 关联到当前科目
        # 为避免破坏其他科目已有引用，这里改为：在该 type_id 下创建一条科目映射
        # 实际上更安全的做法是新建一条带新 type_code 的记录
        pass  # 落到下面的创建逻辑

    # 3. 创建新记录：type_code 带 subject_id 前缀确保跨科目唯一
    new_type_code = f"auto_{subject_id}_{type_name}"
    qtype = QuestionType(
        type_name=type_name,
        type_code=new_type_code,
        subject_id=subject_id,
        is_objective=1 if type_name in ('选择题', '单选题', '多选题') else 0
    )
    try:
        db.add(qtype)
        db.commit()
        db.refresh(qtype)
        return qtype
    except Exception as e:
        db.rollback()
        logger.warning(f"_get_or_create_type 创建失败(type_name={type_name}, subject_id={subject_id}): {e}")
        # 4. 并发场景：重新查询
        qtype = db.query(QuestionType).filter(
            and_(
                QuestionType.type_name == type_name,
                QuestionType.subject_id == subject_id
            )
        ).first()
        if qtype:
            return qtype
        # 5. 终极兜底：按新 type_code 再查一次
        qtype = db.query(QuestionType).filter(
            QuestionType.type_code == new_type_code
        ).first()
        if qtype:
            return qtype
        # 6. 仍失败：抛出明确异常，避免返回 None 导致上层 qtype.type_id 报错
        raise HTTPException(
            status_code=500,
            detail=f"题型创建失败: type_name={type_name}, subject_id={subject_id}, code={new_type_code}"
        )