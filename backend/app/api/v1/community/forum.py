"""
论坛 API - 论坛模块完善版
关键词工程:发帖/评论前 DFA 敏感词检测 + 审计日志

接口清单(共 12 个):
  GET    /api/forum/posts                    帖子列表(含 user 信息)
  GET    /api/forum/posts/{post_id}          帖子详情
  POST   /api/forum/posts                    发帖(关键词过滤 + 附件)
  DELETE /api/forum/posts/{post_id}          删除帖子(本人或管理员)
  POST   /api/forum/posts/{post_id}/like     帖子点赞切换
  GET    /api/forum/posts/{post_id}/comments 评论列表
  POST   /api/forum/posts/{post_id}/comments 发评论(关键词过滤)
  POST   /api/forum/comments/{comment_id}/like 评论点赞切换
  POST   /api/forum/upload                   上传学习资料附件
  GET    /api/forum/users/{user_id}/public   用户公开信息
  GET    /api/forum/my-posts                 我的帖子(需登录)
  GET    /api/forum/stats                    论坛统计
"""
import os
import re
import json
import time
import uuid
import logging
from collections import OrderedDict
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Query, UploadFile, File, Form, Request, HTTPException
from sqlalchemy.orm import Session, aliased
from sqlalchemy import func, or_, and_, String

from ....core.database import get_db, SessionLocal
from ....core.config import settings
from pydantic import BaseModel, Field
from ....core.security import get_current_user, get_optional_user
from ....services import media_service
from ....models.models import (
    ForumPost, ForumComment, ForumLike, ForumFavorite, ForumCommentFavorite,
    ForumSticker, ForumReport, ForumDraft, ForumPostDraft, SysUser, SysOperationLog
)
from ....services.sensitive_words import SensitiveLevel
from ....services.content_guard import guard_text, judgments as content_guard_judgments
from ....services.rich_text import sanitize_rich_text
from ....services.forum_title_ai import generate_forum_title, needs_ai_title
from ....services.event_consumer import outbox_mode_enabled, record_user_action
from ....core.trigger_types import TRIGGER_FORUM_POSTED
from ....core.exceptions import (
    BusinessLogicError,
    DuplicateResourceError,
    ValidationError,
    ResourceNotFoundError,
)

router = APIRouter(prefix="/api/forum", tags=["论坛"])

TITLE_COLORS = {"default", "red", "gold", "blue", "green", "purple"}


class BatchPostIds(BaseModel):
    """批量操作帖子 ID（上限 100，避免单次请求过重）。"""

    post_ids: List[int] = Field(..., min_length=1, max_length=100)
logger = logging.getLogger(__name__)

# 点赞表情白名单：只接受固定码，避免任意文本/图片进入
REACTION_CODES = ("like", "love", "haha", "wow", "sad", "angry")


# ============================== 辅助函数 ==============================

# === E6 发帖事件去重（P2-28） ===
# 统一上报 forum.posted，且按 post id 幂等：同一帖子的创建/回复/重复上报
# 只计一次。仅发帖创建与回帖尝试上报（回复在帖子已上报后被去重），
# 点赞/删除等只读或非创建行为一律不上报。
_FORUM_POSTED_EVENT_IDS: "OrderedDict[int, None]" = OrderedDict()
_FORUM_POSTED_EVENT_LIMIT = 4096


def reset_forum_posted_events() -> None:
    """清空 E6 去重缓存（测试隔离用）。"""
    _FORUM_POSTED_EVENT_IDS.clear()


def _claim_forum_posted_event(post_id: int) -> bool:
    """抢占该帖子的 forum.posted 上报资格；已上报过返回 False。"""
    if post_id in _FORUM_POSTED_EVENT_IDS:
        return False
    _FORUM_POSTED_EVENT_IDS[post_id] = None
    while len(_FORUM_POSTED_EVENT_IDS) > _FORUM_POSTED_EVENT_LIMIT:
        _FORUM_POSTED_EVENT_IDS.popitem(last=False)
    return True


def _release_forum_posted_event(post_id: int) -> None:
    """上报失败时归还资格，允许后续重试。"""
    _FORUM_POSTED_EVENT_IDS.pop(post_id, None)


async def _publish_forum_posted(
    db: Session,
    user_id: int,
    post_id: int,
    *,
    action: str = "created",
) -> bool:
    """按 post id 幂等上报 E6 ``forum.posted``。

    - 只发一次：同一帖子的重复上报（回复 / 重试 / 并发重复）直接忽略；
    - 上报异常不影响业务流程，但归还去重资格以便下次重试。
    """
    if not _claim_forum_posted_event(post_id):
        logger.info("E6 事件已上报，跳过重复上报: post_id=%s action=%s", post_id, action)
        return False

    payload = {"post_id": post_id, "action": action}
    try:
        return await record_user_action(
            db, user_id, TRIGGER_FORUM_POSTED, session=payload
        )
    except Exception as e:  # noqa: BLE001 —— 关闭 Outbox 时事件失败不影响主流程
        _release_forum_posted_event(post_id)
        if outbox_mode_enabled():
            raise
        logger.warning(f"发帖成就判定失败: {e}")
        return False

def _user_brief(user: Optional[SysUser], fallback_id: Optional[int] = None) -> Dict[str, Any]:
    """用户公开摘要：昵称回退 username，并带出头像框/签名。"""
    if not user:
        return {
            "id": fallback_id,
            "nickname": "匿名",
            "avatar": "",
            "avatarFrame": None,
            "signature": None,
            "userType": "student",
        }
    return {
        "id": user.user_id,
        "nickname": user.nickname or user.username,
        "avatar": user.avatar or "",
        "avatarFrame": user.avatar_frame,
        "signature": user.signature,
        "userType": user.user_type,
        "className": user.class_name,
        "school": user.school,
        "department": user.department,
    }


def _serialize_post(
    post: ForumPost,
    user: Optional[SysUser] = None,
    liked: bool = False,
    content_full: bool = False,
    reactions: Optional[Dict[str, int]] = None,
    my_reaction: Optional[str] = None,
    favorite_count: int = 0,
    favorited: bool = False,
) -> Dict[str, Any]:
    """序列化帖子为响应字典"""
    return {
        "id": post.post_id,
        "title": post.title,
        "content": post.content if content_full else (
            (post.content[:200] + "...") if (post.content or "") and len(post.content) > 200 else post.content
        ),
        "shareType": post.share_type,
        "tags": post.tags.split(",") if post.tags else [],
        "attachments": post.attachments or [],
        "isTop": bool(post.is_top),
        # 置顶到期时间（2026-11-10）：NULL = 永久
        "pinUntil": post.pin_until.isoformat() if getattr(post, "pin_until", None) else None,
        "isEssence": bool(post.is_essence),
        "isLocked": bool(post.is_locked),
        "titleColor": post.title_color or "default",
        "questionId": post.question_id,
        "feedbackId": post.feedback_id,
        "lastActivityTime": post.last_activity_time.isoformat() if post.last_activity_time else None,
        "likeCount": post.like_count or 0,
        "commentCount": post.comment_count or 0,
        "viewCount": post.view_count or 0,
        "createTime": post.create_time.isoformat() if post.create_time else None,
        "updateTime": post.update_time.isoformat() if post.update_time else None,
        "userId": post.user_id,
        "liked": liked or my_reaction is not None,
        "myReaction": my_reaction,
        "reactions": reactions or {},
        # === P3：收藏（五角星）与可见范围 ===
        "favoriteCount": favorite_count or 0,
        "favorited": bool(favorited),
        "visibility": post.visibility or "ALL",
        "visibleClasses": post.visible_classes or [],
        # 正文格式（2026-11-03）：前端据此决定走纯文本渲染还是消毒后的 HTML 渲染
        "contentFormat": getattr(post, "content_format", None) or "TEXT",
        # AI 标题标记（2026-11-03 第 3 轮）：前端据此在标题前加「AI生成」
        "aiTitle": bool(getattr(post, "ai_title", 0)),
        # 发帖人是否允许 AI 总结标题（2026-11-04 v4），便于管理端统计
        "aiTitleEnabled": bool(getattr(post, "ai_title_enabled", 1)),
        "user": _user_brief(user, post.user_id),
    }


async def _generate_title_in_background(post_id: int, content: str, content_format: str) -> None:
    """后台为无标题帖生成 AI 标题（2026-11-03 第 3 轮）。

    约定：
    - **必须用独立 Session**：请求级 db 在响应返回后就关闭了，复用会拿到已关闭的会话；
    - 写库前再校验一次标题仍为空，避免用户在这几秒内手动填了标题被覆盖；
    - 任何失败只记日志，不抛出（后台任务抛错不会影响已返回的响应，但会污染日志）。
    """
    title = await generate_forum_title(content, content_format or "TEXT")
    if not title:
        return

    db = SessionLocal()
    try:
        post = db.query(ForumPost).filter(ForumPost.post_id == post_id).first()
        if not post:
            return
        if not needs_ai_title(post.title, post.content):
            logger.info("AI 标题跳过：帖子 %s 已有标题", post_id)
            return
        post.title = title
        post.ai_title = 1
        db.commit()
        logger.info("AI 标题已写入：帖子 %s -> %s", post_id, title)
    except Exception as exc:  # noqa: BLE001 - 后台任务不能因单条失败中断
        logger.warning("AI 标题写库失败：帖子 %s: %s", post_id, exc)
        db.rollback()
    finally:
        db.close()


def _apply_visibility_filter(query, current_user: Optional[SysUser]):
    """按可见范围过滤帖子（唯一事实来源，列表/详情/我的收藏都必须走这里）。

    - 教师 / 管理员：不过滤
    - 游客：只能看 ALL
    - 学生：ALL，或 CLASSES 且本人 class_name 在 visible_classes 里
    - 学生没填班级：按 ALL 处理（否则他自己的帖子会谁都看不到）
    """
    if current_user is not None and current_user.user_type in ("teacher", "admin"):
        return query
    if current_user is None:
        return query.filter(
            or_(ForumPost.visibility == "ALL", ForumPost.visibility.is_(None))
        )

    cls = (current_user.class_name or "").strip()
    if not cls:
        return query.filter(
            or_(ForumPost.visibility == "ALL", ForumPost.visibility.is_(None))
        )

    # SQLite 下 JSON 列以文本存储。注意 json.dumps 默认 ensure_ascii=True，
    # 中文班级名会存成 "\u4e00\u73ed" 这种转义形式，因此两种编码都要匹配。
    raw_pattern = f'%"{cls}"%'
    ascii_pattern = "%" + json.dumps(cls, ensure_ascii=True)[1:-1] + "%"
    classes_text = func.cast(ForumPost.visible_classes, String)
    return query.filter(
        or_(
            ForumPost.visibility == "ALL",
            ForumPost.visibility.is_(None),
            and_(
                ForumPost.visibility == "CLASSES",
                ForumPost.visible_classes.isnot(None),
                or_(
                    classes_text.like(raw_pattern),
                    classes_text.like(ascii_pattern),
                ),
            ),
        )
    )


def _load_favorite_stats(db: Session, post_ids: List[int], user_id: Optional[int] = None):
    """批量取收藏数 + 当前用户是否收藏（避免 N+1）。"""
    if not post_ids:
        return {}, set()

    count_rows = (
        db.query(ForumFavorite.post_id, func.count(ForumFavorite.favorite_id))
        .filter(ForumFavorite.post_id.in_(post_ids))
        .group_by(ForumFavorite.post_id)
        .all()
    )
    counts = {post_id: int(cnt or 0) for post_id, cnt in count_rows}

    mine = set()
    if user_id:
        mine_rows = (
            db.query(ForumFavorite.post_id)
            .filter(
                ForumFavorite.post_id.in_(post_ids),
                ForumFavorite.user_id == user_id,
            )
            .all()
        )
        mine = {row[0] for row in mine_rows}
    return counts, mine


def _comment_favorite_stats(db: Session, comment_ids: List[int], user_id: Optional[int] = None):
    """批量取评论收藏数 + 当前用户是否收藏（避免 N+1）。"""
    if not comment_ids:
        return {}, set()
    rows = (
        db.query(ForumCommentFavorite.comment_id, func.count(ForumCommentFavorite.favorite_id))
        .filter(ForumCommentFavorite.comment_id.in_(comment_ids))
        .group_by(ForumCommentFavorite.comment_id)
        .all()
    )
    counts = {cid: int(cnt or 0) for cid, cnt in rows}
    mine = set()
    if user_id:
        mine_rows = (
            db.query(ForumCommentFavorite.comment_id)
            .filter(
                ForumCommentFavorite.comment_id.in_(comment_ids),
                ForumCommentFavorite.user_id == user_id,
            )
            .all()
        )
        mine = {row[0] for row in mine_rows}
    return counts, mine


def _serialize_comment(
    comment: ForumComment,
    user: Optional[SysUser] = None,
    liked: bool = False,
    reactions: Optional[Dict[str, int]] = None,
    my_reaction: Optional[str] = None,
    reply_count: int = 0,
    favorite_count: int = 0,
    favorited: bool = False,
) -> Dict[str, Any]:
    """序列化评论为响应字典"""
    return {
        "id": comment.comment_id,
        "content": comment.content,
        "likeCount": comment.like_count or 0,
        "createTime": comment.create_time.isoformat() if comment.create_time else None,
        "parentCommentId": comment.parent_comment_id,
        "isPinned": bool(comment.is_pinned),
        "replyToUserId": comment.reply_to_user_id,
        "attachments": comment.attachments or [],
        "liked": liked or my_reaction is not None,
        "favorited": favorited,
        "favoriteCount": favorite_count,
        "myReaction": my_reaction,
        "reactions": reactions or {},
        "replyCount": reply_count or 0,
        # 正文格式（2026-11-03）
        "contentFormat": getattr(comment, "content_format", None) or "TEXT",
        "user": _user_brief(user, comment.user_id),
    }


def _load_reaction_stats(
    db: Session,
    target_ids: List[int],
    *,
    is_comment: bool = False,
    user_id: Optional[int] = None,
):
    """批量聚合表情反应，返回 (按目标的计数, 当前用户对每个目标的选择)。"""
    if not target_ids:
        return {}, {}

    field = ForumLike.comment_id if is_comment else ForumLike.post_id
    rows = db.query(
        field, ForumLike.reaction_code, func.count(ForumLike.like_id)
    ).filter(field.in_(target_ids)).group_by(field, ForumLike.reaction_code).all()

    counts: Dict[int, Dict[str, int]] = {}
    for target_id, code, total in rows:
        counts.setdefault(target_id, {})[code or "like"] = total

    mine: Dict[int, str] = {}
    if user_id is not None:
        mine_rows = db.query(field, ForumLike.reaction_code).filter(
            field.in_(target_ids),
            ForumLike.user_id == user_id,
        ).all()
        for target_id, code in mine_rows:
            mine[target_id] = code or "like"
    return counts, mine


def _log_violation(
    db: Session,
    user_id: int,
    request: Request,
    filter_result: Dict,
    action: str,
    content_snippet: str
) -> None:
    """记录敏感词违规审计日志(只存前 100 字,保护隐私)"""
    try:
        log = SysOperationLog(
            user_id=user_id,
            user_name="",
            operation_type="敏感词拦截",
            module_name="论坛",
            operation_desc=f"敏感词触发 等级={filter_result.get('level')} 动作={action} 命中词={','.join(filter_result.get('words', []))}",
            request_method=request.method if request else "POST",
            request_url=str(request.url) if request else "",
            request_params=content_snippet[:100],
            response_result=action,
            ip_address=request.client.host if request and request.client else "",
            operation_time=datetime.now(),
        )
        db.add(log)
        db.commit()
    except Exception as e:
        logger.error(f"记录违规日志失败: {e}")
        db.rollback()


# ============================== 帖子接口 ==============================

@router.get("/posts", summary="获取论坛帖子列表")
async def get_forum_posts(
    share_type: Optional[str] = Query(None, description="分享类型: EXPERIENCE/RESOURCE/DISCUSSION/FEELING/QUESTION"),
    sort_by: Literal["time", "likes", "comments", "views", "favorites", "replies"] = Query(
        "time", description="排序字段：时间/点赞/评论/浏览/收藏/回复（replies 与 comments 同义）"
    ),
    order: Literal["asc", "desc"] = Query("desc", description="排序方向"),
    keyword: Optional[str] = Query(None, description="标题/正文关键词"),
    sort: Optional[Literal["new", "hot"]] = Query(None, description="快捷排序: new/hot"),
    date_from: Optional[str] = Query(None, description="起始日期 YYYY-MM-DD（含当天）"),
    date_to: Optional[str] = Query(None, description="结束日期 YYYY-MM-DD（含当天）"),
    visibility: Optional[Literal["ALL", "CLASSES"]] = Query(
        None, description="可见范围筛选：ALL=校园论坛 / CLASSES=班级论坛（不传=全部）"
    ),
    limit: int = Query(20, ge=1, le=100, description="返回数量"),
    offset: int = Query(0, ge=0, description="偏移量"),
    current_user: Optional[SysUser] = Depends(get_optional_user),
    db: Session = Depends(get_db)
):
    """
    获取论坛帖子列表(公开访问)
    - 支持按 share_type 筛选
    - 支持按时间/点赞/评论/浏览排序
    - 批量查询 user 信息(避免 N+1)
    - 返回当前用户点赞状态
    """
    query = db.query(ForumPost).filter(ForumPost.status == "NORMAL")
    # P3：可见范围（教师/管理员不过滤；学生仅本校班级或全校；游客仅全校）
    query = _apply_visibility_filter(query, current_user)

    # 校园 / 班级 论坛筛选（2026-11-03）。
    # 顺序很关键：必须放在 _apply_visibility_filter 之后 —— 前者是「谁能看」的权限边界，
    # 后者只是「看哪一类」的业务筛选。若顺序反过来，班级帖会被业务筛选绕开权限暴露。
    if visibility:
        query = query.filter(ForumPost.visibility == visibility)

    if share_type:
        query = query.filter(ForumPost.share_type == share_type)
    if keyword:
        like = f"%{keyword.strip()}%"
        query = query.filter(
            or_(ForumPost.title.like(like), ForumPost.content.like(like))
        )
    # 热门兜底用的基础查询（不含日期）
    base_query = query

    # P3：日期区间（两端都含当天）
    if date_from:
        try:
            query = query.filter(ForumPost.create_time >= datetime.strptime(date_from, "%Y-%m-%d"))
        except ValueError:
            raise ValidationError("date_from 格式应为 YYYY-MM-DD")
    if date_to:
        try:
            _end = datetime.strptime(date_to, "%Y-%m-%d") + timedelta(days=1)
        except ValueError:
            raise ValidationError("date_to 格式应为 YYYY-MM-DD")
        query = query.filter(ForumPost.create_time < _end)

    total = query.count()
    if sort == "hot":
        sort_expr = (
            ForumPost.like_count * 2 + ForumPost.comment_count * 3
        ).desc()
    elif sort == "new":
        sort_expr = ForumPost.create_time.desc()
    else:
        # 2026-11-17：热门榜排序新增「收藏量」。
        # forum_post 表没有 favorite_count 列（收藏是 forum_favorite 的一行），
        # 因此用关联子查询计数，避免 join+group_by 破坏既有分页与 total 口径。
        favorite_count_subq = (
            db.query(func.count(ForumFavorite.favorite_id))
            .filter(ForumFavorite.post_id == ForumPost.post_id)
            .correlate(ForumPost)
            .scalar_subquery()
        )
        sort_field = {
            "time": ForumPost.create_time,
            "likes": ForumPost.like_count,
            "comments": ForumPost.comment_count,
            "replies": ForumPost.comment_count,
            "views": ForumPost.view_count,
            "favorites": favorite_count_subq,
        }[sort_by]
        sort_expr = sort_field.asc() if order == "asc" else sort_field.desc()
    posts = query.order_by(
        ForumPost.is_top.desc(),
        sort_expr,
        ForumPost.create_time.desc()
    ).offset(offset).limit(limit).all()

    # 2026-11-09：热门榜在「当天/指定区间无帖」时自动回退近 7 天，任何机器一致
    if sort == "hot" and not posts and (date_from or date_to):
        week_start = datetime.now() - timedelta(days=7)
        hot_fallback = (
            base_query.filter(ForumPost.create_time >= week_start)
            .order_by(
                ForumPost.is_top.desc(),
                (ForumPost.like_count * 2 + ForumPost.comment_count * 3).desc(),
                ForumPost.create_time.desc(),
            )
            .offset(offset)
            .limit(limit)
            .all()
        )
        if hot_fallback:
            posts = hot_fallback
            total = base_query.filter(ForumPost.create_time >= week_start).count()

    if not posts:
        return {"total": total, "limit": limit, "offset": offset, "posts": []}

    # 批量查询 user 信息
    user_ids = list({p.user_id for p in posts})
    users = db.query(SysUser).filter(SysUser.user_id.in_(user_ids)).all()
    user_map = {u.user_id: u for u in users}

    # 批量聚合表情反应 + 当前用户选择
    post_ids = [p.post_id for p in posts]
    reaction_counts, my_reactions = _load_reaction_stats(
        db,
        post_ids,
        user_id=current_user.user_id if current_user else None,
    )
    # P3：批量取收藏统计（避免 N+1）
    fav_counts, my_favs = _load_favorite_stats(
        db,
        post_ids,
        user_id=current_user.user_id if current_user else None,
    )

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "posts": [
            _serialize_post(
                p,
                user_map.get(p.user_id),
                p.post_id in my_reactions,
                reactions=reaction_counts.get(p.post_id, {}),
                my_reaction=my_reactions.get(p.post_id),
                favorite_count=fav_counts.get(p.post_id, 0),
                favorited=p.post_id in my_favs,
            )
            for p in posts

        ]
    }


@router.get("/posts/{post_id}", summary="获取帖子详情")
async def get_post_detail(
    post_id: int,
    current_user: Optional[SysUser] = Depends(get_optional_user),
    db: Session = Depends(get_db)
):
    """获取帖子详情(含完整 content + 附件),并增加浏览量"""
    post = db.query(ForumPost).filter(
        ForumPost.post_id == post_id,
        ForumPost.status == "NORMAL"
    ).first()
    if not post:
        raise ResourceNotFoundError("帖子", post_id)

    # P3：可见范围校验（不可见时按不存在处理，避免泄露"存在但你看不到"）
    visible = _apply_visibility_filter(
        db.query(ForumPost).filter(
            ForumPost.post_id == post_id,
            ForumPost.status == "NORMAL",
        ),
        current_user,
    ).first()
    if not visible:
        raise ResourceNotFoundError("帖子", post_id)

    # 浏览量 +1(原子操作,即使失败也不影响读取)
    try:
        post.view_count = (post.view_count or 0) + 1
        db.commit()
        db.refresh(post)
    except Exception as e:
        logger.warning(f"浏览量更新失败: {e}")
        db.rollback()

    user = db.query(SysUser).filter(SysUser.user_id == post.user_id).first()
    reaction_counts, my_reactions = _load_reaction_stats(
        db,
        [post_id],
        user_id=current_user.user_id if current_user else None,
    )
    fav_counts, my_favs = _load_favorite_stats(
        db,
        [post_id],
        user_id=current_user.user_id if current_user else None,
    )

    return _serialize_post(
        post,
        user,
        liked=post_id in my_reactions,
        content_full=True,
        reactions=reaction_counts.get(post_id, {}),
        my_reaction=my_reactions.get(post_id),
        favorite_count=fav_counts.get(post_id, 0),
        favorited=post_id in my_favs,
    )


@router.post("/posts", summary="发布新帖")
async def create_post(
    request: Request,
    background_tasks: BackgroundTasks,
    title: str = Form("", max_length=200),  # 2026-10-31：允许空标题（附件/正文至少一项即可）
    content: str = Form("", max_length=10000),  # 2026-10-31：允许空正文
    share_type: str = Form("EXPERIENCE"),
    tags: Optional[str] = Form(None),
    attachments: Optional[str] = Form(None, description="附件列表 JSON 字符串"),
    title_color: str = Form("default", description="标题颜色 token"),
    question_id: Optional[int] = Form(None, description="关联题目ID"),
    visibility: Optional[str] = Form(None, description="可见范围: ALL 全校 | CLASSES 本班/指定班级"),
    visible_classes: Optional[str] = Form(None, description="班级名 JSON 数组，visibility=CLASSES 时生效"),
    content_format: str = Form("TEXT", description="正文格式：TEXT 纯文本 / HTML 富文本（落库前消毒）"),
    # 用 str 解析而不是 bool：实测这版 FastAPI 对「缺省的 bool Form 字段」
    # 会统一喂 False（连 Form(True) 的默认值都不生效，隔离实验已验证），
    # 这会把「老客户端没传该字段」误判成「用户明确关闭 AI」。
    ai_title_enabled: str = Form("true", description="是否允许 AI 总结标题（缺省=允许）"),
    title_from_ai: str = Form("false", description="标题是否原样来自模型建议（缺省=否）"),
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    发布新帖
    - 必须登录
    - 关键词过滤:blocked 直接拒绝,masked 自动屏蔽后发布
    - 支持附件(attachments 为 JSON 字符串)
    """
    title = (title or "").strip()
    content = (content or "").strip()
    # 布尔字段按字符串解析后再判定（原因见签名处注释）
    ai_allowed = str(ai_title_enabled).strip().lower() not in ("false", "0", "no", "off")
    title_is_ai = str(title_from_ai).strip().lower() in ("true", "1", "yes", "on")
    # 富文本（2026-11-03）：HTML 正文必须先过信任边界再参与后续校验/落库。
    # 顺序很重要：先消毒 → 再判空 → 再敏感词过滤，避免把未消毒的标记写进库或写进审计日志。
    content_format = "HTML" if (content_format or "").upper() == "HTML" else "TEXT"
    if content_format == "HTML" and content:
        content = sanitize_rich_text(content, allow_inline_style=True).strip()
        # 只剩空标签（如 <p><br></p>）时视为空正文
        if not re.sub(r"<[^>]+>|&nbsp;|\s", "", content):
            content = ""
    # 2026-10-31：标题 / 正文 / 附件 至少满足一项即可发布
    _has_att = bool(attachments and attachments.strip() not in ("", "[]", "null"))
    if not title and not content and not _has_att:
        raise ValidationError("标题、正文、附件至少填写一项")

    if not title:
        title = "(无标题)"

    # 1. 关键词过滤(关键词工程核心) + 知识库判定（落 cg_judgment/cg_task）
    filter_result = guard_text(
        db,
        f"{title} {content}",
        scene="forum_post",
        user_id=current_user.user_id,
    )

    if filter_result["level"] == SensitiveLevel.BLOCKED:
        # 记录审计日志
        _log_violation(db, current_user.user_id, request, filter_result, "rejected", f"{title} {content}")
        raise BusinessLogicError(
            message=f"内容包含违规词: {','.join(filter_result['words'])}, 请修改后发布",
            code="SENSITIVE_CONTENT_BLOCKED"
        )

    # masked / reviewed 级别:标题与正文分别打码后发布（命中即打码，review 也落打码文本）
    final_title = title
    final_content = content
    if filter_result["level"] in (SensitiveLevel.MASKED, SensitiveLevel.REVIEWED):
        final_title = guard_text(db, title, scene="forum_post", persist=False).get("masked_text") or title
        final_content = guard_text(db, content, scene="forum_post", persist=False).get("masked_text") or content

    if filter_result["level"] == SensitiveLevel.MASKED:
        _log_violation(db, current_user.user_id, request, filter_result, "masked", f"{title} {content}")
    # reviewed 级别:已打码发布，同时保留人工复核记录
    if filter_result["level"] == SensitiveLevel.REVIEWED:
        _log_violation(db, current_user.user_id, request, filter_result, "reviewed", f"{title} {content}")

    # 2. 解析附件
    parsed_attachments = None
    if attachments:
        try:
            parsed_attachments = json.loads(attachments)
            if not isinstance(parsed_attachments, list):
                raise ValueError("attachments 必须是数组")
        except (json.JSONDecodeError, ValueError) as e:
            raise ValidationError(f"附件格式错误: {e}")

    # 3. 可见范围（P3，决策：学生默认本班、可改全校；教师/管理员默认全校；不设上限）
    is_staff = current_user.user_type in ("teacher", "admin")
    classes = None
    if visible_classes:
        try:
            classes = json.loads(visible_classes)
            if not isinstance(classes, list):
                raise ValueError("visible_classes 必须是数组")
            classes = [str(c).strip() for c in classes if str(c).strip()]
        except (json.JSONDecodeError, ValueError) as e:
            raise ValidationError(f"可见班级格式错误: {e}")

    if visibility not in ("ALL", "CLASSES"):
        visibility = "ALL" if is_staff else "CLASSES"
    if visibility == "CLASSES":
        if not classes:
            own_class = (current_user.class_name or "").strip()
            classes = [own_class] if own_class else []
        if not classes:
            # 没有可指定的班级 → 退回全校，避免帖子谁都看不到
            visibility = "ALL"
    if visibility != "CLASSES":
        classes = None

    # 4. 创建帖子
    if title_color not in TITLE_COLORS:
        title_color = "default"
    post = ForumPost(
        user_id=current_user.user_id,
        title=final_title.strip(),
        content=final_content,
        content_format=content_format,
        share_type=share_type if share_type in ("EXPERIENCE", "RESOURCE", "DISCUSSION", "FEELING", "QUESTION") else "EXPERIENCE",
        tags=tags,
        attachments=parsed_attachments,
        title_color=title_color,
        question_id=question_id,
        last_activity_time=datetime.now(),
        status="NORMAL",
        visibility=visibility,
        visible_classes=classes,
        # v4（2026-11-04）：记录发帖人的 AI 标题选择；标题若原样来自模型建议则标记 AI 生成。
        # title_from_ai 只在「标题由模型产出且用户没改过」时为真，手改过的标题不冒充 AI 产物。
        ai_title_enabled=1 if ai_allowed else 0,
        ai_title=1 if (title_is_ai and final_title.strip()) else 0,
    )
    db.add(post)
    # F2b：先 flush 拿 post_id，事件与帖子同一事务提交。
    db.flush()
    if filter_result.get("judgment_id"):
        content_guard_judgments.bind_source(db, filter_result["judgment_id"], post.post_id)

    logger.info(f"用户 {current_user.user_id} 发布帖子 {post.post_id}")

    # 触发社交成就（按 post id 幂等，只会成功上报一次）
    await _publish_forum_posted(
        db, current_user.user_id, post.post_id, action="created"
    )
    from ....foundation.document_events import emit_forum_content
    emit_forum_content(db, post.post_id, producer="community.forum.create")
    db.commit()
    db.refresh(post)

    # AI 标题（2026-11-03 第 3 轮）：标题为空且有正文时，放到后台生成，不阻塞发帖。
    # 为什么用 BackgroundTasks 而不是同步：模型调用通常 2–5s，同步会让「发布」按钮明显卡顿。
    # 2026-11-04 v4：发帖人可以在弹窗里**关闭**该能力（ai_title_enabled=False）——
    # 关闭后一律不投递后台任务，按原样落库，这是「用户不想让 AI 插手」的唯一出口。
    if ai_allowed and needs_ai_title(post.title, post.content):
        background_tasks.add_task(
            _generate_title_in_background,
            post.post_id,
            post.content,
            post.content_format or "TEXT",
        )

    # 4. 返回完整数据(前端 unshift 到列表头)
    return _serialize_post(post, current_user, liked=False, content_full=True)


@router.delete("/posts/{post_id}", summary="删除帖子")
async def delete_post(
    post_id: int,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    删除帖子(软删除)
    - 本人可删自己的帖子
    - 管理员(role_level >= 2)可删任何帖子
    """
    post = db.query(ForumPost).filter(ForumPost.post_id == post_id).first()
    if not post:
        raise ResourceNotFoundError("帖子", post_id)

    # 权限校验:本人或管理员
    is_owner = post.user_id == current_user.user_id
    is_admin = current_user.role_level >= 2
    if not is_owner and not is_admin:
        raise BusinessLogicError("无权删除他人帖子", code="PERMISSION_DENIED")

    # 软删除进回收站（2026-11-07）：保留 30 天，超期由定时任务彻底删除
    post.status = "DELETED"
    post.deleted_by = current_user.user_id
    post.deleted_reason = "作者删除" if is_owner else "管理员删除"
    post.deleted_at = datetime.now()
    from ....foundation.document_events import emit_forum_content
    emit_forum_content(db, post_id, producer="community.forum.delete")
    db.commit()

    logger.info(f"用户 {current_user.user_id} 删除帖子 {post_id} (is_admin={is_admin})")
    return {"success": True, "message": "删除成功"}


@router.post("/posts/{post_id}/like", summary="帖子点赞切换")
async def toggle_post_like(
    post_id: int,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    帖子点赞切换(已赞则取消,未赞则点赞)
    - 利用 forum_like 表唯一约束 uk_post_user_like 防止重复点赞
    """
    post = db.query(ForumPost).filter(
        ForumPost.post_id == post_id,
        ForumPost.status == "NORMAL"
    ).first()
    if not post:
        raise ResourceNotFoundError("帖子", post_id)

    existing = db.query(ForumLike).filter(
        ForumLike.post_id == post_id,
        ForumLike.user_id == current_user.user_id
    ).first()

    if existing:
        # 已赞 → 取消
        db.delete(existing)
        post.like_count = max(0, (post.like_count or 0) - 1)
        liked = False
    else:
        # 未赞 → 点赞
        db.add(ForumLike(
            post_id=post_id,
            user_id=current_user.user_id,
            reaction_code="like",
        ))
        post.like_count = (post.like_count or 0) + 1
        liked = True

    db.commit()

    # 点赞不是创建行为，不上报 E6 事件（P2-28）

    counts, mine = _load_reaction_stats(
        db, [post_id], user_id=current_user.user_id
    )
    return {
        "liked": liked,
        "likeCount": post.like_count,
        "myReaction": mine.get(post_id),
        "reactions": counts.get(post_id, {}),
    }


# ============================== 收藏 / 我的喜欢（P3） ==============================

@router.post("/posts/{post_id}/favorite", summary="收藏/取消收藏（五角星）")
async def toggle_post_favorite(
    post_id: int,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """收藏切换（幂等）：已收藏则取消，未收藏则收藏。

    与 /api/collection（题目/新闻收藏）互不相干；本接口只服务论坛帖子。
    同步维护 forum_post.collect_count 作为展示计数。
    """
    post = db.query(ForumPost).filter(
        ForumPost.post_id == post_id,
        ForumPost.status == "NORMAL",
    ).first()
    if not post:
        raise ResourceNotFoundError("帖子", post_id)

    existing = db.query(ForumFavorite).filter(
        ForumFavorite.post_id == post_id,
        ForumFavorite.user_id == current_user.user_id,
    ).first()

    if existing:
        db.delete(existing)
        post.collect_count = max(0, (post.collect_count or 0) - 1)
        favorited = False
    else:
        db.add(ForumFavorite(post_id=post_id, user_id=current_user.user_id))
        post.collect_count = (post.collect_count or 0) + 1
        favorited = True

    db.commit()
    db.refresh(post)

    counts, _ = _load_favorite_stats(db, [post_id])
    return {
        "favorited": favorited,
        "favoriteCount": counts.get(post_id, post.collect_count or 0),
    }


@router.get("/my-interactions", summary="我的收藏/喜欢（帖子+评论混排）")
async def my_interactions(
    kind: Literal["favorites", "likes"],
    limit: int = Query(30, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """统一返回帖子与评论两种收藏/点赞；评论项带所属帖子 ID 与标题。"""
    items: List[Dict[str, Any]] = []
    if kind == "favorites":
        post_rows = (
            db.query(ForumFavorite, ForumPost)
            .join(ForumPost, ForumPost.post_id == ForumFavorite.post_id)
            .filter(ForumFavorite.user_id == current_user.user_id, ForumPost.status == "NORMAL")
            .all()
        )
        comment_rows = (
            db.query(ForumCommentFavorite, ForumComment, ForumPost)
            .join(ForumComment, ForumComment.comment_id == ForumCommentFavorite.comment_id)
            .join(ForumPost, ForumPost.post_id == ForumComment.post_id)
            .filter(
                ForumCommentFavorite.user_id == current_user.user_id,
                ForumComment.status == 1,
                ForumPost.status == "NORMAL",
            )
            .all()
        )
    else:
        post_rows = (
            db.query(ForumLike, ForumPost)
            .join(ForumPost, ForumPost.post_id == ForumLike.post_id)
            .filter(
                ForumLike.user_id == current_user.user_id,
                ForumLike.post_id.isnot(None),
                ForumLike.reaction_code == "like",
                ForumPost.status == "NORMAL",
            )
            .all()
        )
        comment_rows = (
            db.query(ForumLike, ForumComment, ForumPost)
            .join(ForumComment, ForumComment.comment_id == ForumLike.comment_id)
            .join(ForumPost, ForumPost.post_id == ForumComment.post_id)
            .filter(
                ForumLike.user_id == current_user.user_id,
                ForumLike.comment_id.isnot(None),
                ForumLike.reaction_code == "like",
                ForumComment.status == 1,
                ForumPost.status == "NORMAL",
            )
            .all()
        )

    post_ids = [post.post_id for _, post in post_rows]
    fav_counts, my_favs = _load_favorite_stats(db, post_ids, user_id=current_user.user_id)
    react_counts, my_react = _load_reaction_stats(db, post_ids, user_id=current_user.user_id)
    post_user_ids = {post.user_id for _, post in post_rows}
    post_users = db.query(SysUser).filter(SysUser.user_id.in_(post_user_ids)).all() if post_user_ids else []
    post_user_map = {u.user_id: u for u in post_users}
    for fav, post in post_rows:
        items.append({
            "type": "post",
            "time": fav.create_time.isoformat() if fav.create_time else None,
            "post": _serialize_post(
                post,
                post_user_map.get(post.user_id),
                post.post_id in my_react,
                reactions=react_counts.get(post.post_id, {}),
                my_reaction=my_react.get(post.post_id),
                favorite_count=fav_counts.get(post.post_id, 0),
                favorited=post.post_id in my_favs,
            ),
        })

    comment_ids = [c.comment_id for _, c, _ in comment_rows]
    cfav_counts, _ = _comment_favorite_stats(db, comment_ids)
    comment_user_ids = {c.user_id for _, c, _ in comment_rows}
    comment_users = db.query(SysUser).filter(SysUser.user_id.in_(comment_user_ids)).all() if comment_user_ids else []
    comment_user_map = {u.user_id: u for u in comment_users}
    for fav, comment, post in comment_rows:
        items.append({
            "type": "comment",
            "time": fav.create_time.isoformat() if fav.create_time else None,
            "postId": post.post_id,
            "postTitle": post.title,
            "comment": {
                "id": comment.comment_id,
                "content": comment.content,
                "contentFormat": getattr(comment, "content_format", None) or "TEXT",
                "createTime": comment.create_time.isoformat() if comment.create_time else None,
                "likeCount": comment.like_count or 0,
                "favoriteCount": cfav_counts.get(comment.comment_id, 0),
                "user": _user_brief(comment_user_map.get(comment.user_id), comment.user_id),
            },
        })

    items.sort(key=lambda x: x.get("time") or "", reverse=True)
    total = len(items)
    return {"total": total, "limit": limit, "offset": offset, "items": items[offset:offset + limit]}


@router.get("/my-favorites", summary="我的收藏（五角星）")
async def get_my_favorites(
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0),
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """只返回本人收藏且仍正常的帖子；不可见范围同样生效（单一事实来源）。"""
    base = (
        db.query(ForumPost)
        .join(ForumFavorite, ForumFavorite.post_id == ForumPost.post_id)
        .filter(
            ForumFavorite.user_id == current_user.user_id,
            ForumPost.status == "NORMAL",
        )
    )
    base = _apply_visibility_filter(base, current_user)
    total = base.count()
    posts = (
        base.order_by(ForumFavorite.create_time.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    post_ids = [p.post_id for p in posts]
    user_map = {}
    if post_ids:
        users = db.query(SysUser).filter(SysUser.user_id.in_({p.user_id for p in posts})).all()
        user_map = {u.user_id: u for u in users}
    fav_counts, my_favs = _load_favorite_stats(
        db, post_ids, user_id=current_user.user_id
    )
    reaction_counts, my_reactions = _load_reaction_stats(
        db, post_ids, user_id=current_user.user_id
    )

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "posts": [
            _serialize_post(
                p,
                user_map.get(p.user_id),
                p.post_id in my_reactions,
                reactions=reaction_counts.get(p.post_id, {}),
                my_reaction=my_reactions.get(p.post_id),
                favorite_count=fav_counts.get(p.post_id, 0),
                favorited=p.post_id in my_favs,
            )
            for p in posts
        ],
    }


@router.get("/my-likes", summary="我的喜欢（爱心）")
async def get_my_likes(
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0),
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """基于 forum_like.reaction_code='like'，只返回本人点过爱心的帖子。"""
    base = (
        db.query(ForumPost)
        .join(ForumLike, ForumLike.post_id == ForumPost.post_id)
        .filter(
            ForumLike.user_id == current_user.user_id,
            ForumLike.reaction_code == "like",
            ForumPost.status == "NORMAL",
        )
    )
    base = _apply_visibility_filter(base, current_user)
    total = base.count()
    posts = (
        base.order_by(ForumLike.create_time.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    post_ids = [p.post_id for p in posts]
    user_map = {}
    if post_ids:
        users = db.query(SysUser).filter(SysUser.user_id.in_({p.user_id for p in posts})).all()
        user_map = {u.user_id: u for u in users}
    fav_counts, my_favs = _load_favorite_stats(
        db, post_ids, user_id=current_user.user_id
    )
    reaction_counts, my_reactions = _load_reaction_stats(
        db, post_ids, user_id=current_user.user_id
    )

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "posts": [
            _serialize_post(
                p,
                user_map.get(p.user_id),
                p.post_id in my_reactions,
                reactions=reaction_counts.get(p.post_id, {}),
                my_reaction=my_reactions.get(p.post_id),
                favorite_count=fav_counts.get(p.post_id, 0),
                favorited=p.post_id in my_favs,
            )
            for p in posts
        ],
    }


# ============================== 评论接口 ==============================

@router.get("/posts/{post_id}/comments", summary="获取帖子评论列表")
async def get_post_comments(
    post_id: int,
    sort_by: Literal["time", "likes", "replies"] = Query("time", description="排序字段"),
    order: Literal["asc", "desc"] = Query("desc", description="排序方向（默认最新在前）"),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: Optional[SysUser] = Depends(get_optional_user),
    db: Session = Depends(get_db)
):
    """获取帖子评论列表(分页,仅返回 status=1 的评论,支持时间/点赞/回复数排序)"""
    post = db.query(ForumPost).filter(ForumPost.post_id == post_id).first()
    if not post:
        raise ResourceNotFoundError("帖子", post_id)

    child = aliased(ForumComment)
    reply_count_subq = (
        db.query(func.count(child.comment_id))
        .filter(
            child.parent_comment_id == ForumComment.comment_id,
            child.status == 1,
        )
        .correlate(ForumComment)
        .scalar_subquery()
    )

    base_query = db.query(ForumComment).filter(
        ForumComment.post_id == post_id,
        ForumComment.status == 1
    )
    total = base_query.count()

    sort_field = {
        "time": ForumComment.create_time,
        "likes": ForumComment.like_count,
        "replies": reply_count_subq,
    }[sort_by]
    sort_expr = sort_field.asc() if order == "asc" else sort_field.desc()

    rows = (
        db.query(ForumComment, reply_count_subq.label("reply_count"))
        .filter(
            ForumComment.post_id == post_id,
            ForumComment.status == 1,
        )
        .order_by(
            ForumComment.is_pinned.desc(),
            sort_expr,
            ForumComment.create_time.desc(),
        )
        .offset(offset)
        .limit(limit)
        .all()
    )
    comments = [row[0] for row in rows]
    reply_counts = {row[0].comment_id: int(row[1] or 0) for row in rows}

    if not comments:
        return {"total": total, "limit": limit, "offset": offset, "comments": []}

    # 批量查询 user 信息
    user_ids = list({c.user_id for c in comments})
    users = db.query(SysUser).filter(SysUser.user_id.in_(user_ids)).all()
    user_map = {u.user_id: u for u in users}

    # 批量聚合评论表情反应 + 当前用户选择
    comment_ids = [c.comment_id for c in comments]
    reaction_counts, my_reactions = _load_reaction_stats(
        db,
        comment_ids,
        is_comment=True,
        user_id=current_user.user_id if current_user else None,
    )
    favorite_counts, my_favorites = _comment_favorite_stats(
        db, comment_ids, user_id=current_user.user_id if current_user else None
    )

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "comments": [
            _serialize_comment(
                c,
                user_map.get(c.user_id),
                c.comment_id in my_reactions,
                reactions=reaction_counts.get(c.comment_id, {}),
                my_reaction=my_reactions.get(c.comment_id),
                reply_count=reply_counts.get(c.comment_id, 0),
                favorite_count=favorite_counts.get(c.comment_id, 0),
                favorited=c.comment_id in my_favorites,
            )
            for c in comments
        ]
    }


@router.post("/posts/{post_id}/comments", summary="发表评论")
async def create_comment(
    post_id: int,
    request: Request,
    content: str = Form(..., max_length=2000),
    parent_comment_id: Optional[int] = Form(None),
    reply_to_user_id: Optional[int] = Form(None),
    attachments: Optional[str] = Form(None, description="评论图片 JSON 字符串"),
    content_format: str = Form("TEXT", description="正文格式：TEXT 纯文本 / HTML 富文本（落库前消毒）"),
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    发表评论
    - 必须登录
    - 关键词过滤(同发帖逻辑)
    - 支持楼中楼回复(parent_comment_id)
    """
    content = (content or "").strip()
    # 富文本评论（2026-11-03）：与发帖同一套信任边界，先消毒再判空
    content_format = "HTML" if (content_format or "").upper() == "HTML" else "TEXT"
    if content_format == "HTML" and content:
        content = sanitize_rich_text(content, allow_inline_style=True).strip()
        if not re.sub(r"<[^>]+>|&nbsp;|\s", "", content):
            content = ""
    if not content:
        raise ValidationError("评论内容不能为空")

    post = db.query(ForumPost).filter(
        ForumPost.post_id == post_id,
        ForumPost.status == "NORMAL"
    ).first()
    if not post:
        raise ResourceNotFoundError("帖子", post_id)
    if post.is_locked:
        raise BusinessLogicError("该帖子已关闭评论")

    # 校验父评论是否存在且属于同一帖子
    if parent_comment_id:
        parent = db.query(ForumComment).filter(
            ForumComment.comment_id == parent_comment_id,
            ForumComment.post_id == post_id
        ).first()
        if not parent:
            raise ValidationError("父评论不存在或不属于该帖子")
        if not reply_to_user_id:
            reply_to_user_id = parent.user_id

    # 关键词过滤 + 知识库判定
    filter_result = guard_text(
        db,
        content,
        scene="forum_comment",
        source_id=post_id,
        user_id=current_user.user_id,
    )
    if filter_result["level"] == SensitiveLevel.BLOCKED:
        _log_violation(db, current_user.user_id, request, filter_result, "rejected", content)
        raise BusinessLogicError(
            message=f"评论包含违规词: {','.join(filter_result['words'])}, 请修改后发布",
            code="SENSITIVE_CONTENT_BLOCKED"
        )

    final_content = content
    if filter_result["level"] in (SensitiveLevel.MASKED, SensitiveLevel.REVIEWED):
        # 命中即打码：review 级也落打码文本，人工任务照常保留
        final_content = filter_result.get("masked_text") or content
    if filter_result["level"] == SensitiveLevel.MASKED:
        _log_violation(db, current_user.user_id, request, filter_result, "masked", content)
    elif filter_result["level"] == SensitiveLevel.REVIEWED:
        _log_violation(db, current_user.user_id, request, filter_result, "reviewed", content)

    parsed_attachments = None
    if attachments:
        try:
            parsed_attachments = json.loads(attachments)
            if not isinstance(parsed_attachments, list):
                raise ValueError("attachments 必须是数组")
        except (json.JSONDecodeError, ValueError) as exc:
            raise ValidationError(f"评论图片格式错误: {exc}")

    # 创建评论
    comment = ForumComment(
        post_id=post_id,
        user_id=current_user.user_id,
        parent_comment_id=parent_comment_id,
        reply_to_user_id=reply_to_user_id,
        attachments=parsed_attachments,
        content=final_content,
        content_format=content_format,
        status=1,
    )
    db.add(comment)

    # 帖子评论数 +1，并刷新最后活跃时间
    post.comment_count = (post.comment_count or 0) + 1
    post.last_activity_time = datetime.now()

    # F2b：评论与帖子计数、事件同一事务提交（先 flush 拿 comment_id）。
    db.flush()
    if filter_result.get("judgment_id"):
        content_guard_judgments.bind_source(db, filter_result["judgment_id"], comment.comment_id)

    # 回帖同样走 forum.posted；同一帖子只在首次创建时上报一次（P2-28）
    await _publish_forum_posted(
        db, current_user.user_id, post_id, action="commented"
    )
    from ....foundation.document_events import emit_forum_content
    emit_forum_content(db, post_id, producer="community.forum.comment")
    db.commit()
    db.refresh(comment)

    return _serialize_comment(comment, current_user, liked=False)


@router.post("/comments/{comment_id}/like", summary="评论点赞切换")
async def toggle_comment_like(
    comment_id: int,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """评论点赞切换"""
    comment = db.query(ForumComment).filter(
        ForumComment.comment_id == comment_id,
        ForumComment.status == 1
    ).first()
    if not comment:
        raise ResourceNotFoundError("评论", comment_id)

    existing = db.query(ForumLike).filter(
        ForumLike.comment_id == comment_id,
        ForumLike.user_id == current_user.user_id
    ).first()

    if existing:
        db.delete(existing)
        comment.like_count = max(0, (comment.like_count or 0) - 1)
        liked = False
    else:
        db.add(ForumLike(
            comment_id=comment_id,
            user_id=current_user.user_id,
        ))
        comment.like_count = (comment.like_count or 0) + 1
        liked = True

    db.commit()

    # 点赞不是创建行为，不上报 E6 事件（P2-28）

    return {"liked": liked, "likeCount": comment.like_count}


@router.post("/comments/{comment_id}/favorite", summary="评论收藏切换")
async def toggle_comment_favorite(
    comment_id: int,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    comment = db.query(ForumComment).filter(
        ForumComment.comment_id == comment_id,
        ForumComment.status == 1,
    ).first()
    if not comment:
        raise ResourceNotFoundError("评论", comment_id)
    existing = (
        db.query(ForumCommentFavorite)
        .filter(
            ForumCommentFavorite.comment_id == comment_id,
            ForumCommentFavorite.user_id == current_user.user_id,
        )
        .first()
    )
    if existing:
        db.delete(existing)
        favorited = False
    else:
        db.add(ForumCommentFavorite(comment_id=comment_id, user_id=current_user.user_id))
        favorited = True
    db.commit()
    counts, _ = _comment_favorite_stats(db, [comment_id])
    return {"favorited": favorited, "favoriteCount": counts.get(comment_id, 0)}


# ============================== 表情反应 ==============================

def _apply_reaction(
    db: Session,
    user_id: int,
    code: str,
    *,
    post_id: Optional[int] = None,
    comment_id: Optional[int] = None,
) -> Dict[str, Any]:
    """设置/切换/取消表情反应。

    语义：一个用户对同一目标只能有一个反应。
    - 相同表情再次点击 → 取消
    - 不同表情 → 替换，不改变总数
    """
    if code not in REACTION_CODES:
        raise ValidationError(f"不支持的表情: {code}")

    if comment_id is not None:
        target = db.query(ForumComment).filter(
            ForumComment.comment_id == comment_id,
            ForumComment.status == 1,
        ).first()
        if not target:
            raise ResourceNotFoundError("评论", comment_id)
        match = {"comment_id": comment_id}
        is_comment = True
    else:
        target = db.query(ForumPost).filter(
            ForumPost.post_id == post_id,
            ForumPost.status == "NORMAL",
        ).first()
        if not target:
            raise ResourceNotFoundError("帖子", post_id)
        match = {"post_id": post_id}
        is_comment = False

    existing = db.query(ForumLike).filter(
        ForumLike.user_id == user_id,
        *[getattr(ForumLike, k) == v for k, v in match.items()],
    ).first()

    my_reaction: Optional[str] = code
    if existing:
        if (existing.reaction_code or "like") == code:
            db.delete(existing)
            target.like_count = max(0, (target.like_count or 0) - 1)
            my_reaction = None
        else:
            existing.reaction_code = code
    else:
        db.add(ForumLike(user_id=user_id, reaction_code=code, **match))
        target.like_count = (target.like_count or 0) + 1

    db.commit()

    target_id = comment_id if is_comment else post_id
    counts, mine = _load_reaction_stats(
        db, [target_id], is_comment=is_comment, user_id=user_id
    )
    return {
        "myReaction": mine.get(target_id),
        "reactions": counts.get(target_id, {}),
        "reactionCount": target.like_count,
    }


@router.post("/posts/{post_id}/reactions/{reaction_code}", summary="帖子表情反应")
async def set_post_reaction(
    post_id: int,
    reaction_code: str,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return _apply_reaction(
        db, current_user.user_id, reaction_code, post_id=post_id
    )


def _clear_reaction(
    db: Session,
    user_id: int,
    *,
    post_id: Optional[int] = None,
    comment_id: Optional[int] = None,
) -> Dict[str, Any]:
    """取消当前用户对目标的任意表情反应。"""
    if comment_id is not None:
        target = db.query(ForumComment).filter(
            ForumComment.comment_id == comment_id,
            ForumComment.status == 1,
        ).first()
        if not target:
            raise ResourceNotFoundError("评论", comment_id)
        match = {"comment_id": comment_id}
        is_comment = True
    else:
        target = db.query(ForumPost).filter(
            ForumPost.post_id == post_id,
            ForumPost.status == "NORMAL",
        ).first()
        if not target:
            raise ResourceNotFoundError("帖子", post_id)
        match = {"post_id": post_id}
        is_comment = False

    existing = db.query(ForumLike).filter(
        ForumLike.user_id == user_id,
        *[getattr(ForumLike, k) == v for k, v in match.items()],
    ).first()

    if existing:
        db.delete(existing)
        target.like_count = max(0, (target.like_count or 0) - 1)
        db.commit()

    target_id = comment_id if is_comment else post_id
    counts, mine = _load_reaction_stats(
        db, [target_id], is_comment=is_comment, user_id=user_id
    )
    return {
        "myReaction": mine.get(target_id),
        "reactions": counts.get(target_id, {}),
        "reactionCount": target.like_count,
    }


@router.delete("/posts/{post_id}/reactions", summary="取消帖子表情反应")
async def clear_post_reaction(
    post_id: int,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return _clear_reaction(db, current_user.user_id, post_id=post_id)


@router.post("/comments/{comment_id}/reactions/{reaction_code}", summary="评论表情反应")
async def set_comment_reaction(
    comment_id: int,
    reaction_code: str,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return _apply_reaction(
        db, current_user.user_id, reaction_code, comment_id=comment_id
    )


@router.delete("/comments/{comment_id}/reactions", summary="取消评论表情反应")
async def clear_comment_reaction(
    comment_id: int,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return _clear_reaction(db, current_user.user_id, comment_id=comment_id)


# ============================== 表情包 ==============================

STICKER_ALLOWED_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
STICKER_MAX_SIZE = 1024 * 1024
STICKER_USER_LIMIT = 50


def _serialize_sticker(sticker: ForumSticker) -> Dict[str, Any]:
    return {
        "id": sticker.sticker_id,
        "name": sticker.name,
        "url": sticker.url,
        "category": sticker.category,
        "ownerId": sticker.user_id,
    }


@router.get("/stickers", summary="获取表情包列表")
async def list_stickers(
    current_user: Optional[SysUser] = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    """返回系统内置表情包 + 当前用户自定义表情包。"""
    query = db.query(ForumSticker).filter(ForumSticker.enabled == 1)
    if current_user:
        query = query.filter(
            or_(ForumSticker.user_id.is_(None), ForumSticker.user_id == current_user.user_id)
        )
    else:
        query = query.filter(ForumSticker.user_id.is_(None))

    stickers = query.order_by(
        ForumSticker.sort_order.asc(), ForumSticker.sticker_id.asc()
    ).all()
    return {"stickers": [_serialize_sticker(s) for s in stickers]}


@router.post("/stickers", summary="上传自定义表情包")
async def upload_sticker(
    file: UploadFile = File(...),
    name: Optional[str] = Form(None),
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """上传自定义表情包（png/jpg/gif/webp，≤1MB）。"""
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in STICKER_ALLOWED_EXT:
        raise ValidationError(f"表情包仅支持 png/jpg/gif/webp，不允许 {ext or '未知'} 格式")

    contents = await file.read()
    if len(contents) > STICKER_MAX_SIZE:
        raise ValidationError("表情包不能超过 1MB")
    if not contents:
        raise ValidationError("表情包文件为空")

    owned = db.query(func.count(ForumSticker.sticker_id)).filter(
        ForumSticker.user_id == current_user.user_id
    ).scalar() or 0
    if owned >= STICKER_USER_LIMIT:
        raise ValidationError(f"自定义表情包最多 {STICKER_USER_LIMIT} 个")

    filename = f"{uuid.uuid4().hex}{ext}"
    save_dir = os.path.join(settings.UPLOAD_DIR, "stickers")
    os.makedirs(save_dir, exist_ok=True)
    with open(os.path.join(save_dir, filename), "wb") as f:
        f.write(contents)

    sticker = ForumSticker(
        user_id=current_user.user_id,
        name=(name or "自定义表情").strip()[:50] or "自定义表情",
        url=f"/uploads/stickers/{filename}",
        category="sticker",
        sort_order=100,
    )
    db.add(sticker)
    db.commit()
    db.refresh(sticker)
    return _serialize_sticker(sticker)


@router.delete("/stickers/{sticker_id}", summary="删除自定义表情包")
async def delete_sticker(
    sticker_id: int,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    sticker = db.query(ForumSticker).filter(
        ForumSticker.sticker_id == sticker_id
    ).first()
    if not sticker:
        raise ResourceNotFoundError("表情包", sticker_id)
    if sticker.user_id != current_user.user_id:
        raise BusinessLogicError("只能删除自己上传的表情包", code="PERMISSION_DENIED")

    sticker.enabled = 0
    db.commit()
    return {"success": True, "message": "已删除"}


# ============================== 文件上传 ==============================

@router.post("/upload", summary="上传学习资料附件")
async def upload_attachment(
    file: UploadFile = File(...),
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    上传学习资料附件(Word/PDF/Excel)
    - 白名单扩展名 + MIME 校验
    - 大小限制 20MB
    - UUID 重命名 + 独立目录 uploads/forum/
    """
    # 1. 白名单校验(扩展名 + MIME / 文件头)
    ALLOWED_EXT = {
        ".doc", ".docx", ".pdf", ".xls", ".xlsx",
        ".ppt", ".pptx", ".txt", ".csv", ".md", ".zip", ".rar", ".7z",
        ".mp4", ".webm", ".mov",
    }
    VIDEO_EXT = {".mp4", ".webm", ".mov"}
    ALLOWED_MIME = {
        "application/msword",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/pdf",
        "application/vnd.ms-excel",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/vnd.ms-powerpoint",
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "text/plain",
        "text/csv",
        "text/markdown",
        "text/x-markdown",
        "application/csv",
        "application/zip",
        "application/x-zip-compressed",
        "application/vnd.rar",
        "application/x-rar-compressed",
        "application/x-7z-compressed",
        "application/octet-stream",
        "video/mp4",
        "video/webm",
        "video/quicktime",
    }
    ARCHIVE_MAGIC = {
        ".zip": (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"),
        ".rar": (b"Rar!\x1a\x07",),
        ".7z": (b"7z\xbc\xaf\x27\x1c",),
    }
    # 2026-11-01：Office / PDF / 文本 也必须校验文件头，
    # 防止把网页(index.html)当作文档上传后入库（曾出现 3081 字节 HTML 冒充 docx/pdf）。
    OOXML_MAGIC = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")
    FILE_MAGIC = {
        ".docx": OOXML_MAGIC, ".xlsx": OOXML_MAGIC, ".pptx": OOXML_MAGIC,
        ".doc": (b"\xd0\xcf\x11\xe0",), ".xls": (b"\xd0\xcf\x11\xe0",), ".ppt": (b"\xd0\xcf\x11\xe0",),
        ".pdf": (b"%PDF",),
        ".txt": (b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff"),  # txt 只挡掉明显非文本
    }

    original_name = file.filename or ""
    ext = os.path.splitext(original_name)[1].lower()

    if ext not in ALLOWED_EXT:
        raise ValidationError(f"不支持的文件格式: {ext}")

    # 2. 大小校验：普通附件 20MB，视频 200MB
    is_video = ext in VIDEO_EXT
    MAX_SIZE = 200 * 1024 * 1024 if is_video else 20 * 1024 * 1024
    contents = await file.read()
    if len(contents) > MAX_SIZE:
        raise ValidationError("视频大小不能超过 200MB" if is_video else "文件大小不能超过 20MB")

    # 文件头校验：压缩包 + Office + PDF
    magic_sigs = ARCHIVE_MAGIC.get(ext) or FILE_MAGIC.get(ext)
    if ext in (".mp4", ".mov"):
        if len(contents) < 12 or contents[4:8] != b"ftyp":
            raise ValidationError("视频文件内容与扩展名不符")
    elif ext == ".webm":
        if not contents.startswith(b"\x1a\x45\xdf\xa3"):
            raise ValidationError("视频文件内容与扩展名不符")
    elif magic_sigs and not any(contents.startswith(sig) for sig in magic_sigs):
        raise ValidationError(
            f"文件内容与扩展名不符（{ext}）——请确认上传的是真实文件，而不是网页或占位文件"
        )
    if contents.lstrip()[:1] == b"<":
        raise ValidationError("检测到 HTML 内容，已拒绝：该请求没有取到真实文件")

    if settings.MEDIA_STORE_ENABLED:
        # F3：附件字节进对象存储，URL 走稳定代理；MIME 由服务端按扩展名决定。
        try:
            asset = media_service.store_bytes(
                db,
                contents,
                kind="forum",
                original_name=original_name,
                created_by=current_user.user_id,
                max_bytes=MAX_SIZE,
            )
        except media_service.MediaTooLarge:
            raise ValidationError("视频大小不能超过 200MB" if is_video else "文件大小不能超过 20MB")
        except media_service.MediaValidationError as exc:
            raise ValidationError(str(exc))
        except media_service.ObjectStoreUnavailable:
            raise HTTPException(503, "附件存储暂不可用，请稍后重试")
        db.commit()
        logger.info(
            "用户 %s 上传附件 %s → /media/%s",
            current_user.user_id, original_name, asset.asset_id,
        )
        return {
            "name": original_name,
            "url": f"/media/{asset.asset_id}",
            "size": len(contents),
            "type": ext.lstrip(".")
        }

    # 回滚分支：保留原 uploads 写路径。
    elif file.content_type not in ALLOWED_MIME:
        raise ValidationError(f"文件 MIME 类型不合法: {file.content_type}")

    # 3. 安全存储(UUID 重命名)
    filename = f"{uuid.uuid4().hex}{ext}"
    save_dir = os.path.join(settings.UPLOAD_DIR, "forum")
    os.makedirs(save_dir, exist_ok=True)
    save_path = os.path.join(save_dir, filename)

    with open(save_path, "wb") as f:
        f.write(contents)

    logger.info(f"用户 {current_user.user_id} 上传附件 {original_name} → {filename}")

    return {
        "name": original_name,
        "url": f"/uploads/forum/{filename}",
        "size": len(contents),
        "type": ext.lstrip(".")
    }


# ============================== 用户公开信息 ==============================

@router.get("/users/{user_id}/public", summary="获取用户公开信息")
async def get_user_public(
    user_id: int,
    db: Session = Depends(get_db)
):
    """
    获取用户公开信息(点击头像调用)
    - 不含敏感信息(邮箱/手机号/身份证等)
    - 聚合查询发帖数和获赞数
    """
    user = db.query(SysUser).filter(SysUser.user_id == user_id).first()
    if not user:
        raise ResourceNotFoundError("用户", user_id)

    # 聚合查询:发帖数
    post_count = db.query(func.count(ForumPost.post_id)).filter(
        ForumPost.user_id == user_id,
        ForumPost.status == "NORMAL"
    ).scalar() or 0

    # 聚合查询:获赞数(帖子点赞 + 评论点赞)
    post_like_count = db.query(func.count(ForumLike.like_id)).join(
        ForumPost, ForumLike.post_id == ForumPost.post_id
    ).filter(ForumPost.user_id == user_id).scalar() or 0

    comment_like_count = db.query(func.count(ForumLike.like_id)).join(
        ForumComment, ForumLike.comment_id == ForumComment.comment_id
    ).filter(ForumComment.user_id == user_id).scalar() or 0

    return {
        "id": user.user_id,
        "nickname": user.nickname or user.username,
        "avatar": user.avatar or "",
        "avatarFrame": user.avatar_frame,
        "signature": user.signature,
        "userType": user.user_type,
        "school": user.school,
        "department": user.department,
        "className": user.class_name,
        "createdAt": user.register_time.isoformat() if user.register_time else None,
        "postCount": post_count,
        "likeReceived": post_like_count + comment_like_count,
    }


# ============================== 我的帖子 ==============================

@router.get("/my-posts", summary="获取我的帖子")
async def get_my_posts(
    limit: int = Query(20, ge=1, le=100, description="返回数量"),
    offset: int = Query(0, ge=0, description="偏移量"),
    keyword: Optional[str] = Query(None, description="标题/正文关键词"),
    include_deleted: bool = Query(False, description="true=查看我的回收站（已删除帖子）"),
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    获取当前登录用户的所有帖子
    - 必须登录
    - 默认只返回 NORMAL；include_deleted=true 返回回收站（DELETED）
    """
    query = db.query(ForumPost).filter(
        ForumPost.user_id == current_user.user_id,
        ForumPost.status == ("DELETED" if include_deleted else "NORMAL")
    )
    if keyword:
        like = f"%{keyword.strip()}%"
        query = query.filter(
            or_(ForumPost.title.like(like), ForumPost.content.like(like))
        )
    total = query.count()
    order_col = ForumPost.deleted_at if include_deleted else ForumPost.create_time
    posts = query.order_by(order_col.desc()).offset(offset).limit(limit).all()

    post_ids = [p.post_id for p in posts]
    reaction_counts, my_reactions = _load_reaction_stats(
        db, post_ids, user_id=current_user.user_id
    )
    items = []
    for p in posts:
        item = _serialize_post(
            p,
            current_user,
            p.post_id in my_reactions,
            reactions=reaction_counts.get(p.post_id, {}),
            my_reaction=my_reactions.get(p.post_id),
        )
        item["deletedAt"] = p.deleted_at.isoformat() if p.deleted_at else None
        items.append(item)
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "posts": items
    }


@router.post("/posts/batch-delete", summary="批量删除我的帖子（软删除进回收站）")
async def batch_delete_posts(
    payload: BatchPostIds,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """只允许删自己的帖子；删除后进回收站，30 天内可恢复。"""
    posts = (
        db.query(ForumPost)
        .filter(
            ForumPost.post_id.in_(payload.post_ids),
            ForumPost.user_id == current_user.user_id,
            ForumPost.status == "NORMAL",
        )
        .all()
    )
    now = datetime.now()
    for post in posts:
        post.status = "DELETED"
        post.deleted_by = current_user.user_id
        post.deleted_reason = "作者批量删除"
        post.deleted_at = now
    db.commit()
    logger.info(f"用户 {current_user.user_id} 批量删除 {len(posts)} 篇帖子")
    return {"success": True, "deleted": len(posts), "requested": len(payload.post_ids)}


@router.post("/posts/{post_id}/restore", summary="从回收站恢复我的帖子（30 天内）")
async def restore_post(
    post_id: int,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    post = db.query(ForumPost).filter(ForumPost.post_id == post_id).first()
    if not post:
        raise ResourceNotFoundError("帖子", post_id)
    if post.user_id != current_user.user_id:
        raise BusinessLogicError("只能恢复自己的帖子", code="PERMISSION_DENIED")
    if post.status != "DELETED":
        raise ValidationError("帖子不在回收站")
    if post.deleted_at and datetime.now() - post.deleted_at > timedelta(days=30):
        raise ValidationError("已超过 30 天保留期，无法恢复")
    post.status = "NORMAL"
    post.deleted_by = None
    post.deleted_reason = None
    post.deleted_at = None
    db.commit()
    return {"success": True, "message": "已恢复"}


# ============================== 论坛统计 ==============================

@router.get("/stats", summary="论坛统计数据")
async def get_forum_stats(
    db: Session = Depends(get_db)
):
    """
    论坛统计数据(右下角活跃展示)
    - 帖子总数
    - 用户总数(有过发帖行为的)
    - 在线数(简化:最近 5 分钟活跃用户,此处用总用户数替代,前端可定期刷新)
    """
    posts_total = db.query(func.count(ForumPost.post_id)).filter(
        ForumPost.status == "NORMAL"
    ).scalar() or 0

    users_total = db.query(func.count(func.distinct(ForumPost.user_id))).filter(
        ForumPost.status == "NORMAL"
    ).scalar() or 0

    # 在线数简化处理:返回总注册用户数(实际在线需 WebSocket,本期不做)
    total_users = db.query(func.count(SysUser.user_id)).filter(
        SysUser.status == 1
    ).scalar() or 0

    return {
        "posts": posts_total,
        "users": users_total,
        "online": total_users,
    }


# ============================== 举报（P0） ==============================

REPORT_TARGET_TYPES = {"POST", "COMMENT", "USER"}
REPORT_REASON_CODES = {"spam", "abuse", "illegal", "other"}


@router.post("/reports", summary="举报帖子/评论/用户")
async def create_forum_report(
    payload: Dict[str, Any],
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    target_type = str(payload.get("target_type") or "").upper()
    if target_type not in REPORT_TARGET_TYPES:
        raise ValidationError("举报目标类型不合法")
    try:
        target_id = int(payload.get("target_id"))
    except (TypeError, ValueError):
        raise ValidationError("举报目标ID不合法")

    reason_code = str(payload.get("reason_code") or "").lower()
    if reason_code not in REPORT_REASON_CODES:
        raise ValidationError("举报原因不合法")
    reason_text = (payload.get("reason_text") or "").strip()[:200] or None

    # 校验目标存在，并禁止举报自己的内容
    if target_type == "POST":
        target = db.query(ForumPost).filter(ForumPost.post_id == target_id).first()
        owner_id = target.user_id if target else None
    elif target_type == "COMMENT":
        target = (
            db.query(ForumComment)
            .filter(ForumComment.comment_id == target_id)
            .first()
        )
        owner_id = target.user_id if target else None
    else:
        target = db.query(SysUser).filter(SysUser.user_id == target_id).first()
        owner_id = target_id if target else None

    if not target:
        raise ResourceNotFoundError("举报目标", target_id)
    if owner_id == current_user.user_id:
        raise BusinessLogicError("不能举报自己")

    exists = (
        db.query(ForumReport)
        .filter(
            ForumReport.reporter_id == current_user.user_id,
            ForumReport.target_type == target_type,
            ForumReport.target_id == target_id,
        )
        .first()
    )
    if exists:
        raise DuplicateResourceError("举报记录")

    report = ForumReport(
        reporter_id=current_user.user_id,
        target_type=target_type,
        target_id=target_id,
        reason_code=reason_code,
        reason_text=reason_text,
        status="PENDING",
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    return {"success": True, "report_id": report.report_id}


# ============================== P1 编辑/置顶/删除 ==============================

def _can_moderate_forum(user: SysUser, db: Session) -> bool:
    from ....core.security import Permission, get_effective_permissions

    if user.role_level >= 2:
        return True
    return Permission.FORUM_MODERATE in get_effective_permissions(user, db)


@router.put("/posts/{post_id}", summary="编辑帖子（作者30分钟内）")
async def update_post(
    post_id: int,
    payload: Dict[str, Any],
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    post = db.query(ForumPost).filter(
        ForumPost.post_id == post_id,
        ForumPost.status == "NORMAL",
    ).first()
    if not post:
        raise ResourceNotFoundError("帖子", post_id)

    is_author = post.user_id == current_user.user_id
    within_window = (
        post.create_time is not None
        and (datetime.now() - post.create_time).total_seconds() <= 30 * 60
    )
    if not (current_user.role_level >= 2 or (is_author and within_window)):
        raise BusinessLogicError("只能编辑自己 30 分钟内发布的帖子")

    title = (payload.get("title") or post.title or "").strip()
    content = (payload.get("content") or post.content or "").strip()
    if not title or not content:
        raise ValidationError("标题和正文不能为空")

    title_filter = guard_text(
        db, title, scene="forum_post_update", source_id=post.post_id,
        user_id=current_user.user_id,
    )
    content_filter = guard_text(
        db, content, scene="forum_post_update", source_id=post.post_id,
        user_id=current_user.user_id,
    )
    if (
        title_filter["level"] == SensitiveLevel.BLOCKED
        or content_filter["level"] == SensitiveLevel.BLOCKED
    ):
        blocked = (
            title_filter
            if title_filter["level"] == SensitiveLevel.BLOCKED
            else content_filter
        )
        _log_violation(db, current_user.user_id, None, blocked, "rejected", title)
        raise BusinessLogicError("内容包含违规词，无法发布")
    if title_filter["level"] in (SensitiveLevel.MASKED, SensitiveLevel.REVIEWED):
        title = title_filter.get("masked_text") or title
    if content_filter["level"] in (SensitiveLevel.MASKED, SensitiveLevel.REVIEWED):
        content = content_filter.get("masked_text") or content

    title_color = payload.get("title_color", post.title_color or "default")
    if title_color not in TITLE_COLORS:
        title_color = "default"

    post.title = title
    post.content = content
    post.title_color = title_color
    if payload.get("tags") is not None:
        post.tags = payload.get("tags")
    if payload.get("attachments") is not None:
        if not isinstance(payload["attachments"], list):
            raise ValidationError("attachments 必须是数组")
        post.attachments = payload["attachments"]
    post.last_activity_time = datetime.now()
    db.commit()
    db.refresh(post)
    return _serialize_post(post, current_user, content_full=True)


@router.put("/comments/{comment_id}/pin", summary="置顶/取消置顶评论")
async def pin_comment(
    comment_id: int,
    payload: Dict[str, Any],
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    comment = db.query(ForumComment).filter(
        ForumComment.comment_id == comment_id,
        ForumComment.status == 1,
    ).first()
    if not comment:
        raise ResourceNotFoundError("评论", comment_id)
    post = db.query(ForumPost).filter(ForumPost.post_id == comment.post_id).first()
    if not post:
        raise ResourceNotFoundError("帖子", comment.post_id)

    if post.user_id != current_user.user_id and not _can_moderate_forum(current_user, db):
        raise BusinessLogicError("只有楼主或管理员可以置顶评论")

    comment.is_pinned = 1 if payload.get("pinned") else 0
    db.commit()
    return {"success": True, "isPinned": bool(comment.is_pinned)}


@router.delete("/comments/{comment_id}", summary="删除评论（软删除）")
async def delete_comment(
    comment_id: int,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    comment = db.query(ForumComment).filter(
        ForumComment.comment_id == comment_id,
        ForumComment.status == 1,
    ).first()
    if not comment:
        raise ResourceNotFoundError("评论", comment_id)

    if comment.user_id != current_user.user_id and not _can_moderate_forum(current_user, db):
        raise BusinessLogicError("无权删除该评论")

    comment.status = 0
    post = db.query(ForumPost).filter(ForumPost.post_id == comment.post_id).first()
    if post:
        post.comment_count = max(0, (post.comment_count or 0) - 1)
    db.commit()
    return {"success": True}


# =====================================================================
# 发帖草稿（P2）：每人一条，覆盖式 upsert
# =====================================================================


class AiTitleSuggestPayload(BaseModel):
    """「AI 生成标题」预览请求体（2026-11-04 v4）。"""

    content: str = Field("", max_length=10000)
    content_format: str = Field("TEXT")


# 预览接口的进程内限流（单实例部署足够；重启清零）。
# 为什么要限流：这是直接花 token 的接口，必须挡住连点/脚本刷。
_AI_SUGGEST_HITS: Dict[int, List[float]] = {}
AI_SUGGEST_LIMIT = 30          # 每用户每小时最多 30 次
AI_SUGGEST_WINDOW_SECONDS = 3600


def _consume_ai_suggest_quota(user_id: int) -> int:
    """占用一次配额并返回剩余次数；超限抛 429。"""
    now = time.time()
    hits = [t for t in _AI_SUGGEST_HITS.get(user_id, []) if now - t < AI_SUGGEST_WINDOW_SECONDS]
    if len(hits) >= AI_SUGGEST_LIMIT:
        raise HTTPException(
            status_code=429,
            detail=f"AI 生成标题过于频繁，请稍后再试（每 {AI_SUGGEST_WINDOW_SECONDS // 60} 分钟 {AI_SUGGEST_LIMIT} 次）",
        )
    hits.append(now)
    _AI_SUGGEST_HITS[user_id] = hits
    return AI_SUGGEST_LIMIT - len(hits)


@router.post("/ai-title/suggest", summary="按正文生成标题建议（预览，不落库）")
async def suggest_forum_title(
    payload: AiTitleSuggestPayload,
    current_user: SysUser = Depends(get_current_user),
):
    """给发帖弹窗的「AI 生成标题 / 重新生成」按钮用。

    设计取舍：
    - **不落库**：用户可能点好几次才满意，落库只会产生垃圾数据；
    - **限流**：每次调用都花 token，按用户每小时 30 次；
    - **正文不足直接拒绝**，不浪费调用（复用论坛 AI 标题的有效文字门槛）。
    """
    from ....services.forum_title_ai import generate_forum_title, has_meaningful_content

    if not has_meaningful_content(payload.content):
        return {"title": None, "reason": "no_content", "remaining": None}

    remaining = _consume_ai_suggest_quota(current_user.user_id)
    title = await generate_forum_title(payload.content, payload.content_format or "TEXT")
    if not title:
        return {"title": None, "reason": "llm_unavailable", "remaining": remaining}
    return {"title": title, "reason": None, "remaining": remaining}


class DraftPayload(BaseModel):
    """草稿载荷。与会话内编辑器的字段一一对应。"""

    draft_id: Optional[int] = None
    title: str = Field("", max_length=200)
    content: str = Field("", max_length=5000)
    content_format: str = Field("HTML", pattern="^(TEXT|HTML)$")
    attachments: Optional[List[Dict[str, Any]]] = None
    visibility: str = Field("ALL", pattern="^(ALL|CLASSES)$")
    visible_classes: Optional[List[str]] = None
    is_top: bool = False
    # v4（2026-11-04）：草稿也记住发帖人的 AI 标题开关，重开弹窗能恢复
    ai_title_enabled: bool = True


def _draft_item(draft: ForumPostDraft) -> Dict[str, Any]:
    return {
        "draftId": draft.draft_id,
        "title": "",
        "content": draft.content or "",
        "contentFormat": draft.content_format or "HTML",
        "attachments": draft.attachments or [],
        "visibility": draft.visibility or "ALL",
        "visibleClasses": draft.visible_classes or [],
        "isTop": bool(draft.is_top),
        "aiTitleEnabled": bool(getattr(draft, "ai_title_enabled", 1)),
        "updateTime": draft.update_time.isoformat() if draft.update_time else None,
    }


def _migrate_legacy_draft(db: Session, user_id: int) -> None:
    """旧版每人一条草稿 -> 多草稿表；只做一次，保留旧表不动。"""
    existing = db.query(ForumPostDraft.draft_id).filter(ForumPostDraft.user_id == user_id).first()
    if existing:
        return
    legacy = db.query(ForumDraft).filter(ForumDraft.user_id == user_id).first()
    if not legacy:
        return
    migrate = ForumPostDraft(
        user_id=user_id,
        content=legacy.content or "",
        content_format="HTML",
        attachments=legacy.attachments or [],
        visibility=legacy.visibility or "ALL",
        visible_classes=legacy.visible_classes or [],
        is_top=legacy.is_top or 0,
        ai_title_enabled=getattr(legacy, "ai_title_enabled", 1),
    )
    db.add(migrate)
    db.commit()


def _draft_has_content(content: str, attachments: Optional[List[Dict[str, Any]]]) -> bool:
    plain = re.sub(r"<[^>]+>", "", content or "").replace("&nbsp;", " ")
    return bool(plain.strip() or (attachments or []))


@router.get("/drafts", summary="获取我的草稿列表")
async def list_my_drafts(
    limit: int = 50,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _migrate_legacy_draft(db, current_user.user_id)
    limit = max(1, min(100, limit))
    rows = (
        db.query(ForumPostDraft)
        .filter(ForumPostDraft.user_id == current_user.user_id)
        .order_by(ForumPostDraft.update_time.desc())
        .limit(limit)
        .all()
    )
    return {"items": [_draft_item(row) for row in rows]}


@router.get("/drafts/mine", summary="获取我的最近一条发帖草稿（兼容旧前端）")
async def get_my_draft(
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _migrate_legacy_draft(db, current_user.user_id)
    draft = (
        db.query(ForumPostDraft)
        .filter(ForumPostDraft.user_id == current_user.user_id)
        .order_by(ForumPostDraft.update_time.desc())
        .first()
    )
    return {"draft": _draft_item(draft) if draft else None}


@router.post("/drafts", summary="保存发帖草稿（多条）")
async def save_my_draft(
    payload: DraftPayload,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not _draft_has_content(payload.content, payload.attachments):
        raise ValidationError("正文或附件至少填写一项")
    if payload.draft_id:
        draft = (
            db.query(ForumPostDraft)
            .filter(
                ForumPostDraft.draft_id == payload.draft_id,
                ForumPostDraft.user_id == current_user.user_id,
            )
            .first()
        )
        if not draft:
            raise ResourceNotFoundError("草稿", payload.draft_id)
    else:
        draft = ForumPostDraft(user_id=current_user.user_id)
        db.add(draft)
    draft.content = payload.content
    draft.content_format = payload.content_format if payload.content_format in ("TEXT", "HTML") else "HTML"
    draft.attachments = payload.attachments or []
    draft.visibility = payload.visibility
    draft.visible_classes = payload.visible_classes
    draft.is_top = 1 if payload.is_top and _can_moderate_forum(current_user, db) else 0
    draft.ai_title_enabled = 1 if payload.ai_title_enabled else 0
    db.commit()
    db.refresh(draft)
    # 草稿箱最多保留最近 20 条
    extra = (
        db.query(ForumPostDraft)
        .filter(ForumPostDraft.user_id == current_user.user_id)
        .order_by(ForumPostDraft.update_time.desc())
        .offset(20)
        .all()
    )
    for row in extra:
        db.delete(row)
    if extra:
        db.commit()
    return {"success": True, "draft": _draft_item(draft)}


@router.delete("/drafts/mine", summary="删除我的全部发帖草稿")
async def delete_my_draft(
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    db.query(ForumPostDraft).filter(ForumPostDraft.user_id == current_user.user_id).delete()
    db.query(ForumDraft).filter(ForumDraft.user_id == current_user.user_id).delete()
    db.commit()
    return {"success": True}


@router.get("/drafts/{draft_id}", summary="获取单条草稿")
async def get_my_draft_by_id(
    draft_id: int,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    draft = (
        db.query(ForumPostDraft)
        .filter(ForumPostDraft.draft_id == draft_id, ForumPostDraft.user_id == current_user.user_id)
        .first()
    )
    if not draft:
        raise ResourceNotFoundError("草稿", draft_id)
    return {"draft": _draft_item(draft)}


@router.delete("/drafts/{draft_id}", summary="永久删除单条草稿")
async def delete_my_draft_by_id(
    draft_id: int,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    draft = (
        db.query(ForumPostDraft)
        .filter(ForumPostDraft.draft_id == draft_id, ForumPostDraft.user_id == current_user.user_id)
        .first()
    )
    if not draft:
        raise ResourceNotFoundError("草稿", draft_id)
    db.delete(draft)
    db.commit()
    return {"success": True}
