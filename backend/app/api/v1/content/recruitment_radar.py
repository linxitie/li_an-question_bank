"""警考雷达：资格卡、职位匹配、时间轴、待办、对比与考情。"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ....core.database import get_db
from ....core.security import get_current_user, get_optional_user
from ....models.models import (
    JobHistoryStat,
    JobReminder,
    JobTimelineNode,
    PolicePost,
    RecruitmentInfo,
    SysUser,
    UserJobCompare,
    UserJobTask,
    UserProfile,
)
from ....services.recruitment_deadline import (
    extract_registration_window,
    format_datetime,
)
from ....services.recruitment_match_service import (
    MATCH_VERSION,
    is_open_for_registration,
    match_job,
    parse_registration_deadline,
)

# 由公告标题物化出的“伪岗位”没有真实岗位明细，不能进入雷达。
RADAR_EXCLUDED_SOURCES = {"recruitment_info"}

router = APIRouter(prefix="/api/recruitment", tags=["招考雷达"])

# 雷达只展示公安、政法、公务员、事业单位相关岗位；
# 纯企业招聘、教师、医疗等公告由招考信息模块承载，不进入雷达。
RADAR_CATEGORIES = (
    "公安招警",
    "公安联考",
    "国考省考",
    "省考",
    "国考",
    "事业单位",
    "政法",
    "公务员",
)

CORE_FIELDS = ("degree", "major_name", "fresh_grad", "political_status", "gender")
DEAD_SOURCE_HOSTS = {"www.rszk.net", "rszk.net"}



class EligibilityPayload(BaseModel):
    degree: str = ""
    major_name: str = ""
    major_category: str = ""
    graduation_year: int | None = None
    fresh_grad: int | None = None
    age: int | None = None
    political_status: str = ""
    gender: str = ""
    veteran: int = 0
    grassroots_years: int = 0
    physical_ok: int | None = None
    preferred_regions: list[str] = []
    preferred_categories: list[str] = []


class TaskPayload(BaseModel):
    title: str
    due_at: str = ""


class ReminderPayload(BaseModel):
    remind_at: str | None = None


def _profile(db: Session, user_id: int) -> UserProfile | None:
    return db.query(UserProfile).filter(UserProfile.user_id == user_id).first()


def _eligibility(profile: UserProfile | None) -> dict[str, Any]:
    if profile is None:
        return {
            "degree": "",
            "major_name": "",
            "major_category": "",
            "graduation_year": None,
            "fresh_grad": None,
            "age": None,
            "political_status": "",
            "gender": "",
            "veteran": 0,
            "grassroots_years": 0,
            "physical_ok": None,
            "preferred_regions": [],
            "preferred_categories": [],
            "completed": False,
            "missing": list(CORE_FIELDS),
        }
    data = {
        "degree": profile.degree or "",
        "major_name": profile.major_name or "",
        "major_category": profile.major_category or "",
        "graduation_year": profile.graduation_year,
        "fresh_grad": profile.fresh_grad,
        "age": profile.age,
        "political_status": profile.political_status or "",
        "gender": profile.gender or "",
        "veteran": profile.veteran or 0,
        "grassroots_years": profile.grassroots_years or 0,
        "physical_ok": profile.physical_ok,
        "preferred_regions": profile.preferred_regions or [],
        "preferred_categories": profile.preferred_categories or [],
    }
    missing = [field for field in CORE_FIELDS if data.get(field) in ("", None)]
    data["missing"] = missing
    data["completed"] = not missing
    return data


def _safe_official_url(value: str | None) -> str:
    url = (value or "").strip()
    if not url:
        return ""
    if urlparse(url).netloc.lower() in DEAD_SOURCE_HOSTS:
        return ""
    return url


def _post_dict(
    post: PolicePost,
    announcement: RecruitmentInfo | None = None,
    *,
    deadline: datetime | None = None,
    deadline_source: str = "",
) -> dict[str, Any]:
    return {
        "post_id": post.post_id,
        "recruitment_id": post.recruitment_id,
        "announcement_title": (announcement.title if announcement else "") or "",
        "announcement_url": _safe_official_url(announcement.url if announcement else ""),
        "announcement_source": (
            (announcement.source_name if announcement else "")
            or (announcement.organization if announcement else "")
            or ""
        ),
        "announcement_publish_date": (
            (announcement.publish_date if announcement else "") or ""
        ),
        "job_name": post.job_name or "",
        "employer": post.employer or "",
        "province": post.province or "",
        "city": post.city or "",
        "category": post.category or "",
        "education_req": post.education_req or post.education or "",
        "major_req": post.major_req or post.profession or "",
        "political_req": post.political_req or "",
        "fresh_grad_req": post.fresh_grad_req or "",
        "grassroots_years": post.grassroots_years,
        "age_req": post.age_req or "",
        "physical_req": post.physical_req or "",
        "other_req": post.other_req or "",
        "plan_count": post.plan_count or 0,
        "ratio": post.ratio or "",
        "registration_start": post.registration_start or "",
        "registration_end": (
            format_datetime(deadline) if deadline is not None else (post.registration_end or "")
        ),
        "deadline_source": deadline_source,
        "official_url": _safe_official_url(post.official_url or (announcement.url if announcement else "")),
    }


def _match_payload(profile: UserProfile | None, post: PolicePost) -> dict[str, Any]:
    """把匹配对象同时展开为顶层字段，兼容旧前端。"""
    if profile is None:
        return {
            "match": None,
            "match_score": None,
            "match_level": None,
            "match_reasons": [],
        }
    result = match_job(profile, post)
    return {
        "match": result,
        "match_score": result["score"],
        "match_level": result["level"],
        "match_reasons": result["reasons"],
        "match_version": MATCH_VERSION,
        "match_checked_at": datetime.now().isoformat(timespec="seconds"),
    }


def _parse_date(value: str | None) -> datetime | None:
    matches = re.findall(r"20\d{2}[-/年]\d{1,2}[-/月]\d{1,2}", value or "")
    if not matches:
        return None
    digits = re.findall(r"\d+", matches[0])
    try:
        return datetime(int(digits[0]), int(digits[1]), int(digits[2]))
    except (IndexError, ValueError):
        return None


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    clean = value.strip().replace("/", "-").replace("年", "-").replace("月", "-").replace("日", "")
    try:
        return datetime.fromisoformat(clean)
    except ValueError:
        return _parse_date(clean)


def resolve_deadline(
    post: PolicePost, rec: RecruitmentInfo | None
) -> tuple[datetime | None, str]:
    """岗位表字段 → 公告结构化字段 → 公告正文报名时段，逐级兜底。

    不再依赖“报名截止”等固定词，也不把出生日期、缴费时间当报名截止。
    """
    direct = parse_registration_deadline(post.registration_end)
    if direct:
        return direct, "岗位表"
    if rec is None:
        return None, ""
    # publish_date 在库里是字符串；解析器需要 datetime，统一在这里转换，
    # 否则遇到「岗位表无截止时间、需回退到公告字段」时会抛 AttributeError。
    published = rec.publish_date
    published_at = _parse_datetime(published) if isinstance(published, str) else None
    for value, label in (
        (rec.registration_end, "公告结构化截止时间"),
        (rec.registration_start, "公告结构化报名时间"),
    ):
        window = extract_registration_window(str(value or ""), published_at=published_at)
        if window and window.end:
            return window.end, label
    window = extract_registration_window(
        f"{rec.title or ''}\n{rec.content or ''}", published_at=published_at
    )
    if window and window.end:
        return window.end, "公告正文报名时段"
    return None, ""


def _deadline_status(post: PolicePost, deadline: datetime | None) -> str:
    """返回 open / unverified / expired，供前端分区展示。"""
    if deadline is None:
        return "unverified"
    return "open" if is_open_for_registration(post, deadline=deadline) else "expired"


def _deadline_for_post(db: Session, post: PolicePost) -> tuple[datetime | None, str]:
    """单岗位 Convenience 包装：查一次公告后交给 resolve_deadline。"""
    rec = None
    if post.recruitment_id:
        rec = (
            db.query(RecruitmentInfo)
            .filter(RecruitmentInfo.recruitment_id == post.recruitment_id)
            .first()
        )
    return resolve_deadline(post, rec)


@router.get("/eligibility")
async def get_eligibility(
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return _eligibility(_profile(db, current_user.user_id))


@router.put("/eligibility")
async def save_eligibility(
    body: EligibilityPayload,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    profile = _profile(db, current_user.user_id)
    if profile is None:
        profile = UserProfile(user_id=current_user.user_id)
        db.add(profile)
        db.flush()
    for field in (
        "degree",
        "major_name",
        "major_category",
        "graduation_year",
        "fresh_grad",
        "age",
        "political_status",
        "gender",
        "veteran",
        "grassroots_years",
        "physical_ok",
        "preferred_regions",
        "preferred_categories",
    ):
        setattr(profile, field, getattr(body, field))
    profile.eligibility_completed = 1 if not [
        f for f in CORE_FIELDS if getattr(profile, f) in ("", None)
    ] else 0
    profile.eligibility_updated_at = datetime.now()
    db.commit()
    return _eligibility(profile)


def _filtered_posts(
    db: Session,
    *,
    province: str,
    education: str,
    major: str,
    political: str,
    keyword: str,
) -> tuple[list[PolicePost], dict[int, RecruitmentInfo]]:
    query = db.query(PolicePost).filter(
        PolicePost.status == 1,
        PolicePost.parse_status == "parsed",
        PolicePost.category.in_(RADAR_CATEGORIES),
        or_(
            PolicePost.source.is_(None),
            ~PolicePost.source.in_(RADAR_EXCLUDED_SOURCES),
        ),
    )
    if keyword.strip():
        kw = f"%{keyword.strip()}%"
        query = query.filter(
            or_(
                PolicePost.job_name.like(kw),
                PolicePost.employer.like(kw),
                PolicePost.major_req.like(kw),
            )
        )
    if province.strip():
        query = query.filter(
            or_(
                PolicePost.province.like(f"%{province.strip()}%"),
                PolicePost.city.like(f"%{province.strip()}%"),
            )
        )
    if education.strip():
        query = query.filter(PolicePost.education_req.like(f"%{education.strip()}%"))
    if major.strip():
        query = query.filter(
            or_(
                PolicePost.major_req.like(f"%{major.strip()}%"),
                PolicePost.profession.like(f"%{major.strip()}%"),
            )
        )
    if political.strip():
        query = query.filter(PolicePost.political_req.like(f"%{political.strip()}%"))
    rows = query.order_by(PolicePost.post_id.desc()).all()
    rec_ids = {post.recruitment_id for post in rows if post.recruitment_id}
    rec_map = {
        rec.recruitment_id: rec
        for rec in db.query(RecruitmentInfo)
        .filter(RecruitmentInfo.recruitment_id.in_(rec_ids))
        .all()
    } if rec_ids else {}
    return rows, rec_map


def _classify_rows(
    rows: list[PolicePost], rec_map: dict[int, RecruitmentInfo]
) -> tuple[
    list[PolicePost],
    list[PolicePost],
    list[PolicePost],
    dict[int, tuple[datetime | None, str]],
]:
    """按报名截止时间把岗位分为可报名 / 待核实 / 已截止三组。

    有明确截止时间且已过期的岗位不再被静默丢弃：它们进入“已截止”分区，
    在前端展示真实截止日期，避免被误读成“待核实”。
    """
    open_rows: list[PolicePost] = []
    pending_rows: list[PolicePost] = []
    expired_rows: list[PolicePost] = []
    deadlines: dict[int, tuple[datetime | None, str]] = {}
    # 同一公告下的上百/上千个岗位共享同一份报名时间解析结果。
    # 不缓存会对每条岗位重复跑正则解析，1.6 万条岗位要十几秒。
    resolved_cache: dict[tuple[str, int | None], tuple[datetime | None, str]] = {}
    for post in rows:
        cache_key = (post.registration_end or "", post.recruitment_id)
        if cache_key in resolved_cache:
            deadline, source = resolved_cache[cache_key]
        else:
            deadline, source = resolve_deadline(post, rec_map.get(post.recruitment_id))
            resolved_cache[cache_key] = (deadline, source)
        deadlines[post.post_id] = (deadline, source)
        status = _deadline_status(post, deadline)
        if status == "open":
            open_rows.append(post)
        elif status == "unverified":
            pending_rows.append(post)
        else:
            expired_rows.append(post)
    return open_rows, pending_rows, expired_rows, deadlines


def _radar_response(
    db: Session,
    profile: UserProfile | None,
    rows: list[PolicePost],
    rec_map: dict[int, RecruitmentInfo],
    *,
    page: int,
    page_size: int,
    deadline_status: str,
    hidden_expired: int = 0,
    deadlines: dict[int, tuple[datetime | None, str]] | None = None,
) -> dict[str, Any]:
    total = len(rows)
    start = (page - 1) * page_size
    items = []
    deadlines = deadlines or {}
    for post in rows[start : start + page_size]:
        deadline, source = deadlines.get(post.post_id, (None, ""))
        item = _post_dict(
            post, rec_map.get(post.recruitment_id), deadline=deadline, deadline_source=source
        )
        item["deadline_status"] = deadline_status
        item.update(_match_payload(profile, post))
        items.append(item)
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "hidden_expired": hidden_expired,
        "items": items,
    }


@router.get("/radar")
async def radar(
    province: str = Query("", max_length=50),
    education: str = Query("", max_length=30),
    major: str = Query("", max_length=100),
    political: str = Query("", max_length=30),
    keyword: str = Query("", max_length=100),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=50),
    current_user: SysUser | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    profile = _profile(db, current_user.user_id) if current_user else None
    rows, rec_map = _filtered_posts(
        db, province=province, education=education, major=major,
        political=political, keyword=keyword,
    )
    open_rows, _, _, deadlines = _classify_rows(rows, rec_map)
    return _radar_response(
        db, profile, open_rows, rec_map,
        page=page, page_size=page_size, deadline_status="open",
        deadlines=deadlines,
    )


@router.get("/radar/expired")
async def expired_radar(
    province: str = Query("", max_length=50),
    education: str = Query("", max_length=30),
    major: str = Query("", max_length=100),
    political: str = Query("", max_length=30),
    keyword: str = Query("", max_length=100),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=50),
    current_user: SysUser | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    """有明确报名截止时间但已过期的岗位；保留真实截止日期供检索参考。"""
    profile = _profile(db, current_user.user_id) if current_user else None
    rows, rec_map = _filtered_posts(
        db, province=province, education=education, major=major,
        political=political, keyword=keyword,
    )
    _, _, expired_rows, deadlines = _classify_rows(rows, rec_map)
    return _radar_response(
        db, profile, expired_rows, rec_map,
        page=page, page_size=page_size, deadline_status="expired",
        deadlines=deadlines,
    )


@router.get("/radar/pending")
async def pending_radar(
    province: str = Query("", max_length=50),
    education: str = Query("", max_length=30),
    major: str = Query("", max_length=100),
    political: str = Query("", max_length=30),
    keyword: str = Query("", max_length=100),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=50),
    current_user: SysUser | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    """截止时间未在岗位表或公告正文中写明的岗位，单独进入待核实分区。"""
    profile = _profile(db, current_user.user_id) if current_user else None
    rows, rec_map = _filtered_posts(
        db, province=province, education=education, major=major,
        political=political, keyword=keyword,
    )
    _, pending_rows, _, deadlines = _classify_rows(rows, rec_map)
    return _radar_response(
        db, profile, pending_rows, rec_map,
        page=page, page_size=page_size, deadline_status="unverified",
        deadlines=deadlines,
    )


@router.get("/jobs/{post_id}")
async def job_detail(
    post_id: int,
    current_user: SysUser | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    post = (
        db.query(PolicePost)
        .filter(
            PolicePost.post_id == post_id,
            PolicePost.category.in_(RADAR_CATEGORIES),
            or_(
            PolicePost.source.is_(None),
            ~PolicePost.source.in_(RADAR_EXCLUDED_SOURCES),
        ),
        )
        .first()
    )
    if post is None:
        raise HTTPException(status_code=404, detail="职位不存在")
    rec = (
        db.query(RecruitmentInfo)
        .filter(RecruitmentInfo.recruitment_id == post.recruitment_id)
        .first()
    )
    deadline, deadline_source = resolve_deadline(post, rec)
    deadline_status = _deadline_status(post, deadline)
    profile = _profile(db, current_user.user_id) if current_user else None
    item = _post_dict(post, rec, deadline=deadline, deadline_source=deadline_source)
    item["deadline_status"] = deadline_status
    item.update(_match_payload(profile, post))
    return item


@router.get("/jobs/{post_id}/match")
async def job_match(
    post_id: int,
    current_user: SysUser | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    post = (
        db.query(PolicePost)
        .filter(
            PolicePost.post_id == post_id,
            PolicePost.category.in_(RADAR_CATEGORIES),
            or_(
            PolicePost.source.is_(None),
            ~PolicePost.source.in_(RADAR_EXCLUDED_SOURCES),
        ),
        )
        .first()
    )
    if post is None:
        raise HTTPException(status_code=404, detail="职位不存在")
    deadline_status = _deadline_status(post, _deadline_for_post(db, post)[0])
    profile = _profile(db, current_user.user_id) if current_user else None
    return {
        "post_id": post.post_id,
        "job_name": post.job_name or "",
        "deadline_status": deadline_status,
        **_match_payload(profile, post),
    }


@router.get("/jobs/{post_id}/timeline")
async def job_timeline(
    post_id: int,
    db: Session = Depends(get_db),
):
    post = (
        db.query(PolicePost)
        .filter(
            PolicePost.post_id == post_id,
            PolicePost.category.in_(RADAR_CATEGORIES),
            or_(
            PolicePost.source.is_(None),
            ~PolicePost.source.in_(RADAR_EXCLUDED_SOURCES),
        ),
        )
        .first()
    )
    if post is None:
        raise HTTPException(status_code=404, detail="职位不存在")
    nodes = (
        db.query(JobTimelineNode)
        .filter(JobTimelineNode.post_id == post_id)
        .order_by(JobTimelineNode.start_at)
        .all()
    )
    if not nodes:
        fallback = []
        if post.registration_start:
            fallback.append(
                {"node_type": "registration_start", "title": "报名开始", "date": post.registration_start}
            )
        if post.registration_end:
            fallback.append(
                {"node_type": "registration_end", "title": "报名截止", "date": post.registration_end}
            )
        return {"source": "fallback", "nodes": fallback}
    return {
        "source": "parsed",
        "nodes": [
            {
                "node_type": node.node_type,
                "title": node.title,
                "start_at": node.start_at or "",
                "end_at": node.end_at or "",
                "evidence": node.evidence or "",
                "confidence": node.confidence or 0,
            }
            for node in nodes
        ],
    }


def _ensure_tasks(db: Session, user_id: int, post: PolicePost) -> list[UserJobTask]:
    tasks = (
        db.query(UserJobTask)
        .filter(UserJobTask.user_id == user_id, UserJobTask.post_id == post.post_id)
        .order_by(UserJobTask.task_id)
        .all()
    )
    if tasks:
        return tasks
    text = f"{post.other_req or ''} {post.major_req or ''}".lower()
    defaults = [
        ("registration_form", "准备报名表、身份证与证件照", post.registration_end or ""),
        ("education", "准备学信网学历/学籍证明", ""),
    ]
    if "党员" in text:
        defaults.append(("party", "准备党员/预备党员证明", ""))
    if "基层" in text:
        defaults.append(("grassroots", "准备基层工作经历证明", ""))
    if "体能" in text:
        defaults.append(("physical", "准备体能测试承诺书并完成自评", ""))
    for code, title, due in defaults:
        db.add(
            UserJobTask(
                user_id=user_id,
                post_id=post.post_id,
                task_code=code,
                title=title,
                due_at=due,
                source="auto",
            )
        )
    db.commit()
    return (
        db.query(UserJobTask)
        .filter(UserJobTask.user_id == user_id, UserJobTask.post_id == post.post_id)
        .all()
    )


@router.get("/jobs/{post_id}/tasks")
async def list_tasks(
    post_id: int,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    post = (
        db.query(PolicePost)
        .filter(
            PolicePost.post_id == post_id,
            PolicePost.category.in_(RADAR_CATEGORIES),
            or_(
            PolicePost.source.is_(None),
            ~PolicePost.source.in_(RADAR_EXCLUDED_SOURCES),
        ),
        )
        .first()
    )
    if post is None:
        raise HTTPException(status_code=404, detail="职位不存在")
    tasks = _ensure_tasks(db, current_user.user_id, post)
    return {
        "items": [
            {
                "task_id": task.task_id,
                "task_code": task.task_code,
                "title": task.title,
                "due_at": task.due_at or "",
                "status": task.status,
            }
            for task in tasks
        ]
    }


@router.post("/jobs/{post_id}/tasks")
async def add_task(
    post_id: int,
    body: TaskPayload,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    post = (
        db.query(PolicePost)
        .filter(
            PolicePost.post_id == post_id,
            PolicePost.category.in_(RADAR_CATEGORIES),
            or_(
            PolicePost.source.is_(None),
            ~PolicePost.source.in_(RADAR_EXCLUDED_SOURCES),
        ),
        )
        .first()
    )
    if post is None:
        raise HTTPException(status_code=404, detail="职位不存在")
    task = UserJobTask(
        user_id=current_user.user_id,
        post_id=post_id,
        task_code=f"manual_{int(datetime.now().timestamp())}",
        title=body.title,
        due_at=body.due_at,
        source="manual",
    )
    db.add(task)
    db.commit()
    return {"task_id": task.task_id, "title": task.title}


@router.patch("/tasks/{task_id}")
async def toggle_task(
    task_id: int,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    task = (
        db.query(UserJobTask)
        .filter(UserJobTask.task_id == task_id, UserJobTask.user_id == current_user.user_id)
        .first()
    )
    if task is None:
        raise HTTPException(status_code=404, detail="待办不存在")
    task.status = 0 if task.status else 1
    db.commit()
    return {"task_id": task.task_id, "status": task.status}


@router.get("/compare")
async def list_compare(
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(PolicePost)
        .join(UserJobCompare, UserJobCompare.post_id == PolicePost.post_id)
        .filter(UserJobCompare.user_id == current_user.user_id)
        .all()
    )
    items = []
    for post in rows:
        rec = (
            db.query(RecruitmentInfo)
            .filter(RecruitmentInfo.recruitment_id == post.recruitment_id)
            .first()
        )
        items.append(_post_dict(post, rec))
    return {"items": items}


@router.post("/compare/{post_id}")
async def add_compare(
    post_id: int,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    count = db.query(UserJobCompare).filter(UserJobCompare.user_id == current_user.user_id).count()
    if count >= 3:
        raise HTTPException(status_code=400, detail="对比篮最多 3 个职位")
    exists = (
        db.query(UserJobCompare)
        .filter(UserJobCompare.user_id == current_user.user_id, UserJobCompare.post_id == post_id)
        .first()
    )
    if exists is None:
        db.add(UserJobCompare(user_id=current_user.user_id, post_id=post_id))
        db.commit()
    return {"ok": True, "count": min(3, count + 1)}


@router.delete("/compare/{post_id}")
async def remove_compare(
    post_id: int,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    db.query(UserJobCompare).filter(
        UserJobCompare.user_id == current_user.user_id, UserJobCompare.post_id == post_id
    ).delete()
    db.commit()
    return {"ok": True}


@router.get("/jobs/{post_id}/history")
async def job_history(post_id: int, db: Session = Depends(get_db)):
    post = (
        db.query(PolicePost)
        .filter(
            PolicePost.post_id == post_id,
            PolicePost.category.in_(RADAR_CATEGORIES),
            or_(
            PolicePost.source.is_(None),
            ~PolicePost.source.in_(RADAR_EXCLUDED_SOURCES),
        ),
        )
        .first()
    )
    if post is None:
        raise HTTPException(status_code=404, detail="职位不存在")
    rows = (
        db.query(JobHistoryStat)
        .filter(
            or_(
                JobHistoryStat.post_id == post_id,
                JobHistoryStat.province == post.province,
            )
        )
        .order_by(JobHistoryStat.year.desc(), JobHistoryStat.stat_id)
        .limit(50)
        .all()
    )
    return {
        "items": [
            {
                "year": row.year,
                "job_name": row.job_name or "",
                "employer": row.employer or "",
                "min_score": row.min_score,
                "avg_score": row.avg_score,
                "applicants": row.applicants,
                "plan_count": row.plan_count,
                "ratio": row.ratio,
                "source_name": row.source_name or "",
                "source_url": row.source_url or "",
                "confidence": row.confidence,
            }
            for row in rows
        ],
        "note": "暂无历年数据" if not rows else "数据仅供参考，以官方公布为准",
    }


@router.get("/jobs/{post_id}/reminder-suggestion")
async def reminder_suggestion(post_id: int, db: Session = Depends(get_db)):
    post = (
        db.query(PolicePost)
        .filter(
            PolicePost.post_id == post_id,
            PolicePost.category.in_(RADAR_CATEGORIES),
            or_(
            PolicePost.source.is_(None),
            ~PolicePost.source.in_(RADAR_EXCLUDED_SOURCES),
        ),
        )
        .first()
    )
    if post is None:
        raise HTTPException(status_code=404, detail="职位不存在")
    deadline, source = _deadline_for_post(db, post)
    if deadline is None:
        return {
            "deadline_at": None,
            "suggested_at": None,
            "source": "",
            "message": "公告未写明确报名截止时间，请手动选择提醒日期",
        }
    suggested = deadline - timedelta(hours=24)
    if suggested <= datetime.now():
        suggested = datetime.now() + timedelta(hours=1)
    return {
        "deadline_at": deadline.isoformat(),
        "suggested_at": suggested.isoformat(),
        "source": source,
        "message": f"已识别报名截止时间（{source}），默认提前 24 小时提醒",
    }


@router.post("/jobs/{post_id}/remind")
async def create_reminder(
    post_id: int,
    body: ReminderPayload | None = None,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    post = (
        db.query(PolicePost)
        .filter(
            PolicePost.post_id == post_id,
            PolicePost.category.in_(RADAR_CATEGORIES),
            or_(
            PolicePost.source.is_(None),
            ~PolicePost.source.in_(RADAR_EXCLUDED_SOURCES),
        ),
        )
        .first()
    )
    if post is None:
        raise HTTPException(status_code=404, detail="职位不存在")
    supplied = _parse_datetime(body.remind_at if body else None)
    deadline, _source = _deadline_for_post(db, post)
    if supplied is not None:
        remind_at = supplied
    elif deadline is not None:
        remind_at = deadline - timedelta(hours=24)
    else:
        raise HTTPException(
            status_code=400,
            detail="该公告没有明确报名截止时间，请选择提醒日期",
        )
    if remind_at <= datetime.now():
        raise HTTPException(status_code=400, detail="提醒时间必须晚于当前时间")
    exists = (
        db.query(JobReminder)
        .filter(
            JobReminder.user_id == current_user.user_id,
            JobReminder.post_id == post_id,
            JobReminder.node_type == "registration_end",
        )
        .first()
    )
    if exists is None:
        db.add(
            JobReminder(
                user_id=current_user.user_id,
                post_id=post_id,
                node_type="registration_end",
                remind_at=remind_at,
                channel="notification",
                status="pending",
            )
        )
        db.commit()
    else:
        exists.remind_at = remind_at
        exists.status = "pending"
        exists.sent_at = None
        db.commit()
    return {"ok": True, "remind_at": remind_at.isoformat()}
