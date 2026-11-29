"""备考资料 API。响应风格与 news.py 一致：裸 JSON。

学生组：GET "" 列表 / GET "/{id}" 详情 / GET "/progress-summary" / POST "/progress"
        POST "/{id}/favorite" / GET "/favorites"
管理组：见同文件下半部（admin/import 组，Task3/T6 追加）。
"""
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Optional, List

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy import and_, case, func, or_
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ....core.database import get_db
from ....core.security import get_current_user, get_optional_user
from ....core.trigger_types import TRIGGER_MATERIAL_OPENED
from ....api.v1.catalog import contract as taxonomy   # 分类法只读契约（P4.1 跨域约定）
from ....models.models import (StudyMaterial, UserMaterialProgress, SysUser,
                               MaterialShare, MaterialAdoptLog,
                               Banji, BanjiMember, MaterialPublish)
from ....services.event_consumer import record_user_action

router = APIRouter(prefix="/api/materials", tags=["备考资料"])
logger = logging.getLogger(__name__)

SUBJECTS = {"xingce", "shenlun", "gongzhuan"}
# 资料类型白名单。lecture（讲义）/ paper（试卷）为 2026-11-06 v3.1 新增（裁定 D29），零迁移：
# type 是 String(20)，只在这张白名单 + 前端类型映射里出现。
TYPES = {"video_intro", "video_advanced", "article", "card", "lecture", "paper"}
# L1（2026-11-08）投放位：一份试卷资料的去向。审批（status）与去向（placement）正交：
#   · 资料库可见 = status==1 且 placement∈{library,both}
#   · 考试页可考 = exam_paper.paper_type=='PUBLISHED' 且 placement∈{exam,both}
# 非试卷类恒为 library（它们没有"考试页"这回事），上传/建资料时由服务端强制。
PLACEMENTS = {"exam", "library", "both"}
#: 出现在"资料库"里的投放位（NULL 视为 library —— 老数据/直接走 ORM 建的行走这条）
LIBRARY_PLACEMENTS = ("library", "both")

# 卡片配图：第 1 张落 cover_image，第 2 张内嵌在 content 的 <img> 里。
# 列表/详情页都要一次拿全，所以在 brief 里直接给出 image_urls（不额外暴露整段 content）。
_CONTENT_IMG_RE = re.compile(r'<img[^>]*?src=["\']([^"\']+)["\']', re.I)


def _brief_images(m: StudyMaterial) -> List[str]:
    urls: List[str] = []
    cover = (m.cover_image or "").strip()
    if cover:
        urls.append(cover)
    html = m.content or ""
    if "<img" in html:
        for u in _CONTENT_IMG_RE.findall(html):
            u = (u or "").strip()
            if u and u not in urls:
                urls.append(u)
    return urls


# ============================ A2：上传时间 / 发布者（2026-11-07）============================
# 口径（裁定 D37）：对外叫「上传时间」，实现取**入库时间** study_material.create_time（零迁移）。
# 库里存的是 naive 本地时间（default=datetime.now），对外统一补 +08:00，前端才不用猜时区。
_TZ_CN = timezone(timedelta(hours=8))
_PUBLISHER_ROLE_LABEL = {"admin": "管理员", "teacher": "教师", "student": "学生"}
_SUBJECT_LABEL = {"xingce": "行测", "shenlun": "申论", "gongzhuan": "公专"}
_MATERIAL_TYPE_LABEL = {
    "video_intro": "入门视频", "video_advanced": "进阶视频",
    "article": "文章", "card": "知识卡片", "lecture": "讲义", "paper": "试卷",
}
# 「最近 N 天」筛选白名单：只接受这两个值，非法值由 FastAPI 直接 422
CREATED_WITHIN_DAYS = {"7d": 7, "30d": 30}
# 排序白名单：默认按入库时间倒序（最新在上）
LIST_ORDERS = ("created_desc", "created_asc")


def _iso_cn(dt: Optional[datetime]) -> Optional[str]:
    """naive 本地时间 → 带 +08:00 的 ISO-8601；空值返回 None（前端显示 —）。"""
    if not dt:
        return None
    aware = dt.replace(tzinfo=_TZ_CN) if dt.tzinfo is None else dt.astimezone(_TZ_CN)
    return aware.isoformat(timespec="seconds")


def _publisher_map(db: Session, rows: List[StudyMaterial]) -> dict:
    """creator_id → {id,name,role,role_label}，**一次查询**避免 N+1。

    名字取 nickname，空则回退 username（与论坛同一规则）；creator_id 可能为空
    （历史数据/系统导入），此时前端显示「—」。
    """
    ids = {m.creator_id for m in rows if m.creator_id}
    if not ids:
        return {}
    users = (db.query(SysUser.user_id, SysUser.username, SysUser.nickname, SysUser.user_type)
             .filter(SysUser.user_id.in_(ids)).all())
    out = {}
    for u in users:
        out[u.user_id] = {
            "id": u.user_id,
            "name": (u.nickname or "").strip() or u.username,
            "role": u.user_type,
            "role_label": _PUBLISHER_ROLE_LABEL.get(u.user_type, u.user_type),
        }
    return out


def _placement_of(m: StudyMaterial) -> str:
    """取投放位：显式值优先；NULL/脏值按类型归一化（试卷 both、其余 library）。

    与 `services/material_paper_sync.placement_of()` 同一口径，两处必须一致：
    列表过滤用它、同步用它，否则会出现"列表说可见、卷却没发布"的错位。
    """
    value = (getattr(m, "placement", "") or "").strip().lower()
    if value in PLACEMENTS:
        return value
    return "both" if (getattr(m, "type", "") or "") == "paper" else "library"


def _escape_like(text: str) -> str:
    """把 LIKE 的通配符转义成字面量：用户搜 `50%` / `a_b` 时不应变成通配符。

    配合 `LIKE ... ESCAPE '\\'` 使用；SQLite 默认转义符就是反斜杠。
    """
    return (text or "").replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _my_class_ids(db: Session, user) -> list[int]:
    """我在哪些班：优先新表 `banji_member`，回落老口径 `sys_user.class_name`（双写过渡）。"""
    ids = {cid for (cid,) in db.query(BanjiMember.class_id).filter(BanjiMember.user_id == user.user_id)}
    class_name = (getattr(user, "class_name", "") or "").strip()
    if class_name:
        ids |= {cid for (cid,) in db.query(Banji.class_id).filter(Banji.class_name == class_name)}
    return sorted(ids)


def _visibility_filter(db: Session, user):
    """返回列表查询要叠加的可见性条件；`None` 表示不限制（管理员）。

    规则（实施方案 §3）：
      · 管理员 → 不限制；
      · 游客 → 只看 public；
      · 学生/老师 → public ∪ 自己的 ∪ 老师发布给"我/我班/全体"的。
    这条**同时用于检索**，否则私有资料会被别人搜到。
    """
    if user is None:
        return StudyMaterial.visibility == "public"
    if (getattr(user, "user_type", "") or "") == "admin":
        return None
    uid = user.user_id
    class_ids = _my_class_ids(db, user) or [-1]
    published = (
        db.query(MaterialPublish.publish_id)
        .filter(
            MaterialPublish.material_id == StudyMaterial.material_id,
            MaterialPublish.revoked_at.is_(None),
            or_(
                MaterialPublish.target_type == "all",
                and_(MaterialPublish.target_type == "user", MaterialPublish.target_id == uid),
                and_(MaterialPublish.target_type == "class", MaterialPublish.target_id.in_(class_ids)),
            ),
        )
        .exists()
    )
    return or_(
        StudyMaterial.visibility == "public",
        StudyMaterial.owner_id == uid,
        published,
    )


def _can_view(db: Session, user, material: StudyMaterial) -> bool:
    """详情/下载用：与列表同一套规则，避免"列表看不到但知道 id 就能打开"。"""
    if material is None:
        return False
    if user is not None and (getattr(user, "user_type", "") or "") == "admin":
        return True
    if (getattr(material, "visibility", "public") or "public") == "public":
        return True
    if user is None:
        return False
    if getattr(material, "owner_id", None) == user.user_id:
        return True
    class_ids = _my_class_ids(db, user) or [-1]
    hit = (
        db.query(MaterialPublish.publish_id)
        .filter(
            MaterialPublish.material_id == material.material_id,
            MaterialPublish.revoked_at.is_(None),
            or_(
                MaterialPublish.target_type == "all",
                and_(MaterialPublish.target_type == "user", MaterialPublish.target_id == user.user_id),
                and_(MaterialPublish.target_type == "class", MaterialPublish.target_id.in_(class_ids)),
            ),
        )
        .first()
    )
    return hit is not None


def _item_brief(m: StudyMaterial, prog: Optional[UserMaterialProgress] = None,
                file_count: Optional[int] = None) -> dict:
    d = {
        "id": m.material_id, "subject": m.subject, "type": m.type,
        "category": m.category, "point_id": m.point_id,
        "title": m.title, "summary": m.summary,
        "badge": m.badge, "paper_code": m.paper_code, "cover_image": m.cover_image,
        "duration": m.duration or 0, "read_time": m.read_time or 0,
        "difficulty": m.difficulty or 1, "view_count": m.view_count or 0,
        "card_front": m.card_front, "sort_order": m.sort_order or 0,
        "card_back": m.card_back,
        # A2：入库时间（列表「上传时间」列 / 排序 / 「最近 7·30 天」筛选都靠它）
        "created_at": _iso_cn(m.create_time),
        # 全部配图（封面 + 正文附图），PC/手机详情页「看全图」用
        "image_urls": _brief_images(m),
        # A 方案：技巧类卡片允许不挂具体考点（跨考点的通用方法），
        # 用 is_generic 打标，前端展示为「通用技巧」，按子类归集。
        "is_generic": bool(m.type == "card" and not m.point_id and (m.category or "").strip()),
        # L1（2026-11-08）：投放位 + 是否有原件。
        # 列表就给这两个字段，前端不必逐条拉详情就能决定"显示不显示下载按钮"。
        "placement": _placement_of(m),
        "file_count": int(file_count or 0),
        "has_files": bool(file_count),
        # L2（2026-11-08）：讲义卡要显示「N 章 · M 字」，列表直接给（管理端同名口径）。
        # 取值来自 `doc_meta` 快照，解析失败时为 None，前端不渲染这一行。
        "chapter_count": _doc_meta_of(m).get("chapter_count"),
        "word_count": _doc_meta_of(m).get("word_count"),
        # 专属资料库（2026-11-25）：前端要区分"公共 / 我的私有 / 老师分享"
        "visibility": getattr(m, "visibility", "public") or "public",
        "owner_id": getattr(m, "owner_id", None),
    }
    if prog is not None:
        d.update({
            "is_studied": prog.status == 2,
            "progress_percent": round(float(prog.progress_percent or 0), 1),
            "is_favorite": bool(prog.is_favorite),
        })
    return d


@router.get("", summary="资料列表(游客可访问；2026-11-25 起支持 keyword 检索)")
async def list_materials(
    subject: str = Query(..., description="xingce/shenlun/gongzhuan"),
    type: Optional[str] = Query(None),
    keyword: str = Query("", max_length=50, description="检索词：标题/卡片正背面/分类"),
    scope: str = Query("", max_length=10, description="all(默认)/public/mine(我的私有)/shared(老师发布的)"),
    page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=50),
    current_user: Optional[SysUser] = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if subject not in SUBJECTS:
        raise HTTPException(400, "无效科目")
    if type and type not in TYPES:
        raise HTTPException(400, "无效类型")
    # L1（2026-11-08）：资料库只放"投放位含资料页"的行。
    # `placement=exam`（仅考试页）的原卷仍留档在库、管理员可查，但学生资料库不露出。
    # NULL 视为 library：老数据、以及直接走 ORM 建的测试行都不会被误藏。
    q = db.query(StudyMaterial).filter(
        StudyMaterial.subject == subject, StudyMaterial.status == 1,
        or_(StudyMaterial.placement.in_(LIBRARY_PLACEMENTS),
            StudyMaterial.placement.is_(None)))
    if type:
        q = q.filter(StudyMaterial.type == type)
    # 可见性（2026-11-25）：公共 ∪ 我的私有 ∪ 老师发布给我的；搜素也走同一条，防止私有资料被搜到。
    vis = _visibility_filter(db, current_user)
    if vis is not None:
        q = q.filter(vis)
    # scope：mine=只看我的私有（专属资料区）；shared=只看老师发布给我的
    scope = (scope or "").strip().lower()
    if scope == "mine":
        if current_user is None:
            raise HTTPException(401, "请先登录")
        q = q.filter(StudyMaterial.owner_id == current_user.user_id,
                     StudyMaterial.visibility == "private")
    elif scope == "shared":
        if current_user is None:
            raise HTTPException(401, "请先登录")
        uid = current_user.user_id
        class_ids = _my_class_ids(db, current_user) or [-1]
        shared_ids = (
            db.query(MaterialPublish.material_id)
            .filter(
                MaterialPublish.revoked_at.is_(None),
                or_(
                    MaterialPublish.target_type == "all",
                    and_(MaterialPublish.target_type == "user", MaterialPublish.target_id == uid),
                    and_(MaterialPublish.target_type == "class", MaterialPublish.target_id.in_(class_ids)),
                ),
            )
        )
        q = q.filter(StudyMaterial.material_id.in_(shared_ids))
        # D36：分享给学生的试卷要能直接进考试 → 列表项补 exam_paper_id 与时间窗
        _attach_exam_info = True
    elif scope == "public":
        q = q.filter(StudyMaterial.visibility == "public")
    # 检索（2026-11-25，方案 B；D19 起含正文）：多个空格分隔词按 AND；LIKE 通配符转义后按字面匹配。
    # 只在已上架 + 资料库投放位的行里搜 —— 检索不能成为"看到未上架内容"的旁路。
    kw = (keyword or "").strip()
    hit_rank = None
    if kw:
        words = [w for w in kw.split() if w][:5]
        for w in words:
            like = f"%{_escape_like(w)}%"
            q = q.filter(or_(StudyMaterial.title.like(like, escape="\\"),
                             StudyMaterial.card_front.like(like, escape="\\"),
                             StudyMaterial.card_back.like(like, escape="\\"),
                             StudyMaterial.category.like(like, escape="\\"),
                             # D19（2026-11-25）：文章正文也进检索。当前 143 行、content 最大 4.6 万字，
                             # LIKE 全扫实测 <10ms；上万条时应换 SQLite FTS5（方案里已留出口）。
                             StudyMaterial.content.like(like, escape="\\")))
        like0 = f"%{_escape_like(words[0])}%"
        # 排序：标题命中 > 分类命中 > 正文命中（同一批里先给"更可能是你要找的"）
        hit_rank = case((StudyMaterial.title.like(like0, escape="\\"), 0),
                        (StudyMaterial.category.like(like0, escape="\\"), 1),
                        else_=2)
    total = q.count()
    order = ((hit_rank, StudyMaterial.sort_order.asc(), StudyMaterial.material_id.desc())
             if hit_rank is not None else
             (StudyMaterial.sort_order.asc(), StudyMaterial.material_id.desc()))
    rows = (q.order_by(*order)
             .offset((page - 1) * page_size).limit(page_size).all())
    progs = {}
    file_counts = {}
    # L2（2026-11-08）：试卷行随列表返回 `paper` 区块（年份/地区/卷别/题量/总分/时长/编号/可考）。
    # 为什么在列表里做、而不是让学生逐条拉详情：试卷卡片上就要显示这些，逐条请求会把
    # 一屏 3~10 张卡变成 3~10 个额外请求；量级只有"每科几套卷"，每行一次查询可接受。
    paper_blocks = {}
    for m in rows:
        if m.type == "paper":
            try:
                paper_blocks[m.material_id] = paper_registry.paper_block(db, m)
            except Exception:  # noqa: BLE001 — 元数据解析失败不能拖垮整个列表
                logger.warning("[materials] 列表读取试卷元数据失败 material=%s",
                               m.material_id, exc_info=True)
                paper_blocks[m.material_id] = None
    if rows:
        ids = [r.material_id for r in rows]
        # 一次 group by 拿齐"有没有原件"，避免逐条子查询（列表最多 50 行）
        from ....models.models import MaterialFile
        for mid, cnt in (db.query(MaterialFile.material_id, func.count(MaterialFile.file_id))
                         .filter(MaterialFile.material_id.in_(ids))
                         .group_by(MaterialFile.material_id).all()):
            file_counts[mid] = int(cnt)
    if current_user and rows:
        for p in (db.query(UserMaterialProgress)
                  .filter(UserMaterialProgress.user_id == current_user.user_id,
                          UserMaterialProgress.material_id.in_(ids)).all()):
            progs[p.material_id] = p
    items = []
    for m in rows:
        item = _item_brief(m, progs.get(m.material_id), file_counts.get(m.material_id))
        if m.type == "paper":
            item["paper"] = paper_blocks.get(m.material_id)
        items.append(item)

    # D36（2026-11-25）：「老师分享给我的」里的试卷要能直接进考试 →
    # 补 exam_paper_id 与时间窗（卷上的窗口为真源；发布时设的窗口已写进卷）。
    if scope == "shared" and items:
        from ....models.models import ExamPaper
        codes = [(it["id"], (next((m.paper_code for m in rows if m.material_id == it["id"]), "") or "").strip())
                 for it in items]
        want = {c for _, c in codes if c}
        papers = {}
        if want:
            for p in db.query(ExamPaper).filter(ExamPaper.paper_code.in_(want)).all():
                papers[p.paper_code] = p
        pubs = {}
        for p in (db.query(MaterialPublish)
                  .filter(MaterialPublish.material_id.in_([it["id"] for it in items]),
                          MaterialPublish.revoked_at.is_(None)).all()):
            pubs.setdefault(p.material_id, p)
        for it in items:
            code = next((c for mid, c in codes if mid == it["id"]), "")
            paper = papers.get(code) if code else None
            pub = pubs.get(it["id"])
            it["exam_paper_id"] = paper.paper_id if paper else None
            it["exam_open"] = int(getattr(paper, "exam_open", 0) or 0) if paper else 0
            it["exam_open_at"] = _iso_cn(getattr(paper, "exam_open_at", None)) if paper else None
            it["exam_close_at"] = _iso_cn(getattr(paper, "exam_close_at", None)) if paper else None
            it["publish_start_at"] = _iso_cn(getattr(pub, "publish_start_at", None)) if pub else None
            it["publish_end_at"] = _iso_cn(getattr(pub, "publish_end_at", None)) if pub else None

    return {"total": total, "items": items}


@router.get("/taxonomy", summary="分类法：子类→考点（建卡表单下拉用）")
async def material_taxonomy(subject: str = Query(..., description="xingce/shenlun/gongzhuan"),
                            db: Session = Depends(get_db)):
    """只读取自 catalog 域的分类法契约，供学生「创建卡片」表单渲染两级下拉。

    路由必须声明在 `/{material_id}` 之前，否则会被整形路径参数吃掉。
    """
    if subject not in SUBJECTS:
        raise HTTPException(400, "无效科目")
    names = _category_names(db, subject)
    buckets = {n: [] for n in names}
    name_by_id = {}
    for pname, (pid, scid) in taxonomy.point_map(db, subject).items():
        if scid not in name_by_id:
            name_by_id[scid] = taxonomy.category_name_by_id(db, scid)
        cat = name_by_id[scid]
        if cat in buckets:
            buckets[cat].append({"id": pid, "name": pname})
    return {"subject": subject,
            "categories": [{"name": n,
                            "points": sorted(buckets[n], key=lambda x: x["id"])}
                           for n in names]}


@router.get("/progress-summary", summary="科目进度概览(登录)")
async def progress_summary(subject: str = Query(...),
                           current_user: SysUser = Depends(get_current_user),
                           db: Session = Depends(get_db)):
    if subject not in SUBJECTS:
        raise HTTPException(400, "无效科目")
    total = db.query(func.count(StudyMaterial.material_id)).filter(
        StudyMaterial.subject == subject, StudyMaterial.status == 1).scalar() or 0
    studied = (db.query(func.count(UserMaterialProgress.progress_id))
               .join(StudyMaterial,
                     StudyMaterial.material_id == UserMaterialProgress.material_id)
               .filter(UserMaterialProgress.user_id == current_user.user_id,
                       UserMaterialProgress.status == 2,
                       StudyMaterial.subject == subject,
                       StudyMaterial.status == 1).scalar() or 0)
    pct = round(studied * 100.0 / total, 1) if total else 0.0
    return {"studied": studied, "total": total, "percentage": pct}


@router.get("/favorites", summary="我的收藏(登录)")
async def my_favorites(current_user: SysUser = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    rows = (db.query(StudyMaterial, UserMaterialProgress)
            .join(UserMaterialProgress,
                  UserMaterialProgress.material_id == StudyMaterial.material_id)
            .filter(UserMaterialProgress.user_id == current_user.user_id,
                    UserMaterialProgress.is_favorite.is_(True),
                    StudyMaterial.status == 1)
            .order_by(UserMaterialProgress.update_time.desc()).all())
    items = []
    for m, p in rows:
        item = _item_brief(m)
        item["favorite_time"] = p.update_time.isoformat() if p.update_time else None
        items.append(item)
    return {"total": len(rows), "items": items}




# ==================== 读卡奖励（金币 + 成就接线） ====================
READ_COIN = 2          # 每次首次读完一篇
READ_COIN_DAILY_CAP = 20


def _grant_read_rewards(db: Session, user: SysUser, material: StudyMaterial) -> dict:
    """首次读完一篇：发金币（幂等 + 日封顶）并触发成就判定。

    幂等键：coin_record(user_id, source_type='MATERIAL', related_id=material_id)
    """
    from datetime import date, datetime as _dt

    from ..reward.contract import grant_coins, has_grant, sum_granted

    already = None if not has_grant(
        db, user.user_id, source_type="MATERIAL",
        related_id=material.material_id) else True
    coins = 0
    if already is None:
        today = _dt.combine(date.today(), _dt.min.time())
        got = sum_granted(db, user.user_id, source_type="MATERIAL", since=today)
        if got < READ_COIN_DAILY_CAP:
            coins = min(READ_COIN, READ_COIN_DAILY_CAP - int(got))
            grant_coins(db, user, coins, source_type="MATERIAL",
                        related_id=material.material_id,
                        description=f"阅读资料：{material.title}")
            db.commit()          # 金币独立提交：不依赖调用方事务

    unlocked = []
    try:
        from ....services.achievement_service import check_and_grant
        for d in check_and_grant(user.user_id, "material", db) or []:
            # check_and_grant 的返回结构随版本而异：兼容 {achievement: obj} 与扁平字典
            ach = d.get("achievement") if isinstance(d, dict) else None
            name = getattr(ach, "name", None) or (d.get("name") if isinstance(d, dict) else "") or ""
            coins = (getattr(ach, "reward_coins", None)
                     or (d.get("coins") if isinstance(d, dict) else 0) or 0)
            unlocked.append({"name": name, "tier": d.get("tier", 1) if isinstance(d, dict) else 1,
                             "coins": coins})
    except Exception as e:  # 成就失败不影响阅读
        logger.warning("[materials] achievement trigger failed: %s", repr(e))

    return {"coins": coins, "achievements": unlocked}


@router.post("/progress", summary="上报学习进度(登录, UPSERT幂等)")
async def report_progress(body: dict,
                          current_user: SysUser = Depends(get_current_user),
                          db: Session = Depends(get_db)):
    mid = body.get("material_id")
    if not mid:
        raise HTTPException(400, "缺少 material_id")
    try:
        pct = max(0.0, min(float(body.get("progress_percent", 0)), 100.0))
    except (TypeError, ValueError):
        raise HTTPException(400, "progress_percent 非法")
    completed = bool(body.get("completed")) or pct >= 95
    m = db.query(StudyMaterial).filter(
        StudyMaterial.material_id == mid, StudyMaterial.status == 1).first()
    if not m:
        raise HTTPException(404, "资料不存在或已下架")

    old = db.query(UserMaterialProgress).filter(
        UserMaterialProgress.user_id == current_user.user_id,
        UserMaterialProgress.material_id == mid).first()
    first_complete = completed and (old is None or old.status != 2)

    stmt = sqlite_insert(UserMaterialProgress).values(
        user_id=current_user.user_id, material_id=mid,
        status=2 if completed else 1, progress_percent=pct,
        completed_at=datetime.now() if completed else None)
    stmt = stmt.on_conflict_do_update(
        index_elements=["user_id", "material_id"],
        set_={"progress_percent": stmt.excluded.progress_percent,
              "status": stmt.excluded.status,
              "completed_at": stmt.excluded.completed_at})
    db.execute(stmt)
    if first_complete:
        m.study_count = (m.study_count or 0) + 1
        rewards = _grant_read_rewards(db, current_user, m)
    db.commit()
    return {"ok": True, "completed": completed, "progress_percent": pct,
            "rewards": locals().get("rewards", {"coins": 0, "achievements": []})}


@router.post("/{material_id}/favorite", summary="收藏切换(登录)")
async def toggle_favorite(material_id: int,
                          current_user: SysUser = Depends(get_current_user),
                          db: Session = Depends(get_db)):
    m = db.query(StudyMaterial).filter(
        StudyMaterial.material_id == material_id, StudyMaterial.status == 1).first()
    if not m:
        raise HTTPException(404, "资料不存在")
    prog = db.query(UserMaterialProgress).filter(
        UserMaterialProgress.user_id == current_user.user_id,
        UserMaterialProgress.material_id == material_id).first()
    if prog is None:
        prog = UserMaterialProgress(user_id=current_user.user_id,
                                    material_id=material_id)
        db.add(prog)
        new_val = True
    else:
        new_val = not bool(prog.is_favorite)
    prog.is_favorite = new_val
    db.commit()
    return {"is_favorite": new_val}


def _mark_opened(db: Session, user_id: int, material_id: int, *,
                 commit: bool = True) -> bool:
    """记录一次资料打开，返回是否为该用户对该资料的首次打开。

    复用 ``user_material_progress`` 的 ``(user_id, material_id)`` 唯一约束做去重：
    没有进度行说明从未打开过，插入一行作为「已打开」标记并发布事件；
    已有进度行（打开 / 学习 / 收藏任一途径建立）则不再重复发布。
    commit=False 时只 flush，由调用方与事件同事务提交。
    """
    exists = db.query(UserMaterialProgress).filter(
        UserMaterialProgress.user_id == user_id,
        UserMaterialProgress.material_id == material_id).first()
    if exists:
        return False
    db.add(UserMaterialProgress(user_id=user_id, material_id=material_id,
                                status=1, progress_percent=0))
    try:
        db.flush()
    except IntegrityError:
        # 并发下另一个请求先写入：唯一约束兜底，视为非首次
        db.rollback()
        return False
    if commit:
        db.commit()
    return True



# ==================== 个人库（B1：三角色建卡，status=2 私有） ====================
def _own_or_admin(user: SysUser) -> bool:
    return (user.user_type or "") == "admin"


@router.post("/my", summary="建卡进我的库(学生/教师/管理员)")
async def my_create(body: dict,
                    current_user: SysUser = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    """建卡：creator_id 由服务端强制写入；默认 status=2（私有）。

    publish=true 时直接公开（status=1）——Q6 已确认学生建卡免审批。
    """
    data = _validate_material_body(body)
    _finalize_classification(db, data)
    # 需求1（2026-11-26）：原来私有走 status=2，而列表只查 status==1 →
    # 用户"创建完却在列表里找不到"。统一成 status=1 + visibility 区分公开/私有。
    m = StudyMaterial(**data, creator_id=current_user.user_id,
                      owner_id=current_user.user_id,
                      visibility=("public" if body.get("publish") else "private"),
                      status=1)
    db.add(m)
    db.commit()
    db.refresh(m)
    _audit(db, current_user, "my_create", f"material:{m.material_id}", m.title)
    db.commit()
    # E5（2026-11-27）：同时返回 `material_id` 与 `id`，两者同值。
    # 为什么加：其他建卡/上传接口（/my/files、/my/upload）回的字段叫 `material_id`，
    # 而这里只回 `id`，前端两种写法都得兼容（`material_id ?? id`），容易漏。
    # 保留 `id` 是为了不破坏已有调用方，只做**增量**字段。
    return {"id": m.material_id, "material_id": m.material_id, "status": m.status}


CARD_IMAGES_MAX = 2


@router.post("/my/card", summary="学生手动建卡(免审, 保存后立即公开)")
async def my_create_card(
    subject: str = Form(..., description="xingce/shenlun/gongzhuan"),
    card_front: str = Form(..., description="卡片正面（≤120 字）"),
    card_back: str = Form("", description="卡片背面（≤600 字；背面为空时必须配图）"),
    category: str = Form("", description="子类名，留空按文本自动判定"),
    point_id: str = Form("", description="考点ID，留空自动判定"),
    images: Optional[List[UploadFile]] = File(None),
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """学生端「创建卡片」：一次提交文本字段 + 0~2 张配图，**免审批**直接公开。

    与 `/my/upload`（表格批量、进待审队列）的区别：
    - 单张、人工填写，Q6 已确认学生建卡免审批 → `status=1` 立即展示；
    - 配图 1~2 张：第 1 张存 `cover_image`（封面），第 2 张进 `content`（详情附图），
      两张都走 `_safe_image_upload` 的扩展名/魔数/≤5MB 校验；
    - 分类可由前端下拉指定，也可留空走与导入一致的两轮自动分类。
    """
    if subject not in SUBJECTS:
        raise HTTPException(400, "无效科目")

    front = (card_front or "").strip()
    back = (card_back or "").strip()
    if not front:
        raise HTTPException(400, "卡片正面必填")
    _check_card_text(front, back)

    uploads = [f for f in (images or []) if f is not None and (f.filename or "").strip()]
    if len(uploads) > CARD_IMAGES_MAX:
        raise HTTPException(400, f"最多上传 {CARD_IMAGES_MAX} 张配图")
    if not back and not uploads:
        raise HTTPException(400, "卡片背面或配图至少填一个")

    # 配额：与学生批量上传共用同一套限额（当日 50 张 / 累计 500 张）
    today = datetime.now().strftime("%Y-%m-%d")
    today_cards = db.query(func.count(StudyMaterial.material_id)).filter(
        StudyMaterial.creator_id == current_user.user_id,
        func.date(StudyMaterial.create_time) == today,
    ).scalar() or 0
    if today_cards >= STUDENT_UPLOAD_DAILY * 10:
        raise HTTPException(
            429, f"今日已新建 {today_cards} 张，达到上限（{STUDENT_UPLOAD_DAILY * 10} 张），明天再试")
    owned = db.query(func.count(StudyMaterial.material_id)).filter(
        StudyMaterial.creator_id == current_user.user_id,
        StudyMaterial.type == "card",
    ).scalar() or 0
    if owned >= STUDENT_UPLOAD_TOTAL:
        raise HTTPException(429, f"你的资料库已达上限（{STUDENT_UPLOAD_TOTAL} 张）")

    from ....services.material_sanitizer import content_cleaner

    combined = front + back
    content_hash = content_cleaner.calculate_content_hash(combined)
    if db.query(StudyMaterial).filter(
            StudyMaterial.content_hash == content_hash).first():
        raise HTTPException(409, "这张卡片与资料库已有内容重复")

    # 分类收敛：显式优先，留空自动判定；非法候选回退自动分类并回报 warnings
    pid = None
    if (point_id or "").strip():
        try:
            pid = int(str(point_id).strip())
        except (TypeError, ValueError):
            raise HTTPException(400, "考点 ID 必须是整数")
    cls = _resolve_classification(
        db, subject, front, front, back,
        explicit_category=(category or "").strip() or None,
        explicit_point=pid, strict=False)
    data = {"subject": subject, "type": "card", "category": cls.get("category"),
            "point_id": cls.get("point_id"), "title": front, "card_front": front,
            "card_back": back}
    _finalize_classification(db, data)

    # 配图：任一失败整单拒绝，回收本单已落盘文件（避免孤儿图）
    urls, written = [], []
    try:
        for fh in uploads:
            # 合并远端 main 后 MEDIA_STORE_ENABLED 走媒体资产库，必须传 db/user_id
            url = _safe_image_upload(fh, db=db, user_id=current_user.user_id)
            urls.append(url)
            written.append(url)
    except HTTPException:
        for u in written:
            p = UPLOAD_IMG_DIR / _os.path.basename(u)
            try:
                if p.exists():
                    p.unlink()
            except OSError:
                pass
        raise

    content = f'<p><img src="{urls[1]}" alt="卡片配图" /></p>' if len(urls) > 1 else None
    m = StudyMaterial(
        subject=subject, type="card", category=data.get("category"),
        point_id=data.get("point_id"), title=front[:200], card_front=front,
        card_back=back, content=content,
        cover_image=urls[0] if urls else None,
        content_hash=content_hash, status=1, visibility="private", owner_id=current_user.user_id, creator_id=current_user.user_id,
        difficulty=1, read_time=2)
    db.add(m)
    db.commit()
    db.refresh(m)
    _audit(db, current_user, "create", f"material:{m.material_id}",
           f"学生建卡：{front[:30]}")
    db.commit()

    warnings = []
    if cls.get("rejected_category"):
        warnings.append(f"分类「{cls['rejected_category']}」不在本子类词表内，已按内容自动判定")
    # E5（2026-11-27）：与 `/my` 同样补 `material_id`（与 id 同值，增量字段）。
    return {"id": m.material_id, "material_id": m.material_id, "status": m.status,
            "subject": m.subject,
            "title": m.title, "category": m.category, "point_id": m.point_id,
            "cover_image": m.cover_image, "images": urls,
            "warnings": warnings, "note": "已保存并公开展示（免审批）"}


@router.get("/my", summary="我的资料库(含草稿/公开/私有)")
async def my_list(subject: str = "", type: str = "", status: int = -1,
                  page: int = 1, page_size: int = 20,
                  current_user: SysUser = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    q = db.query(StudyMaterial).filter(
        StudyMaterial.creator_id == current_user.user_id,
        StudyMaterial.status >= 0,
    )
    if subject:
        q = q.filter(StudyMaterial.subject == subject)
    if type:
        q = q.filter(StudyMaterial.type == type)
    if status in (0, 1, 2):
        q = q.filter(StudyMaterial.status == status)
    total = q.count()
    page = max(1, page)
    page_size = min(max(1, page_size), 100)
    rows = (q.order_by(StudyMaterial.material_id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    return {"total": total, "page": page, "page_size": page_size,
            "items": [_item_brief(m) for m in rows]}


@router.put("/my/{material_id}", summary="改我自己的卡")
async def my_update(material_id: int, body: dict,
                    current_user: SysUser = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    m = db.query(StudyMaterial).filter(
        StudyMaterial.material_id == material_id,
        StudyMaterial.status >= 0).first()
    if not m:
        raise HTTPException(404, "资料不存在")
    if m.creator_id != current_user.user_id and not _own_or_admin(current_user):
        raise HTTPException(403, "只能修改自己创建的资料")
    data = _validate_material_body(body, partial=True)
    if "category" in data or "point_id" in data:
        subj = data.get("subject") or m.subject
        if "category" in data:
            data["category"] = _validate_category(db, subj, data["category"])
        if "point_id" in data:
            data["point_id"] = _validate_point(db, subj, data["point_id"])
    for k, v in data.items():
        setattr(m, k, v)
    if isinstance(body.get("publish"), bool):
        m.status = 1 if body["publish"] else 2
    db.commit()
    _audit(db, current_user, "my_update", f"material:{material_id}", m.title)
    db.commit()
    return {"ok": True, "status": m.status}


@router.delete("/my/{material_id}", summary="删除我的资料(软删进回收站, 7 天内可恢复)")
async def my_delete(material_id: int,
                    current_user: SysUser = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    """需求3（2026-11-26）：删除 = 进回收站，保留 7 天，期间可恢复。

    ⚠️ 本函数是 `DELETE /my/{material_id}` 的**唯一**实现。2026-11-26 之前这里只有
    软删（`status=-1`），另有同名路由写在文件末尾，FastAPI 按注册顺序匹配 → 末尾那条
    永远不生效，导致 `deleted_at` 恒为 NULL、7 天自动清理永不触发（实测）。
    以后不要再新增同路径同方法的装饰器。
    """
    m = db.query(StudyMaterial).filter(
        StudyMaterial.material_id == material_id,
        StudyMaterial.status >= 0).first()
    if not m:
        raise HTTPException(404, "资料不存在")
    # 本人（creator_id 或 owner_id）或管理员可删
    if (m.creator_id != current_user.user_id
            and getattr(m, "owner_id", None) != current_user.user_id
            and not _own_or_admin(current_user)):
        raise HTTPException(403, "只能删除自己创建的资料")
    m.status = -1
    m.deleted_at = datetime.now()
    _audit(db, current_user, "material_trash", f"material:{material_id}", m.title or "")
    db.commit()
    return {"ok": True, "material_id": material_id, "keep_days": RECYCLE_KEEP_DAYS,
            "deleted_at": _iso_cn(m.deleted_at),
            "note": f"已移入回收站，{RECYCLE_KEEP_DAYS} 天后自动清理"}


@router.post("/admin/cards/batch-image", summary="批量上传卡片配图(≤9张)")
async def batch_image(files: List[UploadFile] = File(...),
                      current_user: SysUser = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    """一次上传多张配图，供「一卡多图」。任一不合格整批拒绝（原子性）。"""
    _require_admin(current_user)
    if not files:
        raise HTTPException(400, "未选择文件")
    if len(files) > 9:
        raise HTTPException(400, "一次最多 9 张图片")
    images = []
    written = []          # B3：本批已落盘 URL，失败时回收
    try:
        for fh in files:
            url = _safe_image_upload(fh, db=db, user_id=current_user.user_id)  # 复用白名单+魔数+uuid 重命名（媒体库需 db）
            images.append({"url": url})
            written.append(url)
    except HTTPException:
        # B3：整批拒绝时回收本批已落盘文件，避免孤儿文件
        for u in written:
            p = UPLOAD_IMG_DIR / _os.path.basename(u)
            try:
                if p.exists():
                    p.unlink()
            except OSError:
                pass
        raise                          # 整批拒绝，不落库
    _audit(db, current_user, "batch_image", f"count:{len(images)}", None)
    db.commit()
    return {"images": images, "count": len(images)}




# ==================== 分享与领取（B2：复制语义） ====================
_SHARE_COPY_FIELDS = ("subject", "type", "category", "title", "summary", "content",
                      "card_front", "card_back", "cover_image", "video_id",
                      "duration", "read_time", "difficulty", "badge", "sort_order")


def _get_share(material_id: int, db: Session):
    return db.query(MaterialShare).filter(
        MaterialShare.material_id == material_id).first()


@router.get("/shared", summary="共享区(可领取的卡片)")
async def shared_list(subject: str = "", type: str = "", page: int = 1,
                      page_size: int = 20,
                      current_user: SysUser = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    q = (db.query(MaterialShare, StudyMaterial)
         .join(StudyMaterial, StudyMaterial.material_id == MaterialShare.material_id)
         .filter(MaterialShare.status == 1, StudyMaterial.status >= 0))
    if subject:
        q = q.filter(StudyMaterial.subject == subject)
    if type:
        q = q.filter(StudyMaterial.type == type)
    total = q.count()
    page = max(1, page)
    page_size = min(max(1, page_size), 100)
    rows = (q.order_by(MaterialShare.share_id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())

    owners = {r[0]: r[1] for r in db.query(SysUser.user_id, SysUser.username)
              .filter(SysUser.user_id.in_({sh.owner_id for sh, _ in rows})).all()} if rows else {}
    adopted = {r[0] for r in db.query(MaterialAdoptLog.share_id)
               .filter(MaterialAdoptLog.user_id == current_user.user_id,
                       MaterialAdoptLog.share_id.in_({sh.share_id for sh, _ in rows})).all()} if rows else []

    items = []
    for sh, m in rows:
        item = _item_brief(m)
        item.update({
            "share_id": sh.share_id,
            "owner_id": sh.owner_id,
            "owner_name": owners.get(sh.owner_id),
            "adopted_count": sh.adopted_count or 0,
            "is_mine": sh.owner_id == current_user.user_id,
            "is_adopted": sh.share_id in adopted,
        })
        items.append(item)
    return {"total": total, "page": page, "page_size": page_size, "items": items}


@router.post("/{material_id}/share", summary="分享卡片到共享区")
async def share_material(material_id: int,
                         current_user: SysUser = Depends(get_current_user),
                         db: Session = Depends(get_db)):
    m = db.query(StudyMaterial).filter(
        StudyMaterial.material_id == material_id,
        StudyMaterial.status >= 0).first()
    if not m:
        raise HTTPException(404, "资料不存在")
    if m.creator_id != current_user.user_id and not _own_or_admin(current_user):
        raise HTTPException(403, "只能分享自己创建的资料")

    sh = _get_share(material_id, db)
    if sh is None:
        sh = MaterialShare(material_id=material_id,
                           owner_id=current_user.user_id, status=1)
        db.add(sh)
    else:
        sh.status = 1
        sh.owner_id = current_user.user_id
    m.status = 1                     # 分享即公开
    db.commit()
    _audit(db, current_user, "share", f"material:{material_id}", m.title)
    db.commit()
    return {"ok": True, "material_id": material_id, "status": 1}


@router.post("/{material_id}/unshare", summary="撤回分享")
async def unshare_material(material_id: int,
                           current_user: SysUser = Depends(get_current_user),
                           db: Session = Depends(get_db)):
    sh = _get_share(material_id, db)
    if not sh or sh.status != 1:
        raise HTTPException(404, "该卡片未在共享区")
    if sh.owner_id != current_user.user_id and not _own_or_admin(current_user):
        raise HTTPException(403, "只能撤回自己分享的资料")
    sh.status = 0
    m = db.query(StudyMaterial).filter(
        StudyMaterial.material_id == material_id).first()
    if m and m.status == 1:
        m.status = 2                 # 回私有
    db.commit()
    _audit(db, current_user, "unshare", f"material:{material_id}", None)
    db.commit()
    return {"ok": True, "material_id": material_id, "status": 0}


@router.post("/{material_id}/adopt", summary="收进我的库(复制一份)")
async def adopt_material(material_id: int,
                         current_user: SysUser = Depends(get_current_user),
                         db: Session = Depends(get_db)):
    sh = _get_share(material_id, db)
    if not sh or sh.status != 1:
        raise HTTPException(404, "该卡片未分享或已撤回")
    src = db.query(StudyMaterial).filter(
        StudyMaterial.material_id == material_id,
        StudyMaterial.status >= 0).first()
    if not src:
        raise HTTPException(404, "源卡片不存在或已删除")
    if src.creator_id == current_user.user_id:
        raise HTTPException(400, "不能领取自己分享的卡片")
    dup = db.query(MaterialAdoptLog).filter(
        MaterialAdoptLog.share_id == sh.share_id,
        MaterialAdoptLog.user_id == current_user.user_id).first()
    if dup:
        raise HTTPException(409, "你已经领取过这张卡片")

    from ....services.material_sanitizer import sanitize_html

    data = {f: getattr(src, f) for f in _SHARE_COPY_FIELDS}
    if data.get("content"):
        data["content"] = sanitize_html(data["content"])   # 源卡可能来自低权限用户
    combined = (data.get("card_front") or "") + (data.get("card_back") or "") + (data.get("content") or "")
    new = StudyMaterial(**data,
                        creator_id=current_user.user_id,
                        status=2,
                        source_material_id=material_id,
                        content_hash=(content_cleaner.calculate_content_hash(combined)
                                      if combined else None))
    db.add(new)
    db.flush()
    db.add(MaterialAdoptLog(share_id=sh.share_id,
                            user_id=current_user.user_id,
                            created_id=new.material_id))
    sh.adopted_count = (sh.adopted_count or 0) + 1
    db.commit()
    _audit(db, current_user, "adopt", f"material:{material_id}",
           f"复制为 {new.material_id}")
    db.commit()
    return {"ok": True, "id": new.material_id, "source_material_id": material_id}



@router.get("/{material_id}", summary="资料详情(游客可访问)")
async def material_detail(material_id: int,
                          current_user: Optional[SysUser] = Depends(get_optional_user),
                          db: Session = Depends(get_db)):
    """资料详情。

    可见性（W2 / 方案 D3，2026-11-09）：
      · 游客 / 学生：只能看 `status==1` 且投放位含资料库的（原来就有的规则）；
      · **教师 / 管理员**：可以看未上架（`status=0`）的草稿，便于"上架前先看一眼"。
        以前教师只能走管理端预览接口，而那个要管理员权限 —— 教师审核前根本看不到内容。
    注意判据用 `user_type` 而不是 `role_level`：教师与学生的 `role_level` 都是 1（实测），
    按 level 判会把教师一起挡掉（`conftest.test_user` 就是 level=1 的学生，别被它骗了）。
    """
    is_staff = bool(current_user and (current_user.user_type or "") in ("teacher", "admin"))
    q = db.query(StudyMaterial).filter(StudyMaterial.material_id == material_id)
    if not is_staff:
        q = q.filter(
            StudyMaterial.status == 1,
            # L1：仅考试页（placement=exam）的资料不进资料库，直连 URL 也按 404 处理，
            # 避免"列表里没有、地址栏能打开"的不一致。
            or_(StudyMaterial.placement.in_(LIBRARY_PLACEMENTS),
                StudyMaterial.placement.is_(None)))
    else:
        # 回收站里的（status=-1）谁都别在详情里看到，避免"看起来还在"
        q = q.filter(StudyMaterial.status >= 0)
    m = q.first()
    if not m:
        raise HTTPException(404, "资料不存在或已下架")
    # 专属资料库（2026-11-25）：私有资料只有 owner / 被发布者 / 管理员能打开；
    # 其他人一律按 404 处理（不暴露"存在但你不能看"）。
    if not _can_view(db, current_user, m):
        raise HTTPException(404, "资料不存在或已下架")

    first_open = False
    if current_user:
        try:
            first_open = _mark_opened(
                db, current_user.user_id, material_id, commit=False
            )
        except Exception as e:  # noqa: BLE001 — 打开记录失败不阻断详情返回
            db.rollback()
            logger.warning("[materials] 记录打开失败 material=%s: %s", material_id, e)

    m.view_count = (m.view_count or 0) + 1

    # F2b：首次打开记录、浏览量、E8 事件同一事务提交。
    if first_open:
        await record_user_action(
            db, current_user.user_id, TRIGGER_MATERIAL_OPENED
        )
    db.commit()

    prog = None
    if current_user:
        prog = db.query(UserMaterialProgress).filter(
            UserMaterialProgress.user_id == current_user.user_id,
            UserMaterialProgress.material_id == material_id).first()

    d = _item_brief(m, prog)
    d.update({"content": m.content or "", "card_back": m.card_back or "",
              "video_url": f"/api/video/{m.video_id}/stream" if m.video_id else ""})
    # L1/L2（2026-11-08）：学生详情补三样，L2 的讲义/试卷抽屉直接渲染，不用再发第二个请求：
    #   · files        —— 原件清单（含 download_url），"下载原件"按钮用；
    #   · placement    —— 前端据此决定是否显示"去考试"；
    #   · doc_meta     —— 讲义的章节/字数（上传时抽取的快照，没有则为 None）。
    # 只读派生，不新增端点；原件下载仍走 /api/materials/files/{id}/download 的鉴权。
    files = []
    try:
        from ....services import material_files as _mf
        files = [dict(_mf.serialize(f),
                      download_url=f"/api/materials/files/{f.file_id}/download",
                      preview_kind=doc_preview.preview_kind(getattr(f, "file_ext", "")))
                 for f in _mf.list_for_material(db, m.material_id)]
    except Exception:  # noqa: BLE001 — 读原件失败不能拖垮详情
        logger.warning("[materials] 详情读取原件清单失败 material=%s", material_id, exc_info=True)

    # P1-A（2026-11-24）：学生端"在线查看"要的三样，与管理员预览同一口径：
    #   · content_html —— 正文 HTML，**服务端已 sanitize**（学生端不再直接 v-html 原始 content）；
    #   · doc          —— 字数/章节/页数（页数取 doc_meta，缺失才现算；不估算）；
    #   · files[].preview_kind —— 前端据此决定这份原件怎么预览（docx / pdf / image）。
    meta = _doc_meta_of(m)
    is_card_like = m.type == "card"
    pages = {"pages": None, "pages_source": None} if is_card_like else _pages_of_material(db, m)
    word_count = meta.get("word_count")
    d.update({
        "files": files,
        "has_files": bool(files),
        "file_count": len(files),
        "placement": _placement_of(m),
        "doc_meta": meta or None,
        "content_html": None if is_card_like else sanitize_html(m.content or ""),
        "doc": {
            "word_count": word_count,
            "word_count_label": doc_outline.human_word_count(word_count),
            "chapter_count": meta.get("chapter_count", 0),
            "chapters": meta.get("chapters", []),
            "pages": pages.get("pages"),
            "pages_source": pages.get("pages_source"),
        },
    })
    return d


# ============================ 管理端（role=admin）============================

import json as _json  # noqa: E402
import hashlib as _hashlib  # noqa: E402
import os as _os  # noqa: E402
import shutil as _shutil  # noqa: E402
import uuid as _uuid  # noqa: E402
from pathlib import Path as _Path  # noqa: E402

# 2026-11-04：File/UploadFile 原在此处延迟导入，但上面的函数签名（第 340/520 行）已经用到它们，
# 在 Python < 3.14（注解立即求值）下会 NameError；已提到文件顶部导入，这里不再重复。

from ....models.models import MaterialImportRecord, SysOperationLog, MaterialFile  # noqa: E402
from ....services.material_sanitizer import sanitize_html  # noqa: E402
from ....services.material_classifier import classifier  # noqa: E402
from ....services.material_deduplicator import deduplicator  # noqa: E402
from ....services.material_sanitizer import content_cleaner  # noqa: E402
from ....services.material_monitor import import_monitor  # noqa: E402
from ....services import material_files  # noqa: E402  B1：原件留档（存储+下载路径）
from ....services import paper_registry  # noqa: E402  C2/C4：试卷↔可作答卷只读桥（避免 library 直接 import ExamPaper）
from ....services import doc_outline  # noqa: E402  C1：讲义大纲（字数/章节）
from ....services import doc_preview  # noqa: E402  P1-b：预览页数/docx→HTML/PDF 页图
from ....services import material_paper_link  # noqa: E402  P1：上传即建卷（资料→可作答卷）
from ....services.material_paper_sync import EXAM_PLACEMENTS  # noqa: E402  P1：考试相关投放位
from ....core.config import settings  # noqa: E402
from ....services import media_service  # noqa: E402

# 上传目录跟随 `settings.UPLOAD_DIR`（B1 修正）。
# 原来写死 `"uploads/..."`：一旦部署换了上传根目录（或被测试指到临时目录）就会"
# 写到另一个地方"，且与 `/uploads` 静态挂载（用 settings.UPLOAD_DIR）口径不一致。
# 实测背景：本机仓库在 OneDrive 里，写 `uploads/materials/tmp` 偶尔会被同步/杀软卡 30s，
# 测试把这个根目录指到临时盘即可彻底摆脱（见 tests/conftest.py）。
UPLOAD_IMG_DIR = _Path(settings.UPLOAD_DIR) / "materials" / "images"
UPLOAD_TMP_DIR = _Path(settings.UPLOAD_DIR) / "materials" / "tmp"

MAGIC_BYTES = {
    ".png": b"\x89PNG",
    ".jpg": b"\xff\xd8\xff",
    ".jpeg": b"\xff\xd8\xff",
    ".webp": b"RIFF",
    ".docx": b"PK\x03\x04",
    ".xlsx": b"PK\x03\x04",
    ".pdf": b"%PDF",
}


# ==================== 文件校验（Task 12）====================

ALLOWED_UPLOAD_EXT = {".docx", ".xlsx", ".pdf", ".jpg", ".jpeg", ".png", ".mp4", ".zip", ".rar"}
MAX_FILE_SIZE = 200 * 1024 * 1024  # 200MB


def _validate_file_upload(file: UploadFile, content: bytes) -> list:
    """校验上传文件，返回错误列表（空=通过）。"""
    errors = []
    if len(content) > MAX_FILE_SIZE:
        errors.append(f"文件大小超过限制（最大 {MAX_FILE_SIZE // 1024 // 1024}MB）")
    ext = _os.path.splitext(file.filename or "")[1].lower()
    if ext not in ALLOWED_UPLOAD_EXT:
        errors.append(f"不支持的文件格式: {ext}")
    magic = MAGIC_BYTES.get(ext)
    if magic and not content.startswith(magic):
        errors.append("文件实际格式与扩展名不符")
    return errors


def _safe_file_upload(file: UploadFile) -> tuple:
    """安全上传：校验 + 写临时文件，返回 (tmp_path, ext)。"""
    content = file.file.read()
    file.file.seek(0)
    errors = _validate_file_upload(file, content)
    if errors:
        raise HTTPException(400, "; ".join(errors))
    UPLOAD_TMP_DIR.mkdir(parents=True, exist_ok=True)
    ext = _os.path.splitext(file.filename or "")[1].lower()
    tmp_name = f"{_uuid.uuid4().hex}{ext}"
    tmp_path = UPLOAD_TMP_DIR / tmp_name
    tmp_path.write_bytes(content)
    return str(tmp_path), ext


def _staff_or_owner_gate(user: SysUser):
    """档 1（2026-11-26）：管理端资料接口对**老师**开放，但限本人资料。

    · admin → 全量（行为与改造前完全一致）；
    · teacher → 进入后可读/可改，但每条都要过 `_owner_ok()`；
    · 其他角色 → 403（学生仍走自己的 `/my/*` 链路）。
    """
    if user is None:
        raise HTTPException(401, "请先登录")
    ut = getattr(user, "user_type", "") or ""
    if ut not in ("admin", "teacher"):
        raise HTTPException(403, "需要管理员或老师权限")
    return ut


def _is_admin(user: SysUser) -> bool:
    return (getattr(user, "user_type", "") or "") == "admin"


def _owner_ok(user: SysUser, material) -> bool:
    """老师只能碰自己的资料；管理员不受限。"""
    if _is_admin(user):
        return True
    uid = user.user_id
    return getattr(material, "owner_id", None) == uid or getattr(material, "creator_id", None) == uid


def _owner_scope(q, user: SysUser):
    """列表查询：老师只出自己创建的/归属自己的行。"""
    if _is_admin(user):
        return q
    uid = user.user_id
    return q.filter(or_(StudyMaterial.owner_id == uid, StudyMaterial.creator_id == uid))


def _type_id_of(q: dict) -> int:
    """解析结果 → 题库 `question_type.type_id`（1=单选题 / 2=多选题）。

    D8（2026-11-28 实测 2025 广东卷）：建题处原来一律写死 `type_id=1`（注释还写着
    "多选暂按单选存"），于是 24 道多选题入库成单选 → 多字母答案被标"题型冲突"、
    学生端按单选判分（多选只选一个也算对）。现在按解析出的题型落库。
    """
    t = str((q or {}).get("type") or "")
    if "多选" in t or "多项" in t or "不定项" in t:
        return 2
    return 1


def _require_admin(user: SysUser):
    """SysUser 的角色字段是 user_type（student/teacher/admin），非 role。"""
    if user is None or getattr(user, "user_type", "") != "admin":
        raise HTTPException(403, "需要管理员权限")


def _audit(db: Session, user: SysUser, action: str, target: str, detail: str = ""):
    """写审计日志。字段名对照 models.SysOperationLog 真实定义（models.py:793）。
    操作类型与模块名统一中文化，保证日志界面无英文。"""
    action_cn = {
        "create": "新建资料",
        "update": "编辑资料",
        "delete": "删除资料",
        "status": "状态变更",
        "upload_image": "上传图片",
        "upload_file": "上传原件",
        "import_confirm": "导入入库",
        "batch_create": "批量创建",
        "batch_delete": "批量删除",
        "restore": "恢复资料",
        # A2（2026-11-08）：试卷资料 → 可作答卷
        "ensure_paper": "生成可作答卷",
        "paper_backfill": "试卷补录",
        # P1（2026-11-09）：上传即建卷（自动触发；跳过时也记一笔原因）
        "auto_create_paper": "自动建卷",
        # P3（2026-11-09）：上传即导题
        "paper_parse": "解析导题",
        "paper_import": "确认入库",
        "paper_parse_discard": "放弃导题",
        # P4（2026-11-09）：答案上传
        "answer_parse": "解析答案",
        "answer_apply": "写入答案",
        "answer_discard": "放弃答案",
    }.get(action, action)
    try:
        db.add(SysOperationLog(
            user_id=user.user_id,
            user_name=getattr(user, "username", None) or getattr(user, "real_name", ""),
            operation_type=action_cn,
            module_name="资料管理",
            # 操作描述优先用中文 detail，缺失时回退到中文动作名，
            # 避免泄漏英文 target（URL 路径 / material:123 / created=1 等）
            operation_desc=detail or action_cn,
            request_method="",
            request_url=f"/api/materials/{target}",
            ip_address="",
        ))
    except Exception as e:  # 审计失败不阻断业务
        logger.warning("[materials] audit log failed: %s", e)


def _paper_sync_payload(sync: dict | None) -> dict | None:
    """P5：把 `material_paper_sync` 的结果裁成对外回包的 `paper_sync` 字段。

    只暴露前端/测试需要的 6 个键；内部键（enabled/note）不进响应体。
    """
    if not sync:
        return None
    return {key: sync.get(key) for key in
            ("paper_id", "paper_code", "before", "after", "changed", "skipped")}


def _safe_image_upload(file: UploadFile, db: Session | None = None,
                       user_id: int | None = None) -> str:
    ext = _os.path.splitext(file.filename or "")[1].lower()
    if ext not in (".png", ".jpg", ".jpeg", ".webp"):
        raise HTTPException(400, "仅支持 png/jpg/webp 图片")
    content = file.file.read()
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(400, "图片不能超过 5MB")
    magic = MAGIC_BYTES.get(".jpg" if ext == ".jpeg" else ext)
    if magic and not content.startswith(magic):
        raise HTTPException(400, "文件实际格式与扩展名不符")

    if settings.MEDIA_STORE_ENABLED:
        if db is None:
            raise HTTPException(500, "媒体存储缺少数据库会话")
        try:
            asset = media_service.store_bytes(
                db, content, kind="material_image",
                original_name=file.filename or f"image{ext}",
                created_by=user_id, max_bytes=5 * 1024 * 1024,
            )
        except media_service.MediaTooLarge:
            raise HTTPException(400, "图片不能超过 5MB")
        except media_service.MediaValidationError as exc:
            raise HTTPException(400, str(exc))
        except media_service.ObjectStoreUnavailable:
            raise HTTPException(503, "图片存储暂不可用，请稍后重试")
        return f"/media/{asset.asset_id}"

    UPLOAD_IMG_DIR.mkdir(parents=True, exist_ok=True)
    name = f"{_uuid.uuid4().hex}{ext}"
    (UPLOAD_IMG_DIR / name).write_bytes(content)
    return f"/uploads/materials/images/{name}"


@router.post("/admin/upload/image", summary="上传封面/文章插图(管理员)")
async def upload_image(file: UploadFile = File(...),
                       purpose: str = Query("inline", description="cover|inline"),
                       current_user: SysUser = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    _require_admin(current_user)
    # 合并解冲突（2026-11-04）：保留远端的 db/user_id 入参（图片落库/审计能力），
    # 同时保留本地审计 target 里带 purpose 的口径，便于区分 cover / inline。
    url = _safe_image_upload(file, db=db, user_id=current_user.user_id)
    _audit(db, current_user, "upload_image", f"{purpose}:{url}")
    db.commit()
    return {"url": url, "purpose": purpose}


def _validate_material_body(body: dict, partial: bool = False) -> dict:
    keys = ("subject", "type", "category", "point_id", "title", "summary", "content",
            "card_front", "card_back", "cover_image", "video_id",
            "duration", "read_time", "difficulty", "badge", "sort_order")
    data = {k: body.get(k) for k in keys}
    if not partial:
        if data["subject"] not in SUBJECTS:
            raise HTTPException(400, "无效科目")
        if data["type"] not in TYPES:
            raise HTTPException(400, "无效类型")
        if not (data["title"] or "").strip():
            raise HTTPException(400, "标题必填")
        if data["type"] == "card" and not (data["card_front"] or "").strip():
            raise HTTPException(400, "卡片正面内容必填")
        _check_card_text(data.get("card_front"), data.get("card_back"))
        if data["content"]:
            data["content"] = sanitize_html(data["content"])
    elif data.get("content"):
        data["content"] = sanitize_html(data["content"])
    return {k: v for k, v in data.items() if v is not None}


def _material_content_hash(data: dict) -> str:
    """给「建资料 / 批量建资料」算内容哈希（W2 去重口径，2026-11-09）。

    与卡片建卡、文章入库同口径（`content_cleaner.calculate_content_hash`）：
      · 卡片：正面 + 背面（卡片的价值全在这两段）；
      · 其它类型：正文 content，正文为空时退化成 标题 + 摘要（否则所有空正文资料哈希相同）。
    算不出来（全空）返回空串 → 调用方跳过去重，不要因为"算不出"就把人挡住。
    """
    from ....services.material_sanitizer import content_cleaner

    if (data.get("type") or "") == "card":
        raw = f"{data.get('card_front') or ''}{data.get('card_back') or ''}"
    else:
        raw = (data.get("content") or "") or (f"{data.get('title') or ''}{data.get('summary') or ''}")
    if not (raw or "").strip():
        return ""
    return content_cleaner.calculate_content_hash(raw)


# ========== B：卡片文本格式校验 + 关键词自动分类（专利主张 (3) 的落地部件） ==========
CARD_FRONT_MAX = 120
CARD_BACK_MAX = 600
_DANGEROUS_TAGS = ("<script", "<iframe", "<object", "<embed", "<style")


def _check_card_text(front, back) -> None:
    """卡片文本格式校验：长度上限 + 禁止脚本类标签。不合规直接 400。"""
    for label, val, cap in (("卡片正面", front, CARD_FRONT_MAX),
                            ("卡片背面", back, CARD_BACK_MAX)):
        if not val:
            continue
        if len(val) > cap:
            raise HTTPException(400, f"{label}超过 {cap} 字（当前 {len(val)} 字）")
        low = str(val).lower()
        for tag in _DANGEROUS_TAGS:
            if tag in low:
                raise HTTPException(400, f"{label}含不允许的标签（script/iframe/object/embed/style）")


def _auto_classify(db, subject, title, front, back):
    """按 material_classification_rules 判定子类；无匹配返回 None。

    匹配策略（v2）：标题优先 + 命中数计分。
    - 第一轮只比标题：标题里的词最能代表这张卡讲什么；
    - 第二轮才比「标题+正面+背面」：避免正文里的偶发词（如「辨词义」）把卡带偏；
    - 同一轮内按命中数排序，命中数相同再比 priority。
    """
    from ....models.models import MaterialClassificationRule  # 局部导入

    title = title or ""
    whole = " ".join(x for x in (title, front, back) if x)
    if not whole.strip():
        return None

    rules = (db.query(MaterialClassificationRule)
             .filter(MaterialClassificationRule.enabled == 1,
                     MaterialClassificationRule.rule_type == "keyword")
             .order_by(MaterialClassificationRule.priority.desc()).all())
    if not rules:
        return None

    def _cfg(r):
        try:
            c = r.rule_config or {}
            if isinstance(c, str):
                c = _json.loads(c)
            return c if isinstance(c, dict) else None
        except Exception:
            return None

    def _hits(cfg, text):
        kws = [k for k in (cfg.get("keywords") or []) if k]
        return sum(1 for k in kws if k in text)

    # 第一轮：只看标题
    best, best_key = None, (0, 0)
    for r in rules:
        cfg = _cfg(r)
        if not cfg or (cfg.get("subject") and cfg["subject"] != subject):
            continue
        h = _hits(cfg, title)
        if h <= 0:
            continue
        key = (h, r.priority or 0)
        if key > best_key:
            best, best_key = cfg.get("category"), key

    # 第二轮：标题未命中时，再看全文
    if not best:
        for r in rules:
            cfg = _cfg(r)
            if not cfg or (cfg.get("subject") and cfg["subject"] != subject):
                continue
            h = _hits(cfg, whole)
            if h <= 0:
                continue
            key = (h, r.priority or 0)
            if key > best_key:
                best, best_key = cfg.get("category"), key

    return best


def _resolve_card_category(db, subject, front, back, explicit=None):
    """卡片分类三级优先：显式分类（表格分类列/请求体）> 关键词自动分类 > 空。

    导入场景里 title 就是卡片正面（import_confirm 用 card_front 当 title），
    因此标题优先的匹配策略等价于「先看正面，再看正+背面」。
    """
    if explicit:
        return _validate_category(db, subject, explicit)
    return _auto_classify(db, subject, front, front, back)


# ========== B2：分类法三层贯通（子类词表 → 考点 → 资料）==========
# 2026-10-30 实测：sub_categories 16 条（行测 8 / 申论 5 / 公专 3），
# knowledge_point 94 条（level=2、parent_id=0，是**扁平考点表**），
# 但 study_material 只挂子类、考点层没有任何资料；category 也从未校验过词表，
# 于是出现「方法技巧」这类游离类目（行测 12 张卡）。
# 这里补上第三层：point_id 落库 + 两级自动分类 + 子类词表校验。
SUBJECT_IDS = taxonomy.SUBJECT_IDS


def _category_names(db, subject) -> List[str]:
    return taxonomy.category_names(db, subject)


def _validate_category(db, subject, category):
    """分类必须是 sub_categories 里的合法子类；非法 → 400 并提示最近词。"""
    cat = (category or "").strip()
    if not cat:
        return None
    names = _category_names(db, subject)
    if not names or cat in names:
        # 词表空（新科目尚未配置）时不阻断，保持向前兼容
        return cat
    import difflib
    close = difflib.get_close_matches(cat, names, n=1, cutoff=0.3)
    hint = (f"是否想用「{close[0]}」？" if close else "可选：" + "、".join(names))
    raise HTTPException(400, f"分类「{cat}」不在 {subject} 的子类词表内，{hint}")


def _point_map(db, subject) -> dict:
    """考点名 → KnowledgePoint 行（经 catalog 契约）。"""
    return taxonomy.point_map(db, subject)


def _validate_point(db, subject, point_id) -> int:
    try:
        pid = int(point_id)
    except (TypeError, ValueError):
        raise HTTPException(400, "point_id 必须是整数")
    if not taxonomy.point_belongs_to(db, subject, pid):
        raise HTTPException(400, f"考点 {pid} 不在 {subject} 的考点表内")
    return pid


def _point_row(db, subject, point_id):
    return taxonomy.point_by_id(db, subject, point_id)


def _point_id_by_name(db, subject, name):
    return taxonomy.point_id_by_name(db, subject, name)


def _category_of_point(db, subject, point_id) -> Optional[str]:
    return taxonomy.category_of_point(db, subject, point_id)


def _auto_classify_ex(db, subject, title, front, back):
    """两级自动分类：子类 + 考点。

    规则形态（material_classification_rules.rule_config）：
        {"subject": "xingce", "category": "判断推理", "keywords": [...]}          # 子类级
        {"subject": "xingce", "category": "判断推理", "point": "图形推理",
         "keywords": [...]}                                                      # 考点级

    计分沿用 v2：标题优先 → 全文兜底；同级内 (命中数, priority) 取大。
    返回 {'category', 'point_name', 'point_id'} 或 None。
    """
    from ....models.models import MaterialClassificationRule  # 局部导入

    title = title or ""
    whole = " ".join(x for x in (title, front, back) if x)
    if not whole.strip():
        return None

    rules = (db.query(MaterialClassificationRule)
             .filter(MaterialClassificationRule.enabled == 1,
                     MaterialClassificationRule.rule_type == "keyword")
             .order_by(MaterialClassificationRule.priority.desc()).all())
    if not rules:
        return None

    def _cfg(r):
        try:
            c = r.rule_config or {}
            if isinstance(c, str):
                c = _json.loads(c)
            return c if isinstance(c, dict) else None
        except Exception:
            return None

    cfgs = [(r, _cfg(r)) for r in rules]
    cfgs = [(r, c) for r, c in cfgs
            if c and (not c.get("subject") or c["subject"] == subject)]

    def _hits(cfg, text):
        return sum(1 for k in (cfg.get("keywords") or []) if k and k in text)

    best_cat, best_cat_key = None, (0, 0)
    best_pt, best_pt_key, best_pt_cat = None, (0, 0), None

    # 第一轮：只看标题（标题最能代表这张卡讲什么）
    for r, cfg in cfgs:
        h = _hits(cfg, title)
        if h <= 0:
            continue
        key = (h, r.priority or 0)
        if cfg.get("category") and key > best_cat_key:
            best_cat, best_cat_key = cfg["category"], key
        if cfg.get("point") and key > best_pt_key:
            best_pt, best_pt_key, best_pt_cat = cfg["point"], key, cfg.get("category")

    # 第二轮：标题未命中的那一级，用全文兜底
    if not best_cat or not best_pt:
        for r, cfg in cfgs:
            h = _hits(cfg, whole)
            if h <= 0:
                continue
            key = (h, r.priority or 0)
            if not best_cat and cfg.get("category") and key > best_cat_key:
                best_cat, best_cat_key = cfg["category"], key
            if not best_pt and cfg.get("point") and key > best_pt_key:
                best_pt, best_pt_key, best_pt_cat = cfg["point"], key, cfg.get("category")

    if not best_cat and not best_pt:
        return None

    out = {"category": best_cat, "point_name": best_pt, "point_id": None}
    if best_pt:
        out["point_id"] = _point_id_by_name(db, subject, best_pt)
        if not out["category"] and best_pt_cat:
            out["category"] = best_pt_cat
        if not out["category"] and out["point_id"]:
            out["category"] = _category_of_point(db, subject, out["point_id"])
    return out


def _resolve_classification(db, subject, title, front, back,
                            explicit_category=None, explicit_point=None,
                            strict: bool = True) -> dict:
    """分类收敛：显式 > 自动；返回 {'category','point_id','point_name'}。

    strict=True（交互式建卡/改卡）：显式分类不在词表内 → 400，让用户当场改；
    strict=False（批量导入）：非法显式分类不中断，回退自动分类并在
    `rejected_category` 里回报，由调用方写进行级 warnings。
    """
    out = {"category": None, "point_id": None, "point_name": None,
           "rejected_category": None}
    if explicit_point not in (None, ""):
        try:
            out["point_id"] = _validate_point(db, subject, explicit_point)
        except HTTPException:
            if strict:
                raise
            out["rejected_point"] = explicit_point
        if out["point_id"]:
            row = _point_row(db, subject, out["point_id"])
            out["point_name"] = (row.point_name or "").strip() if row else None
    if explicit_category:
        try:
            out["category"] = _validate_category(db, subject, explicit_category)
        except HTTPException:
            if strict:
                raise
            out["rejected_category"] = (explicit_category or "").strip()

    if not (out["category"] and out["point_id"]):
        auto = _auto_classify_ex(db, subject, title, front, back)
        if auto:
            out["category"] = out["category"] or auto.get("category")
            out["point_id"] = out["point_id"] or auto.get("point_id")
            out["point_name"] = out["point_name"] or auto.get("point_name")

    if out["point_id"] and not out["point_name"]:
        row = _point_row(db, subject, out["point_id"])
        out["point_name"] = (row.point_name or "").strip() if row else None
    if out["point_id"] and not out["category"]:
        out["category"] = _category_of_point(db, subject, out["point_id"])
    return out


def _finalize_classification(db, data: dict) -> dict:
    """建卡/建资料前统一收敛分类字段（原地改 data）。"""
    subject = data.get("subject")
    resolved = _resolve_classification(
        db, subject,
        data.get("title"), data.get("card_front") or data.get("title"),
        data.get("card_back") or data.get("content"),
        explicit_category=data.get("category"), explicit_point=data.get("point_id"))
    if resolved.get("category"):
        data["category"] = resolved["category"]
    if resolved.get("point_id"):
        data["point_id"] = resolved["point_id"]

    # F2 未分类兜底：两级自动分类都没命中时，落到该科目第一个子类并留痕，
    # 避免「分类为空」的卡进库（空分类会让筛选、统计、按考点推荐全部失效）。
    if not data.get("category"):
        names = _category_names(db, subject)
        if names:
            data["category"] = names[0]
            logger.warning("[materials] 分类兜底 material title=%r subject=%s -> %s",
                           (data.get("title") or "")[:40], subject, names[0])
    return data



# ============ 分类规则后台维护（管理员，4 端点） ============
_RULE_SUBJECTS = ("xingce", "shenlun", "gongzhuan")


def _rule_cfg(r) -> dict:
    """rule_config 取成 dict（JSON 列可能是 dict，也可能是历史字符串）。"""
    cfg = r.rule_config or {}
    if isinstance(cfg, str):
        try:
            cfg = _json.loads(cfg)
        except Exception:
            cfg = {}
    return cfg if isinstance(cfg, dict) else {}


def _rule_to_dict(r) -> dict:
    cfg = _rule_cfg(r)
    return {
        "id": r.rule_id,
        "name": r.rule_name,
        "type": r.rule_type,
        "subject": cfg.get("subject"),
        "category": cfg.get("category"),
        "keywords": cfg.get("keywords") or [],
        "priority": r.priority or 0,
        "enabled": int(r.enabled or 0),
        "created_at": str(r.created_at) if getattr(r, "created_at", None) else None,
    }


def _validate_rule_body(body: dict, partial: bool = False) -> dict:
    """校验规则入参：名称唯一、科目合法、分类非空、关键词不能为空列表。"""
    name = (body.get("name") or body.get("rule_name") or "").strip()
    type_ = (body.get("type") or body.get("rule_type") or "keyword").strip()
    subject = (body.get("subject") or "").strip()
    category = (body.get("category") or "").strip()
    keywords = body.get("keywords")
    priority = body.get("priority")
    enabled = body.get("enabled")

    if not partial or name:
        if not name:
            raise HTTPException(400, "规则名称必填")
        if len(name) > 100:
            raise HTTPException(400, "规则名称超过 100 字")
    if type_ not in ("keyword",):
        raise HTTPException(400, "目前仅支持 keyword 类型规则")
    if not partial or subject:
        if subject and subject not in _RULE_SUBJECTS:
            raise HTTPException(400, "无效科目（xingce/shenlun/gongzhuan）")
    if not partial or category:
        if not category:
            raise HTTPException(400, "目标分类（category）必填")
    if not partial or keywords is not None:
        if not isinstance(keywords, list) or not keywords:
            raise HTTPException(400, "关键词至少 1 个（数组）")
        cleaned = []
        for k in keywords:
            k = str(k or "").strip()
            if not k:
                raise HTTPException(400, "关键词不能包含空字符串")
            if len(k) > 30:
                raise HTTPException(400, f"关键词过长（≤30 字）：{k[:10]}…")
            cleaned.append(k)
        keywords = cleaned
    if priority is not None:
        try:
            priority = int(priority)
        except (TypeError, ValueError):
            raise HTTPException(400, "priority 必须是整数")
        if not (0 <= priority <= 100):
            raise HTTPException(400, "priority 取值范围 0–100")

    out = {"name": name, "type": type_}
    if subject or not partial:
        out["subject"] = subject
    if category:
        out["category"] = category
    if keywords is not None:
        out["keywords"] = keywords
    if priority is not None:
        out["priority"] = priority
    if enabled is not None:
        out["enabled"] = 1 if enabled else 0
    return out


def _rule_config_of(data: dict) -> str:
    cfg = {}
    if data.get("subject"):
        cfg["subject"] = data["subject"]
    if data.get("category"):
        cfg["category"] = data["category"]
    if data.get("keywords") is not None:
        cfg["keywords"] = data["keywords"]
    return _json.dumps(cfg, ensure_ascii=False)


@router.get("/admin/rules", summary="分类规则列表(管理员)")
async def admin_rule_list(page: int = Query(1, ge=1),
                          page_size: int = Query(20, ge=1, le=200),
                          enabled: int = Query(-1),
                          keyword: str = Query(""),
                          current_user: SysUser = Depends(get_current_user),
                          db: Session = Depends(get_db)):
    _require_admin(current_user)
    from ....models.models import MaterialClassificationRule  # 局部导入

    q = db.query(MaterialClassificationRule)
    if enabled in (0, 1):
        q = q.filter(MaterialClassificationRule.enabled == enabled)
    if keyword.strip():
        q = q.filter(MaterialClassificationRule.rule_name.like(f"%{keyword.strip()}%"))
    total = q.count()
    rows = (q.order_by(MaterialClassificationRule.priority.desc(),
                       MaterialClassificationRule.rule_id.asc())
            .offset((page - 1) * page_size).limit(page_size).all())
    return {"total": total, "items": [_rule_to_dict(r) for r in rows]}


@router.post("/admin/rules", summary="新增分类规则(管理员)")
async def admin_rule_create(body: dict,
                            current_user: SysUser = Depends(get_current_user),
                            db: Session = Depends(get_db)):
    _require_admin(current_user)
    from ....models.models import MaterialClassificationRule

    data = _validate_rule_body(body)
    exists = (db.query(MaterialClassificationRule)
              .filter(MaterialClassificationRule.rule_name == data["name"]).first())
    if exists:
        raise HTTPException(409, f"规则名称已存在：{data['name']}")
    r = MaterialClassificationRule(
        rule_name=data["name"], rule_type=data["type"],
        rule_config=_rule_config_of(data),
        priority=data.get("priority", 50),
        enabled=data.get("enabled", 1))
    db.add(r)
    db.commit()
    db.refresh(r)
    _audit(db, current_user, "rule_create", f"rule:{r.rule_id}", r.rule_name)
    db.commit()
    return _rule_to_dict(r)


@router.put("/admin/rules/{rule_id}", summary="更新分类规则(管理员)")
async def admin_rule_update(rule_id: int, body: dict,
                            current_user: SysUser = Depends(get_current_user),
                            db: Session = Depends(get_db)):
    _require_admin(current_user)
    from ....models.models import MaterialClassificationRule

    r = (db.query(MaterialClassificationRule)
         .filter(MaterialClassificationRule.rule_id == rule_id).first())
    if not r:
        raise HTTPException(404, "规则不存在")
    data = _validate_rule_body(body, partial=True)

    if data.get("name") and data["name"] != r.rule_name:
        dup = (db.query(MaterialClassificationRule)
               .filter(MaterialClassificationRule.rule_name == data["name"],
                       MaterialClassificationRule.rule_id != rule_id).first())
        if dup:
            raise HTTPException(409, f"规则名称已存在：{data['name']}")
        r.rule_name = data["name"]
    if data.get("type"):
        r.rule_type = data["type"]
    merged = dict(_rule_cfg(r))
    for k in ("subject", "category", "keywords"):
        if k in data:
            merged[k] = data[k]
    r.rule_config = _json.dumps(merged, ensure_ascii=False)
    if "priority" in data:
        r.priority = data["priority"]
    if "enabled" in data:
        r.enabled = data["enabled"]
    db.commit()
    db.refresh(r)
    _audit(db, current_user, "rule_update", f"rule:{rule_id}", r.rule_name)
    db.commit()
    return _rule_to_dict(r)


@router.patch("/admin/rules/{rule_id}/toggle", summary="启用/停用分类规则(管理员)")
async def admin_rule_toggle(rule_id: int, body: dict,
                            current_user: SysUser = Depends(get_current_user),
                            db: Session = Depends(get_db)):
    _require_admin(current_user)
    from ....models.models import MaterialClassificationRule

    r = (db.query(MaterialClassificationRule)
         .filter(MaterialClassificationRule.rule_id == rule_id).first())
    if not r:
        raise HTTPException(404, "规则不存在")
    enabled = body.get("enabled")
    if enabled is None:
        enabled = 0 if int(r.enabled or 0) == 1 else 1
    r.enabled = 1 if enabled else 0
    db.commit()
    _audit(db, current_user, "rule_toggle", f"rule:{rule_id}",
           f"{r.rule_name} enabled={r.enabled}")
    db.commit()
    return {"id": rule_id, "enabled": int(r.enabled)}


def _doc_meta_of(m) -> dict:
    """读取讲义大纲快照（C1）；空/损坏都返回 `{}`，调用方按"没有大纲"处理。"""
    return doc_outline.loads(getattr(m, "doc_meta", None)) or {}


def _pages_of_material(db, m) -> dict:
    """页数口径（Q7 只要准确值、不估算；D1 裁定 2026-11-24 后改过一次）。

    取值顺序：
      1. `doc_meta.pages`（回填/上次预览已算好 → **换机器、推远端都能直接显示**）；
      2. 现算一次并**回写 doc_meta**：pdf 用 PyPDF2 数页；docx 先 LibreOffice 真实排版，
         失败才回落 `docProps/app.xml`（该字段实测被 WPS 写成模板固定值，只能兜底）；
      3. 都拿不到 → pages=None（前端显示「页数未记录」，绝不显示估算值）。
    """
    meta = _doc_meta_of(m)
    if meta.get("pages"):
        return {"pages": meta.get("pages"), "pages_source": meta.get("pages_source")}
    files = material_files.list_for_material(db, m.material_id)
    primary = None
    for f in files:
        if (getattr(f, "role", "") or "") == "primary":
            primary = f
            break
    if primary is None and files:
        primary = files[0]
    if primary is None:
        return {"pages": None, "pages_source": None}
    try:
        p = material_files.resolve_abs_path(primary)
    except FileNotFoundError:
        return {"pages": None, "pages_source": None}
    pages, source = doc_preview.doc_pages_with_fallback(p, primary.file_ext)
    if pages:
        meta["pages"] = pages
        meta["pages_source"] = source
        try:
            m.doc_meta = doc_outline.dumps(meta) if hasattr(doc_outline, "dumps") else json.dumps(meta, ensure_ascii=False)
            db.add(m)
            db.commit()
        except Exception:
            db.rollback()
    return {"pages": pages, "pages_source": source or None}


def _paper_meta_for_filter(m) -> dict:
    """C3：筛选用的元数据 = `paper_meta` 订正 > 文件名解析。与预览同一口径。"""
    from ....services import paper_meta_edit
    return paper_meta_edit.merge_meta(m)


def _match_paper_filters(m, year, region, book_kind) -> bool:
    """试卷三维筛选：年份 / 地区（code 或中文名都收）/ 卷别。

    口径与预览一致（订正压过解析）。**非试卷类**在带试卷筛选时统一排除——
    请求里既然问了"2019 年的试卷"，卡片/讲义就不该出现。
    """
    if getattr(m, "type", "") != "paper":
        return False
    meta = _paper_meta_for_filter(m)
    if year is not None and meta.get("year") != year:
        return False
    if region:
        want = region.strip().upper()
        codes = {(meta.get("region_code") or "").upper(),
                 (meta.get("region_name") or "")}
        if want not in {c for c in codes if c}:
            return False
    if book_kind:
        if (meta.get("book_kind") or "").upper() != book_kind.strip().upper():
            return False
    return True

@router.get("/admin/list", summary="管理列表(含下架)")
async def admin_list(subject: Optional[str] = Query(None),
                     type: Optional[str] = Query(None),
                     status: Optional[int] = Query(None),
                     page: int = Query(1, ge=1),
                     page_size: int = Query(20, ge=1, le=100),
                     current_user: SysUser = Depends(get_current_user),
                     keyword: str = Query(""),
                     created_within: Optional[str] = Query(
                         None, pattern="^(7d|30d)$",
                         description="最近 7/30 天（滚动窗口：create_time >= now - N 天）"),
                     order: str = Query("id_desc", pattern="^(id_desc|id_asc|created_desc|created_asc)$",
                                        description="id_desc(默认,按列表时间倒序) / id_asc / created_desc / created_asc"),
                     publisher_id: Optional[int] = Query(None, description="只看某个发布者"),
                     paper_year: Optional[int] = Query(
                         None, ge=1900, le=2100,
                         description="C3：试卷年份（订正优先于文件名解析）"),
                     region: Optional[str] = Query(
                         None, description="C3：试卷地区，地区代码（BJ）或中文（北京）"),
                     book_kind: Optional[str] = Query(
                         None, description="C3：试卷卷别 T=题本 / A=答案 / J=解析"),
                     db: Session = Depends(get_db)):
    _staff_or_owner_gate(current_user)
    q = db.query(StudyMaterial)
    q = _owner_scope(q, current_user)
    if subject:
        q = q.filter(StudyMaterial.subject == subject)
    if type:
        q = q.filter(StudyMaterial.type == type)
    if status is not None:
        q = q.filter(StudyMaterial.status == status)
    else:
        # 口径（2026-11-07 修正，裁定 A）：不传 status 时**排除软删除**（-1），
        # 与 /admin/stats 的 total 保持一致——否则"删掉的资料还在列表里，却又不计入统计"。
        # 想专门看已删除的，显式传 status=-1。
        q = q.filter(StudyMaterial.status >= 0)
    if publisher_id:
        q = q.filter(StudyMaterial.creator_id == publisher_id)
    # A2：最近 N 天（滚动窗口，不是"本周一"）。create_time 为空的旧行天然被排除。
    if created_within:
        cutoff = datetime.now() - timedelta(days=CREATED_WITHIN_DAYS[created_within])
        q = q.filter(StudyMaterial.create_time >= cutoff)
    # 标题 / 分类 模糊搜索（前端 admin_materials 搜索框传 keyword）
    kw = (keyword or "").strip()
    if kw:
        like = f"%{kw}%"
        q = q.filter(or_(StudyMaterial.title.like(like),
                         StudyMaterial.category.like(like)))
    # 排序（2026-11-08 / ID 方案 A）：
    #   · 默认 `id_desc` —— 按 `list_time`（平时 = create_time，从回收站恢复时刷新为 now → 置顶）
    #     倒序，`material_id` 作确定性 tiebreaker，保证跨页不重不漏（实测翻 12 页 0 重复）。
    #   · `created_*` 保留给「上传时间」列排序（真实上传时间，NULL 恒定排最后）。
    #   为什么不用 create_time 当默认排序键：58 条历史资料 create_time 为 NULL，
    #   会被排到最后一页，页面就出现 `107,106 → 45,44` 的跳号（用户 2026-11-08 反馈的缺陷①）。
    if order in ("created_asc", "created_desc"):
        null_last = StudyMaterial.create_time.is_(None).asc()
        if order == "created_asc":
            q = q.order_by(null_last, StudyMaterial.create_time.asc(),
                           StudyMaterial.material_id.asc())
        else:
            q = q.order_by(null_last, StudyMaterial.create_time.desc(),
                           StudyMaterial.material_id.desc())
    else:
        # id_desc / id_asc：list_time 为空的行同样排最后（理论上不会为空，见启动期回填）
        null_last = StudyMaterial.list_time.is_(None).asc()
        if order == "id_asc":
            q = q.order_by(null_last, StudyMaterial.list_time.asc(),
                           StudyMaterial.material_id.asc())
        else:
            q = q.order_by(null_last, StudyMaterial.list_time.desc(),
                           StudyMaterial.material_id.desc())

    paper_filters_on = any(v not in (None, "") for v in (paper_year, region, book_kind))
    if paper_filters_on:
        # C3：年份/地区/卷别存在 **两种来源**（`paper_meta` 订正 / 文件名解析），
        # SQL 表达不了"订正优先 + 解析兜底"，所以先按其它条件取候选、再在 Python 里精筛。
        # 量级：管理端资料是百级，全量取回可接受；超过 ~5000 条应改成
        # 落库的 year/region 列 + 索引（届时只需换这一段，接口契约不变）。
        candidates = q.all()
        matched = [m for m in candidates
                   if _match_paper_filters(m, paper_year, region, book_kind)]
        total = len(matched)
        rows = matched[(page - 1) * page_size: (page - 1) * page_size + page_size]
    else:
        total = q.count()
        rows = q.offset((page - 1) * page_size).limit(page_size).all()
    publishers = _publisher_map(db, rows)
    # L2 修（2026-11-09）：管理端列表也要真实原件数。
    # 之前调 `_item_brief(m)` 没传 file_count，于是每一行 `file_count` 恒为 0 / `has_files=false`，
    # 而预览抽屉（详情接口）里原件是好的 —— 同一份资料两个接口两种说法。
    # 用一次 group by 取齐（与公共列表同口径），别逐行子查询。
    file_counts = {}
    if rows:
        from ....models.models import MaterialFile
        ids = [r.material_id for r in rows]
        for mid, cnt in (db.query(MaterialFile.material_id, func.count(MaterialFile.file_id))
                         .filter(MaterialFile.material_id.in_(ids))
                         .group_by(MaterialFile.material_id).all()):
            file_counts[mid] = int(cnt)
    items = []
    offset = (page - 1) * page_size
    # 2026-11-28 用户口径：学生自己上传的试卷，管理端只保留「预览」
    from ....services.material_permissions import is_student_uploaded as _is_su
    for idx, m in enumerate(rows):
        item = _item_brief(m, file_count=file_counts.get(m.material_id, 0))
        item.update({"status": m.status, "study_count": m.study_count or 0,
                     "creator_id": m.creator_id,
                     # 学生上传 → 前端只渲染「预览」，其余操作一律不显示（后端也有守卫）
                     "student_uploaded": _is_su(db, m),
                     # ID 方案 A（2026-11-08）：连续序号（D2 口径 = 当前筛选结果内）。
                     # 倒序（默认）时首行 = total、往下递减；删 N 条后其后（更旧）的不变、
                     # 其前（更新）的整体 -N；恢复置顶后该行 seq == total（= "最大号"）。
                     # 正序时按 1..N。前端在回收站视图显示「—」（D3）。
                     "seq": (offset + idx + 1) if order == "id_asc" else (total - offset - idx),
                     # A2：发布者（名字 + 角色徽标），creator_id 为空时给 None
                     "publisher": publishers.get(m.creator_id),
                     # C1（2026-11-08）：讲义行显示「N 章 · M 字」；非讲义/未抽到大纲时为 None
                     "chapter_count": _doc_meta_of(m).get("chapter_count"),
                     "word_count": _doc_meta_of(m).get("word_count"),
                     # C3：试卷的年份/地区/卷别（订正优先），非试卷为 None
                     "paper_year": (_paper_meta_for_filter(m).get("year")
                                    if m.type == "paper" else None),
                     "paper_region": (_paper_meta_for_filter(m).get("region_name")
                                      if m.type == "paper" else None),
                     "paper_book_kind": (_paper_meta_for_filter(m).get("book_kind")
                                         if m.type == "paper" else None)})
        # D10（2026-11-15）：试卷资料**没有编号**时，顺手给一个可用的建议编号，
        # 前端「建卷」弹窗直接预填（文件名叫「验收探针…」这种解析不出年份/地区，
        # 以前会因为"没编号"连按钮都不显示 → 建卷/入库都走不通）。
        if m.type == "paper" and not (m.paper_code or m.badge):
            try:
                from ....services.paper_meta_parser import suggest_paper_code
                item["paper_code_suggest"] = suggest_paper_code(
                    m.title or "", m.subject or "",
                    material_id=m.material_id)
            except Exception:              # noqa: BLE001 — 建议值算不出来不能拖垮列表
                item["paper_code_suggest"] = None
        # P2（2026-11-09）：试卷行附「考试开关注」状态，列表直接渲染开关与定时摘要。
        # 只在试卷行查一次（每科几套卷），不做的代价是要前端逐行再发请求。
        if m.type == "paper":
            try:
                from ....services import exam_gate
                item["exam"] = exam_gate.state_of(db, m)
            except Exception:  # noqa: BLE001 — 状态算不出来不能拖垮列表
                logger.warning("[materials] 读取考试开关状态失败 material=%s",
                               m.material_id, exc_info=True)
                item["exam"] = None
            # P3（2026-11-09）：附最近一条解析草稿，列表显示「待确认（N 题）」/「解析失败」
            try:
                from ....services import paper_ingest
                draft = paper_ingest.latest_of(db, m.material_id)
                item["parse_draft"] = (paper_ingest.draft_brief(draft, m)
                                       if draft is not None else None)
            except Exception:  # noqa: BLE001
                logger.warning("[materials] 读取解析草稿失败 material=%s",
                               m.material_id, exc_info=True)
                item["parse_draft"] = None
        items.append(item)
    return {"total": total, "items": items}


@router.get("/admin/{material_id}/preview", summary="统一预览契约(管理员)")
async def admin_preview(material_id: int,
                        current_user: SysUser = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    """A3（2026-11-07）：管理端**一个**预览契约，6 类资料共用一个抽屉。

    各类型分别给到：
      · `card`             → `card{front,back,images}`（配图含封面 + 正文附图）
      · `article/lecture/paper` → `content_html`（**二次 sanitize**，防历史脏数据）
      · `video_intro/advanced`  → `video{url}`（`/api/video/{id}/stream`）

    尚未接入的三块**先给空值**，契约先定死，后续批次只填数据不改前端分支：
      · `chapters`（讲义章节，C 批）
      · `files`（pdf+docx 双格式，B 批）
      · `paper`（年份/地区/题数/满分，C 批）
    """
    _staff_or_owner_gate(current_user)
    m = db.query(StudyMaterial).filter(
        StudyMaterial.material_id == material_id).first()
    if not m:
        raise HTTPException(404, "资料不存在")
    if not _owner_ok(current_user, m):
        raise HTTPException(404, "资料不存在")  # 老师只能预览自己的
    if False:
        raise HTTPException(404, "资料不存在")

    from ....services.material_sanitizer import sanitize_html  # noqa: E402
    # 2026-11-28 用户口径：学生自己上传的卷，管理端只能预览
    from ....services.material_permissions import is_student_uploaded as _is_su  # noqa: E402

    is_card = m.type == "card"
    is_video = m.type in ("video_intro", "video_advanced")
    # P1-b：页数（读 doc_meta，缺失则现算并回写，保证远端也能显示）
    _pages = {"pages": None, "pages_source": None} if is_card else _pages_of_material(db, m)
    _paper = paper_registry.paper_block(db, m) if m.type == "paper" else None
    if _paper is not None:
        try:
            exam = None
            if _paper.get("exam_paper_id"):
                from ....models.models import ExamPaper
                exam = db.query(ExamPaper).filter(ExamPaper.paper_id == _paper["exam_paper_id"]).first()
            _paper["type_breakdown"] = paper_registry.type_breakdown(db, exam) if exam else []
        except Exception as exc:  # noqa: BLE001 - 题型分布失败不能拖垮预览
            logger.warning("[materials] type_breakdown 计算失败 material=%s: %r",
                           m.material_id, exc)
            _paper["type_breakdown"] = []
    return {
        "id": m.material_id,
        "type": m.type,
        "type_label": _MATERIAL_TYPE_LABEL.get(m.type, m.type),
        "title": m.title,
        "summary": m.summary,
        "subject": m.subject,
        "subject_label": _SUBJECT_LABEL.get(m.subject, m.subject),
        "category": m.category,
        "status": m.status,
        # L1：投放位（管理端预览抽屉/列表列用；非试卷类恒 library）
        "placement": _placement_of(m),
        "badge": m.badge,
        "difficulty": m.difficulty or 1,
        "read_time": m.read_time or 0,
        "duration": m.duration or 0,
        "view_count": m.view_count or 0,
        "study_count": m.study_count or 0,
        "publisher": _publisher_map(db, [m]).get(m.creator_id),
        # 2026-11-28 用户口径：学生自己上传的卷，管理端只能预览
        "student_uploaded": _is_su(db, m),
        "created_at": _iso_cn(m.create_time),
        # `material_import_record` 只记 uploader_id/file_name，**没有 material_id 外键**，
        # 无法可靠反查「文件上传于何时」→ 先返回 None（前端不渲染这一行）；B 批建
        # material_file 时补关联再回填，契约不用改。
        "uploaded_at": None,
        "content_html": None if (is_card or is_video) else sanitize_html(m.content or ""),
        "card": ({"front": m.card_front, "back": m.card_back,
                  "images": _brief_images(m)} if is_card else None),
        "video": ({"url": (f"/api/video/{m.video_id}/stream" if m.video_id else "")}
                  if is_video else None),
        # C1（2026-11-08）：讲义目录树 + 字数（导入/上传时抽好的快照；pdf/无大纲时为空）
        "chapters": _doc_meta_of(m).get("chapters", []),
        "doc": {
            "word_count": _doc_meta_of(m).get("word_count"),
            "word_count_label": doc_outline.human_word_count(_doc_meta_of(m).get("word_count")),
            "chapter_count": _doc_meta_of(m).get("chapter_count", 0),
            # P1-b（2026-11-24）：准确页数（docx=Word 元数据 / pdf=真实页数；取不到为 None）
            "pages": _pages.get("pages"),
            "pages_source": _pages.get("pages_source"),
        },
        # B1（2026-11-07）：原件留档已落地，这里回真实清单（主文件在前、附件在后）。
        # 没有留档的老资料返回 []，前端按"无原件"渲染，契约不变。
        "files": [dict(material_files.serialize(f),
                       preview_kind=doc_preview.preview_kind(getattr(f, "file_ext", "")))
                  for f in material_files.list_for_material(db, m.material_id)],
        # C2/C4（2026-11-08）：试卷类资料回元数据 + 关联的可作答卷。
        # 关联口径 = `study_material.paper_code == exam_paper.paper_code`（方案 §2.3，一对一）。
        # 非试卷类返回 None，前端分支不变。
        "paper": _paper,
    }


@router.get("/files/{file_id}/docx", summary="原件 docx 转 HTML（系统内查看）")
async def file_docx_html(file_id: int,
                         inline: bool = Query(True, description="保留参数对齐前端调用"),
                         current_user: SysUser = Depends(get_current_user),
                         db: Session = Depends(get_db)):
    """把 docx 原件转成 HTML 给前端"系统内查看"（Q9）。

    权限与下载完全一致（管理员不限；他人仅 status=1），**不新增放行面**。
    产物经 `sanitize_html()` 消毒，且按 `material_file.sha256` 磁盘缓存。
    """
    row = db.query(MaterialFile).filter(MaterialFile.file_id == file_id).first()
    if not row:
        raise HTTPException(404, "原件不存在")
    material = db.query(StudyMaterial).filter(
        StudyMaterial.material_id == row.material_id).first()
    if not material:
        raise HTTPException(404, "原件不存在")
    if not material_files.can_download(is_admin=_own_or_admin(current_user),
                                       material_status=material.status,
                                       placement=_placement_of(material)):
        raise HTTPException(403, "该资料未上架或不对资料库开放，原件不可预览")
    if doc_preview.preview_kind(row.file_ext) != "docx":
        raise HTTPException(400, "该原件不是 docx")
    try:
        path = material_files.resolve_abs_path(row)
    except FileNotFoundError:
        raise HTTPException(404, "原件文件已丢失，请联系管理员")
    data = doc_preview.docx_html(path, getattr(row, "sha256", "") or "")
    if not data:
        raise HTTPException(422, "该 docx 无法解析为可读正文，请下载原件")
    return data


@router.get("/files/{file_id}/pdf/page/{page_no}", summary="PDF 原件单页 PNG（系统内查看）")
async def file_pdf_page(file_id: int, page_no: int,
                        current_user: SysUser = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    """把 PDF 某页渲染成 PNG（Q8：不接受浏览器原生 PDF 查看器，改系统内页图）。

    权限同下载；页图按 sha256 缓存，二次访问直接命中。
    """
    from fastapi.responses import FileResponse

    if page_no < 1 or page_no > 500:
        raise HTTPException(400, "页码超出范围")
    row = db.query(MaterialFile).filter(MaterialFile.file_id == file_id).first()
    if not row:
        raise HTTPException(404, "原件不存在")
    material = db.query(StudyMaterial).filter(
        StudyMaterial.material_id == row.material_id).first()
    if not material:
        raise HTTPException(404, "原件不存在")
    if not material_files.can_download(is_admin=_own_or_admin(current_user),
                                       material_status=material.status,
                                       placement=_placement_of(material)):
        raise HTTPException(403, "该资料未上架或不对资料库开放，原件不可预览")
    if doc_preview.preview_kind(row.file_ext) != "pdf":
        raise HTTPException(400, "该原件不是 pdf")
    try:
        path = material_files.resolve_abs_path(row)
    except FileNotFoundError:
        raise HTTPException(404, "原件文件已丢失，请联系管理员")
    out = doc_preview.pdf_page_png(path, page_no, getattr(row, "sha256", "") or "")
    if not out:
        raise HTTPException(422, "该 PDF 无法渲染（可能已损坏或加密），请下载原件")
    return FileResponse(str(out), media_type="image/png",
                        headers={"Cache-Control": "private, max-age=3600",
                                 "X-Content-Type-Options": "nosniff"})


# ==================== T1（2026-11-24）：上传前的临时预览 ====================
# 为什么必须单独做临时端点：
#   · 上传弹窗里文件还没入库——没有 material_file 行、没有 sha256，/files/{id}/docx 这类
#     "按主键取原件"的接口此时一律 404，前端无预览可调；
#   · 不能为了预览先落库：用户点了预览再取消，库里就多一条脏数据；
#   · 也不能把 docx/pdf 直接甩给浏览器（Q9 要系统内看、Q8 明令不接受浏览器原生 PDF）。
# 所以：落到 preview_cache/tmp/<token>/ 这个"可随手丢弃"的目录，接口当场解析返回，
# 1 小时后惰性清理（只在创建/取页时扫一遍，不引后台定时任务）。
TMP_PREVIEW_MAX = 10 * 1024 * 1024   # 10MB：预览只解决"看一眼是不是这份"，超大文件请入库后看
TMP_PREVIEW_TTL = 3600               # 秒
TMP_TOKEN_RE = re.compile(r"^[0-9a-f]{32}$")

import time as _time  # noqa: E402


def _tmp_root() -> _Path:
    root = doc_preview.cache_root() / "tmp"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _tmp_cleanup(root: _Path) -> None:
    """惰性清理超时目录（幂等；失败不影响主流程）。"""
    now = _time.time()
    try:
        for d in root.iterdir():
            if d.is_dir() and now - d.stat().st_mtime > TMP_PREVIEW_TTL:
                _shutil.rmtree(d, ignore_errors=True)
    except Exception:  # noqa: BLE001 - 清理失败绝不能挡住预览
        logger.warning("[materials] 临时预览目录清理失败", exc_info=True)


def _tmp_dir(token: str) -> _Path:
    if not TMP_TOKEN_RE.match(token or ""):
        raise HTTPException(400, "预览标识无效")
    d = _tmp_root() / token
    if not d.is_dir():
        raise HTTPException(404, "预览已过期（有效期 1 小时），请重新选择文件后预览")
    return d


@router.post("/admin/preview/tmp", summary="上传前临时预览（docx/pdf，不落库）")
async def admin_preview_tmp(file: UploadFile = File(...),
                            current_user: SysUser = Depends(get_current_user)):
    """上传弹窗里"还没上传就先看一眼"用：只解析文件，不写 `study_material` / `material_file`。

    返回形态与预览契约对齐，前端拿到后可以直接塞进同一个预览器：
      · pdf → `{kind:'pdf', pages, page_url_tpl}`，前端按页请求 PNG；
      · docx → `{kind:'docx', html, word_count, chapters, pages}`，前端当正文渲染。
    解析不了（损坏/加密/程序生成的空壳 docx）**不报错**，返回 `notice` 让前端显示
    "该文件无法上传前预览，请上传后在详情里查看或下载原件"——上传流程不能被预览卡死。
    """
    _require_admin(current_user)
    ext = _os.path.splitext(file.filename or "")[1].lower()
    kind = doc_preview.preview_kind(ext)
    if kind not in ("docx", "pdf"):
        raise HTTPException(400, "上传前预览只支持 docx / pdf")
    content = await file.read()
    if not content:
        raise HTTPException(400, "文件内容为空")
    if len(content) > TMP_PREVIEW_MAX:
        raise HTTPException(413, "文件超过 10MB，暂不提供上传前预览")
    magic = MAGIC_BYTES.get(ext)
    if magic and not content.startswith(magic):
        raise HTTPException(400, "文件实际格式与扩展名不符")

    root = _tmp_root()
    _tmp_cleanup(root)
    token = _uuid.uuid4().hex
    d = root / token
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"src{ext}"
    path.write_bytes(content)
    sha = _hashlib.sha256(content).hexdigest()
    (d / "meta.json").write_text(json.dumps(
        {"file_name": file.filename, "ext": ext, "sha256": sha, "size": len(content)},
        ensure_ascii=False), encoding="utf-8")

    resp = {"token": token, "file_name": file.filename, "ext": ext.lstrip("."),
            "size": len(content), "kind": kind, "pages": None, "pages_source": None,
            "expires_in": TMP_PREVIEW_TTL}
    if kind == "pdf":
        pages, src = doc_preview.doc_pages_for_file(path, ext)
        resp.update({"pages": pages, "pages_source": src or None, "page_count": pages,
                     "page_url": f"/api/materials/admin/preview/tmp/{token}/pdf/page/1",
                     "page_url_tpl": f"/api/materials/admin/preview/tmp/{token}/pdf/page/{{page_no}}"})
        if not pages:
            resp["notice"] = "该 PDF 无法读取页数（可能已损坏或加密），上传前无法预览"
        return resp

    data = doc_preview.docx_html(path, sha)
    if not data:
        resp["notice"] = "该 docx 无法解析为可读正文，上传前无法预览"
        return resp
    resp.update({"html": data.get("html") or "",
                 "word_count": data.get("word_count"),
                 "chapters": data.get("chapters") or [],
                 "pages": data.get("pages"),
                 "pages_source": data.get("pages_source")})
    return resp


@router.get("/admin/preview/tmp/{token}/pdf/page/{page_no}",
            summary="上传前临时预览 PDF 单页 PNG")
async def admin_preview_tmp_pdf_page(token: str, page_no: int,
                                     current_user: SysUser = Depends(get_current_user)):
    """临时预览的页图，口径同 `/files/{id}/pdf/page/{n}`：服务端渲染 PNG，不走浏览器阅读器。"""
    from fastapi.responses import FileResponse

    _require_admin(current_user)
    if page_no < 1 or page_no > 500:
        raise HTTPException(400, "页码超出范围")
    d = _tmp_dir(token)
    src = d / "src.pdf"
    if not src.is_file():
        raise HTTPException(400, "该临时预览不是 pdf")
    try:
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - meta 缺失仍可用文件名兜底
        meta = {}
    out = doc_preview.pdf_page_png(src, page_no, meta.get("sha256") or "")
    if not out:
        raise HTTPException(422, "该 PDF 无法渲染（可能已损坏或加密）")
    return FileResponse(str(out), media_type="image/png",
                        headers={"Cache-Control": "private, max-age=3600",
                                 "X-Content-Type-Options": "nosniff"})


@router.get("/files/{file_id}/download", summary="下载资料原件(登录+可见性校验)")
async def download_material_file(file_id: int,
                                 current_user: SysUser = Depends(get_current_user),
                                 db: Session = Depends(get_db)):
    """下载 `material_file` 留档的原件（B1，2026-11-07）。

    权限（用户裁定 A）：
      · 管理员（含超管）——不限，含未上架与已删除资料（要先能核对原件才谈得上恢复）；
      · 其他人——只允许 `study_material.status == 1`（已上架）；未上架/已删除一律 403。

    为什么不用 `/uploads` 静态：静态挂载没有鉴权，试卷原卷放进去等于公开。
    路径安全交给 `material_files.resolve_abs_path()`（越界/绝对路径一律当"不存在"404）。
    """
    from fastapi.responses import FileResponse

    row = db.query(MaterialFile).filter(MaterialFile.file_id == file_id).first()
    if not row:
        raise HTTPException(404, "原件不存在")
    material = db.query(StudyMaterial).filter(
        StudyMaterial.material_id == row.material_id).first()
    if not material:
        raise HTTPException(404, "原件不存在")
    if not material_files.can_download(is_admin=_own_or_admin(current_user),
                                       material_status=material.status,
                                       placement=_placement_of(material)):
        raise HTTPException(403, "该资料未上架或不对资料库开放，原件不可下载")
    try:
        path = material_files.resolve_abs_path(row)
    except FileNotFoundError:
        # 库里有行、磁盘没有文件（历史数据/清理脚本误删）→ 当不存在，不暴露内部路径
        logger.warning("[materials] 原件缺失 file_id=%s storage=%s", file_id, row.storage_path)
        raise HTTPException(404, "原件文件已丢失，请联系管理员")
    return FileResponse(
        path,
        media_type=row.mime_type or "application/octet-stream",
        filename=row.file_name or path.name,
        headers={"Cache-Control": "private, max-age=0, must-revalidate"},
    )


@router.post("/admin/papers/backfill", summary="把已发布的可作答卷补录成试卷资料(管理员)")
async def admin_backfill_papers(body: Optional[dict] = None,
                                current_user: SysUser = Depends(get_current_user),
                                db: Session = Depends(get_db)):
    """C4（2026-11-08）：`exam_paper` → `study_material(type=paper)` 的反向补录。

    背景：题库里已有 2 套真实公专真题（各 100 题、已发布、学生能考），
    但资料库 `type=paper` 是 0 条 → 管理员在「资料管理」看不到、也无法统一上架。

    **默认 dry-run**：`{"apply": true}` 才真的写库。
    幂等：已有同 `paper_code`（或同标题）的试卷资料就跳过，可反复调用。
    关联：两侧 `paper_code` 相等即为"这份资料对应的可作答卷"，不需要第二张关联表。
    """
    from ....services import paper_backfill

    payload = body or {}
    apply = bool(payload.get("apply"))
    plan = paper_backfill.apply_backfill(db, apply=apply,
                                         creator_id=current_user.user_id)
    if apply:
        created = [p for p in plan if p.get("action") == "created"]
        _audit(db, current_user, "paper_backfill", f"created={len(created)}",
               "；".join(f"#{p['material_id']}←paper {p['paper_id']}" for p in created)[:500])
        db.commit()
    return JSONResponse({
        "applied": apply,
        "planned": len(plan),
        "to_create": sum(1 for p in plan if p.get("action") == "create"),
        "items": plan,
    })


@router.post("/admin/{material_id}/ensure-paper",
             summary="为试卷资料生成可作答卷(管理员)")
async def admin_ensure_paper(material_id: int,
                             body: dict | None = None,
                             current_user: SysUser = Depends(get_current_user),
                             db: Session = Depends(get_db)):
    """A2（2026-11-08）：把一份**试卷类资料**变成题库里的可作答卷。

    背景（实测）：上传试卷只落资料 + 原件 + `paper_code`，**不建 `exam_paper`**，
    于是学生端永远看不到上传的真题（#127「2024国考·公专题本」上传后仍是"有资料无卷"）。

    行为：
      · 用资料的 `paper_code`（回落 `badge`）建一张 `exam_paper`，**状态固定 `DRAFT`**；
        是否可考由「资料上架」经 P5 联动决定（方案 §2.3 的唯一真源）；
      · **D10（2026-11-15）**：body 里可带 `paper_code` 当场编号；都没编号时按
        `suggest_paper_code()` 推一个（`MAT-{YYYYMMDD}-{id}` 兜底）并写回资料 ——
        以前这里是 400「请先在改信息里补编号」，而列表又因为没编号不显示「建卷」，管理员无路可走；
      · 元数据取"人工订正 > 文件名解析"（与预览抽屉同口径），缺省 120 分钟 / 100 分；
      · **幂等**：同编号已存在则原样返回（`created=false`），绝不覆盖已有卷的状态与题目；
      · 不 commit 前先 flush 拿 `paper_id`，与审计、提交在同一事务。
    """
    _require_admin(current_user)
    body = body or {}
    m = db.query(StudyMaterial).filter(
        StudyMaterial.material_id == material_id).first()
    if not m:
        raise HTTPException(404, "资料不存在")

    from ....services import material_paper_link
    from ....services.paper_meta_parser import suggest_paper_code

    want = (body.get("paper_code") or "").strip().upper()
    if want:
        m.paper_code = want[:40]
        db.flush()
    elif not (m.paper_code or m.badge):
        m.paper_code = suggest_paper_code(
            m.title or "", m.subject or "", material_id=m.material_id)[:40]
        db.flush()

    try:
        result = material_paper_link.ensure_paper_for_material(
            db, m, actor_id=current_user.user_id)
    except ValueError as e:
        db.rollback()
        raise HTTPException(400, str(e))

    brief = material_paper_link.paper_brief(result)
    _audit(db, current_user, "ensure_paper", f"material:{material_id}",
           f"{'新建' if brief['created'] else '复用'}可作答卷 {brief['paper_code']}"
           f"（#{brief['paper_id']}，{brief['paper_type']}）")
    db.commit()
    return brief


@router.put("/admin/{material_id}/exam-open", summary="考试开关(管理员)")
async def admin_set_exam_open(material_id: int, body: dict,
                              current_user: SysUser = Depends(get_current_user),
                              db: Session = Depends(get_db)):
    """P2（2026-11-09）：切换"学生现在能不能进这场考试"。

    与「资料上架」**互相独立**：
      · 上架只决定资料在不在库里、能不能下载原卷；
      · 本开关只决定学生能否**进入考试**；关闭不动 `exam_record`，历史成绩保留。
    0 题的卷即使打开也进不去（判定在 `exam/contract.exam_ready`，界面把开关灰掉）。
    """
    _require_admin(current_user)
    if "open" not in body:
        raise HTTPException(400, "缺少 open 字段（true/false）")
    m = db.query(StudyMaterial).filter(
        StudyMaterial.material_id == material_id,
        StudyMaterial.status >= 0).first()
    if not m:
        raise HTTPException(404, "资料不存在或已删除")

    from ....services import exam_gate
    try:
        state = exam_gate.set_open(db, m, open_=bool(body.get("open")))
    except exam_gate.ExamGateError as e:
        db.rollback()
        raise HTTPException(400, str(e))
    _audit(db, current_user, "exam_open", f"material:{material_id}",
           f"考试{'开启' if body.get('open') else '关闭'}"
           f"（{state.get('paper_code')} #{state.get('paper_id')}）")
    db.commit()
    return {"ok": True, "exam": state}


@router.put("/admin/{material_id}/exam-window", summary="考试定时窗口(管理员)")
async def admin_set_exam_window(material_id: int, body: dict,
                                current_user: SysUser = Depends(get_current_user),
                                db: Session = Depends(get_db)):
    """P2：设置/清空定时窗口（如今晚 20:00–22:00）。

    **不建定时任务**：判定在读取时按时间窗计算（`exam/contract.exam_is_open`），
    所以到点自动开关、进程重启也不影响。`open_at`/`close_at` 传空 = 该侧不限。
    """
    _require_admin(current_user)
    m = db.query(StudyMaterial).filter(
        StudyMaterial.material_id == material_id,
        StudyMaterial.status >= 0).first()
    if not m:
        raise HTTPException(404, "资料不存在或已删除")

    from ....services import exam_gate
    try:
        open_at = exam_gate.parse_dt(body.get("open_at"))
        close_at = exam_gate.parse_dt(body.get("close_at"))
        state = exam_gate.set_window(db, m, open_at=open_at, close_at=close_at)
    except exam_gate.ExamGateError as e:
        db.rollback()
        raise HTTPException(400, str(e))
    _audit(db, current_user, "exam_window", f"material:{material_id}",
           f"考试定时 {state.get('open_at') or '不限'} → {state.get('close_at') or '不限'}")
    db.commit()
    return {"ok": True, "exam": state}


# ============================ P3：上传即导题（2026-11-09）============================
# 规划见 `docs/plans/上传即建卷_上传即导题_考试开关与定时_方案_v1.md` §3。
# 分工：解析/拆题/入库规则全在 `services/paper_ingest/`，这里只做**鉴权 + 事务 + 审计 + 回包**。
# 为什么不在这里直接写 QuestionBank：跨域写题目会撞 `check_module_boundary`（cross_write），
# 服务层可以 import 任意模型，端点只调服务（与 `paper_registry` 同一套路）。

#: 允许自动导题的扩展名（xlsx 是卡片/表格链路，不在这里）
PARSE_EXTS = ("docx", "pdf")

#: P4（2026-11-13）：≤8MB 走内存（快，且 sha256 一次算完），更大的落临时文件流式入档。
#: 真扫描试卷 41 页 56.97MB —— 整读内存峰值就是 57MB，并发几个就危险。
_UPLOAD_MEM_LIMIT = 8 * 1024 * 1024


def _upload_size_of(stream) -> int | None:
    """上传流的总字节数；拿不到（内存里的 BytesIO）返回 None 交给后面流式兜底。"""
    try:
        return _os.fstat(stream.fileno()).st_size
    except (AttributeError, OSError, ValueError):
        return None


def _read_head(stream, n: int = 8) -> bytes:
    """读开头 n 字节做 magic 校验，**读完把指针归零**（否则后面读到的文件是残缺的）。"""
    try:
        stream.seek(0)
        head = stream.read(n) or b""
    finally:
        try:
            stream.seek(0)
        except (OSError, ValueError):
            pass
    return head


def _spool_upload(stream, ext: str) -> str:
    """把上传流分块写到临时文件，返回路径（调用方负责删）。"""
    tmp_dir = _os.path.join(str(UPLOAD_TMP_DIR), "big")
    _os.makedirs(tmp_dir, exist_ok=True)
    path = _os.path.join(tmp_dir, f"{_uuid.uuid4().hex}.{ext or 'bin'}")
    stream.seek(0)
    with open(path, "wb") as out:
        _shutil.copyfileobj(stream, out, 1024 * 1024)
    return path



def _draft_payload(db: Session, draft, material=None) -> dict:
    """草稿的统一回包（列表/明细/动作回执共用一个形状）。"""
    from ....services import paper_ingest
    data = paper_ingest.draft_brief(draft, material)
    data["warnings"] = paper_ingest.warnings_of(draft)
    if material is not None:
        data["paper_code"] = (material.paper_code or material.badge
                              or "").strip() or None
    # Q4（2026-11-15，导题缺号定位）：这份草稿有没有"缺号页坐标"。
    # 只读判断（读 sidecar 是否存在），**不加库字段**；前端据此决定 chips 是彩色还是置灰。
    try:
        data["qno_gaps_available"] = bool(paper_ingest.read_qno_gaps(draft.draft_id).get("gaps"))
    except Exception:                              # noqa: BLE001 — 只读标记不能拖垮回包
        data["qno_gaps_available"] = False
    return data


#: P3（2026-11-13）：扫描件导题的草稿超出这个时长仍未完成 → 查询时判失败
_PAPER_PARSE_STALE_SECONDS = 40 * 60


def _paper_parse_job(draft_id: int, ext: str, abs_path: str, expected,
                     session_factory=None) -> None:
    """后台线程：OCR/拆题 → 回写草稿（独立会话）。进度写 `draft.message`（零迁移）。"""
    from datetime import datetime as _dt

    from ....core.database import SessionLocal
    from ....models.models import PaperParseDraft
    from ....services import paper_ingest

    s = (session_factory or SessionLocal)()
    try:
        draft = s.get(PaperParseDraft, draft_id)
        if draft is None:
            return

        def on_progress(text: str) -> None:
            try:
                draft.message = text[:200]
                draft.update_time = _dt.now()
                s.commit()
            except Exception:                      # 进度写失败不能拖死解析
                s.rollback()

        paper_ingest.fill_draft(s, draft, ext=ext, abs_path=abs_path,
                                expected=expected, progress_cb=on_progress)
        s.commit()
        logger.info("[materials] 导题完成 draft=%s status=%s 题数=%s",
                    draft_id, draft.status, draft.item_count)
    except Exception as e:                         # noqa: BLE001
        logger.warning("[materials] 导题失败 draft=%s: %s", draft_id, e, exc_info=True)
        try:
            s.rollback()
            draft = s.get(PaperParseDraft, draft_id)
            if draft is not None:
                draft.status = "failed"
                draft.message = f"解析失败：{e}"[:500]
                s.commit()
        except Exception:                          # noqa: BLE001
            logger.exception("[materials] 导题失败状态回写也失败 draft=%s", draft_id)
    finally:
        s.close()


@router.post("/admin/{material_id}/parse", summary="解析原件生成题目草稿(管理员)")
async def admin_parse_material(material_id: int,
                               background_tasks: BackgroundTasks,
                               current_user: SysUser = Depends(get_current_user),
                               db: Session = Depends(get_db)):
    """把这条资料的**主文件**解析成题目草稿（P3）。

    - 支持 docx / pdf；不是试卷类、没有原件、扩展名不支持 → 400 并说明原因；
    - 解析结果**不直接入库**：先落草稿，管理员看完题号/选项/图片后点「确认入库」；
    - 可重复调用（重试用）：旧的 pending 草稿会先作废，不会积累两条待确认。
    """
    _require_admin(current_user)
    m = db.query(StudyMaterial).filter(
        StudyMaterial.material_id == material_id,
        StudyMaterial.status >= 0).first()
    if not m:
        raise HTTPException(404, "资料不存在或已删除")
    if (m.type or "") != "paper":
        raise HTTPException(400, "只有「试卷」类资料需要导题")

    from ....models.models import MaterialFile
    files = (db.query(MaterialFile)
             .filter(MaterialFile.material_id == material_id)
             .order_by(MaterialFile.role.asc(), MaterialFile.file_id.asc()).all())
    primary = next((f for f in files if (f.role or "") == "primary"), None) or (files[0] if files else None)
    if primary is None:
        raise HTTPException(400, "这条资料还没有原件，无法解析（先在「改信息」里上传原件）")
    ext = (primary.file_ext or "").lower().lstrip(".")
    if ext not in PARSE_EXTS:
        raise HTTPException(400, f"暂不支持 .{ext}：目前能自动导题的只有 docx / pdf")

    from ....services import material_files, paper_ingest
    abs_path = str(material_files.resolve_abs_path(primary))

    expected = None
    from ....services import paper_meta_edit
    merged = paper_meta_edit.merge_meta(m, paper_meta_edit.load_override(m))
    if merged.get("question_count"):
        expected = int(merged["question_count"])

    # P3：扫描件 OCR 要几分钟（41 页 ≈6.5 分钟）→ 异步；docx/文字版 PDF 仍同步（行为不变）
    scanned = False
    if ext == "pdf":
        from ....services.material_parser import parse_pdf_once
        try:
            scanned = bool(parse_pdf_once(abs_path).get("scanned"))
        except Exception:                          # 个别损坏件让同步分支去报错
            scanned = False

    if scanned:
        from sqlalchemy.orm import sessionmaker
        # 幂等（2026-11-13）：OCR 已经在跑就别再起第二个后台任务——双击/刷新会白烧一份 CPU，
        # 而且 `create_draft` 会把前一份置 discarded，前一份的进度就白等了。
        from ....models.models import PaperParseDraft
        running = (db.query(PaperParseDraft)
                   .filter(PaperParseDraft.material_id == material_id,
                           PaperParseDraft.status == "parsing")
                   .order_by(PaperParseDraft.draft_id.desc()).first())
        if running is not None:
            age = (datetime.now() - (running.update_time or running.create_time)).total_seconds()
            if 0 <= age <= _PAPER_PARSE_STALE_SECONDS:
                payload = _draft_payload(db, running, m)
                payload["ok"] = True
                payload["reused"] = True
                return payload
        draft = paper_ingest.create_draft(db, m, ext=ext, status="parsing",
                                          actor_id=current_user.user_id,
                                          message="OCR 排队中")
        _audit(db, current_user, "paper_parse", f"material:{material_id}",
               f"扫描件转 OCR 异步解析 {primary.file_name}")
        db.commit()
        db.refresh(draft)
        factory = sessionmaker(bind=db.get_bind(), autocommit=False, autoflush=False)
        background_tasks.add_task(run_in_threadpool, _paper_parse_job,
                                  draft.draft_id, ext, abs_path, expected, factory)
        payload = _draft_payload(db, draft, m)
        payload["ok"] = True
        return payload

    draft = paper_ingest.parse_material(db, m, ext=ext, abs_path=abs_path,
                                        actor_id=current_user.user_id,
                                        expected=expected)
    _audit(db, current_user, "paper_parse", f"material:{material_id}",
           f"解析 {primary.file_name}（{draft.item_count} 题，{draft.status}）")
    db.commit()
    db.refresh(draft)
    payload = _draft_payload(db, draft, m)
    payload["ok"] = draft.status != "failed"
    return payload


@router.get("/admin/parse-drafts", summary="解析草稿列表(管理员)")
async def admin_list_parse_drafts(status: str = "pending",
                                  page: int = Query(1, ge=1),
                                  page_size: int = Query(20, ge=1, le=100),
                                  current_user: SysUser = Depends(get_current_user),
                                  db: Session = Depends(get_db)):
    """按状态列草稿（默认 pending = 待确认）。管理端「待确认（N 题）」入口用它。"""
    _require_admin(current_user)
    from ....models.models import PaperParseDraft
    from ....services import paper_ingest

    q = db.query(PaperParseDraft)
    if status and status != "all":
        q = q.filter(PaperParseDraft.status == status)
    total = q.count()
    rows = (q.order_by(PaperParseDraft.draft_id.desc())
             .offset((page - 1) * page_size).limit(page_size).all())
    materials = {m.material_id: m for m in db.query(StudyMaterial).filter(
        StudyMaterial.material_id.in_([r.material_id for r in rows] or [0])).all()}
    return {"total": total, "items": [
        _draft_payload(db, r, materials.get(r.material_id)) for r in rows]}


@router.get("/admin/parse-drafts/{draft_id}", summary="解析草稿明细(管理员)")
async def admin_get_parse_draft(draft_id: int,
                                current_user: SysUser = Depends(get_current_user),
                                db: Session = Depends(get_db)):
    """明细：题目草稿 + 告警 + 来源资料/卷。确认页用它渲染逐题对照。"""
    _require_admin(current_user)
    from ....models.models import PaperParseDraft
    from ....services import paper_ingest

    draft = db.query(PaperParseDraft).filter(
        PaperParseDraft.draft_id == draft_id).first()
    if not draft:
        raise HTTPException(404, "草稿不存在")
    # P3：后台任务随进程重启会丢 → 卡在 parsing 超 40 分钟就判失败（可重试）
    if draft.status == "parsing" and draft.create_time:
        age = (datetime.now() - draft.create_time).total_seconds()
        if age > _PAPER_PARSE_STALE_SECONDS:
            draft.status = "failed"
            draft.message = "OCR 超时中断（>40 分钟），请点「重新解析」或拆分文件"
            db.commit()
    material = db.query(StudyMaterial).filter(
        StudyMaterial.material_id == draft.material_id).first()
    pay = _draft_payload(db, draft, material)
    pay["items"] = paper_ingest.items_of(draft)
    pay["can_edit"] = draft.status == "pending"
    return pay


@router.put("/admin/parse-drafts/{draft_id}/items", summary="改草稿题目(管理员)")
async def admin_update_parse_items(draft_id: int, body: dict,
                                   current_user: SysUser = Depends(get_current_user),
                                   db: Session = Depends(get_db)):
    """整表覆盖草稿题目（改题号/题型、删误拆）。

    为什么是整表覆盖而不是逐条 patch：前端确认页本来就把完整列表拿在手里，
    整表提交能一次校验"题号不重复/题型合法/题干非空"，也避免半途失败留半套数据。
    """
    _require_admin(current_user)
    from ....models.models import PaperParseDraft
    from ....services import paper_ingest

    draft = db.query(PaperParseDraft).filter(
        PaperParseDraft.draft_id == draft_id).first()
    if not draft:
        raise HTTPException(404, "草稿不存在")
    items = body.get("items")
    if not isinstance(items, list):
        raise HTTPException(400, "items 必须是数组")
    try:
        paper_ingest.update_items(db, draft, items)
    except paper_ingest.IngestError as e:
        db.rollback()
        raise HTTPException(400, str(e))
    db.commit()
    db.refresh(draft)
    material = db.query(StudyMaterial).filter(
        StudyMaterial.material_id == draft.material_id).first()
    return _draft_payload(db, draft, material)


@router.get("/admin/parse-drafts/{draft_id}/page-image",
            summary="按题号取原卷页图(管理员·缺号定位)")
async def admin_parse_draft_page_image(draft_id: int,
                                       no: int = Query(..., ge=1, le=999, description="缺号题号"),
                                       dpi: int = Query(150, ge=96, le=200, description="渲染 dpi"),
                                       page: Optional[int] = Query(
                                           None, ge=1, description="覆盖页码（只能选主选页或 alt_page）"),
                                       current_user: SysUser = Depends(get_current_user),
                                       db: Session = Depends(get_db)):
    """导题缺号定位（Q2）：把「第 N 题」在原卷的那一页渲染出来，并给出高亮条带。

    - **只读**：不写库、不改原文件；每次现渲染（A4@150dpi ≈ 40–80ms）；
    - 为什么回 JSON+base64 而不是图片流：浏览器 `<img src>` 发不了 `Authorization`，
      改用 `?token=` 又会把令牌写进 URL/日志；走 `apiFetch` 拿 JSON 最干净；
    - 高亮坐标回 **0–1 相对值**：弹窗宽度随屏幕变，百分比定位天然随图缩放；
    - 安全：只按 `draft.material_id → primary file → resolve_abs_path()` 取原件，
      **不接受任何前端传路径**（越界/绝对路径在 `resolve_abs_path` 里已当不存在）。
    """
    _require_admin(current_user)
    from ....models.models import MaterialFile, PaperParseDraft
    from ....services import material_files, paper_ingest

    def _fail(status: int, code: str, message: str):
        raise HTTPException(status, detail={"code": code, "message": message})

    draft = db.query(PaperParseDraft).filter(
        PaperParseDraft.draft_id == draft_id).first()
    if not draft:
        _fail(404, "DRAFT_NOT_FOUND", "草稿不存在（可能已被放弃），刷新列表再看")
    if (draft.source_ext or "").lower() != "pdf":
        _fail(409, "NOT_PDF",
              f".{draft.source_ext or '?'} 没有「页」的概念，无法定位原卷页；"
              f"缺号请按题号人工核对原文件")

    gaps_doc = paper_ingest.read_qno_gaps(draft_id)
    gap = next((g for g in gaps_doc.get("gaps") or [] if int(g.get("no") or 0) == int(no)), None)
    if gap is None:
        _fail(404, "GAP_NOT_FOUND",
              f"这份草稿没有第 {no} 题的定位信息（旧版本草稿需要重新导题；"
              f"或该题号已不再缺号）")
    side_dpi = int(gaps_doc.get("dpi") or 200)
    page_no = int(gap.get("page") or 0)
    alt_page = int(gap.get("alt_page") or 0)
    # 跨页缺口：主选页是"上一题所在页"，备选页是"下一题所在页"（第 86 题在备选页上）。
    # 只允许在这两页里切换，避免变成"任意页渲染器"。
    on_alt = False
    if page is not None:
        if int(page) == page_no:
            on_alt = False
        elif alt_page and int(page) == alt_page:
            page_no, on_alt = alt_page, True
        else:
            _fail(400, "PAGE_NOT_ALLOWED",
                  f"第 {no} 题只登记了第 {page_no} 页"
                  + (f"（备选第 {alt_page} 页）" if alt_page else "")
                  + "，不能渲染其它页")
    if page_no < 1:
        _fail(404, "GAP_NOT_FOUND", f"第 {no} 题的定位信息不完整（页码缺失），请重新导题")

    files = (db.query(MaterialFile)
             .filter(MaterialFile.material_id == draft.material_id)
             .order_by(MaterialFile.role.asc(), MaterialFile.file_id.asc()).all())
    primary = next((f for f in files if (f.role or "") == "primary"), None) \
        or (files[0] if files else None)
    if primary is None:
        _fail(404, "FILE_MISSING", "这条资料没有原件，无法渲染原页")
    try:
        abs_path = material_files.resolve_abs_path(primary)
    except FileNotFoundError:
        _fail(404, "FILE_MISSING", "原件已不在（或被移动），无法渲染原页")

    import base64

    import pymupdf

    try:
        doc = pymupdf.open(str(abs_path))
        try:
            if page_no > doc.page_count:
                _fail(409, "NOT_PDF",
                      f"原卷只有 {doc.page_count} 页，第 {page_no} 页不存在（草稿与原件可能不匹配）")
            page = doc.load_page(page_no - 1)
            pix = page.get_pixmap(dpi=int(dpi))
            png = pix.tobytes("png")
            img_w, img_h = int(pix.width), int(pix.height)
        finally:
            doc.close()
    except HTTPException:
        raise
    except Exception as e:                          # noqa: BLE001 — 渲染异常不能把接口打成 500 栈
        logger.warning("[materials] 缺号页渲染失败 draft=%s no=%s: %s", draft_id, no, e)
        _fail(500, "RENDER_FAILED", f"原页渲染失败：{type(e).__name__}")

    # sidecar 的坐标是 side_dpi 像素 → 本页渲染像素 → 0–1（clamp，防越界画到框外）
    scale = float(dpi) / float(side_dpi or 200)
    if on_alt:
        # 备选页只知道"该题可能在页首/页尾"，没有精确坐标 → 用整幅宽 + 顶部条带提示
        x0, x1, y0, y1 = 0.0, 1.0, 0.0, 0.18
    else:
        x0 = max(0.0, min(1.0, float(gap.get("x0") or 0.0) * scale / img_w))
        x1 = max(0.0, min(1.0, float(gap.get("x1") or 0.0) * scale / img_w))
        y0 = max(0.0, min(1.0, float(gap.get("y0") or 0.0) * scale / img_h))
        y1 = max(0.0, min(1.0, float(gap.get("y1") or 0.0) * scale / img_h))
        if x1 <= x0:
            x0, x1 = 0.0, 1.0
        if y1 <= y0:
            y0, y1 = max(0.0, y0 - 0.01), min(1.0, y0 + 0.01)

    pages_total = int(gaps_doc.get("page_count") or 0)
    return {
        "ok": True,
        "no": int(no),
        "page": page_no,
        "alt_page": alt_page,
        "on_alt_page": on_alt,
        "page_count": pages_total,
        "dpi": int(dpi),
        "image_w": img_w,
        "image_h": img_h,
        "image_b64": base64.b64encode(png).decode("ascii"),
        "highlight": {"x0": round(x0, 4), "y0": round(y0, 4),
                      "x1": round(x1, 4), "y1": round(y1, 4)},
        "file_name": primary.file_name or "",
        "hint": (f"第 {no} 题 · 备选第 {page_no} 页（该题可能在页首/页尾，红框为提示范围）"
                 if on_alt else
                 f"第 {no} 题 · 原卷第 {page_no} 页（单页渲染，仅用于核对缺号位置）"),
    }


@router.post("/admin/parse-drafts/{draft_id}/confirm", summary="确认入库(管理员)")
async def admin_confirm_parse_draft(draft_id: int, body: dict | None = None,
                                    current_user: SysUser = Depends(get_current_user),
                                    db: Session = Depends(get_db)):
    """确认入库：题目写 `question_bank` + 挂到该卷 + 图片落到 `static/questions/{qid}/`。

    - 卷里已有题目时默认拒绝（409），要重导必须显式 `replace=true`（只删关系，不删题目）；
    - 入库后卷题量按关系表实数重算（`paper_stats`），此时打开考试开关学生才有题可做。
    """
    _require_admin(current_user)
    body = body or {}
    from ....models.models import PaperParseDraft
    from ....services import paper_ingest

    draft = db.query(PaperParseDraft).filter(
        PaperParseDraft.draft_id == draft_id).first()
    if not draft:
        raise HTTPException(404, "草稿不存在")
    try:
        result = paper_ingest.confirm_draft(
            db, draft, actor_id=current_user.user_id,
            replace=bool(body.get("replace")),
            subject_id=body.get("subject_id"),
            # D10：默认允许"没卷就自动建一张"；传 auto_paper=false 回到旧的报错行为
            auto_paper=bool(body.get("auto_paper", True)))
    except paper_ingest.IngestError as e:
        db.rollback()
        raise HTTPException(409 if "已有" in str(e) else 400, str(e))
    _audit(db, current_user, "paper_import", f"material:{draft.material_id}",
           f"确认入库 {result['created']} 题 → 卷 #{result['paper_id']}"
           + (f"（自动建卷 {result.get('paper_code')}）" if result.get("paper_auto_created") else "")
           + (f"（覆盖 {result['replaced']} 题）" if result.get("replaced") else ""))
    # 入库后卷已有题：如果资料本来就是「已上架」，按 P5 的唯一真源把它推成可作答（PUBLISHED）。
    # 不这么做会出现「资料已上架 + 卷有 100 题，但卷还是 DRAFT」→ 学生看不到，要等下次上/下架才生效。
    from ....services import material_paper_sync
    draft_material = db.query(StudyMaterial).filter(
        StudyMaterial.material_id == draft.material_id).first()
    sync = (material_paper_sync.sync_material(db, draft_material)
            if draft_material is not None else None)
    db.commit()
    return {"ok": True, "paper_sync": _paper_sync_payload(sync), **result}


@router.delete("/admin/parse-drafts/{draft_id}", summary="放弃草稿(管理员)")
async def admin_discard_parse_draft(draft_id: int,
                                    current_user: SysUser = Depends(get_current_user),
                                    db: Session = Depends(get_db)):
    """放弃草稿：标 discarded + 删草稿图片（正式题目/图片目录不受影响）。"""
    _require_admin(current_user)
    from ....models.models import PaperParseDraft
    from ....services import paper_ingest

    draft = db.query(PaperParseDraft).filter(
        PaperParseDraft.draft_id == draft_id).first()
    if not draft:
        raise HTTPException(404, "草稿不存在")
    try:
        paper_ingest.discard_draft(db, draft)
    except paper_ingest.IngestError as e:
        db.rollback()
        raise HTTPException(400, str(e))
    _audit(db, current_user, "paper_parse_discard", f"material:{draft.material_id}",
           f"放弃解析草稿 #{draft_id}")
    db.commit()
    return {"ok": True, "draft_id": draft_id, "status": draft.status}


# ============================ P4：答案上传（2026-11-09）============================
# 方案见 `docs/plans/答案上传_PDF与Excel多通道_方案_v1.md`（用户「按建议」批准 4 条决策）。
# 分工与导题一致：解析/校验/写入全在 `services/answer_ingest/`，端点只做鉴权+事务+审计+回包。
# 用户拍板：① 已有答案不同默认保留；② 推断层只给建议不自动填；③ 解析正文一起入库；
#          ④ 本次不做"按文件名自动匹配卷"（只按卷上传）。

#: 答案文件允许的扩展名（xlsx 走"一行一题"通道；txt 便于小批量手写）
ANSWER_EXTS = ("pdf", "docx", "xlsx", "xls", "txt", "csv")

#: P4（2026-11-13）：扫描答案件转后台后，草稿超过这个时长仍未完成 → 查询时判失败
_ANSWER_PARSE_STALE_SECONDS = 40 * 60
#: 测试用开关：`ANSWER_INLINE=1` 时扫描件也同步解析（与 `IMPORT_INLINE` 同思路），
#: 这样既有「上传即拿到 pending 草稿」的测试不用改。
_ANSWER_INLINE = _os.environ.get("ANSWER_INLINE") == "1"


def _answer_parse_job(draft_id: int, ext: str, abs_path: str,
                      session_factory=None) -> None:
    """后台线程：OCR/取答案 → 回写草稿（独立会话）。进度写 `draft.message`。

    `abs_path` 是**上传时留下的临时文件**，本函数负责在结束时删掉它（成功/失败都删）。
    """
    from datetime import datetime as _dt

    from ....core.database import SessionLocal
    from ....models.models import PaperAnswerDraft
    from ....services import answer_ingest

    s = (session_factory or SessionLocal)()
    try:
        draft = s.get(PaperAnswerDraft, draft_id)
        if draft is None:
            return

        def on_progress(text: str) -> None:
            try:
                draft.message = text[:500]
                draft.update_time = _dt.now()
                s.commit()
            except Exception:                      # 进度写失败不能拖死解析
                s.rollback()

        answer_ingest.fill_answer_draft(s, draft, ext=ext, abs_path=abs_path,
                                        progress_cb=on_progress)
        s.commit()
        logger.info("[materials] 答案解析完成 draft=%s status=%s 题数=%s",
                    draft_id, draft.status, draft.item_count)
    except Exception as e:                         # noqa: BLE001
        logger.warning("[materials] 答案解析失败 draft=%s: %s", draft_id, e, exc_info=True)
        try:
            s.rollback()
            draft = s.get(PaperAnswerDraft, draft_id)
            if draft is not None and draft.status != "discarded":
                draft.status = "failed"
                draft.message = f"解析失败：{e}"[:500]
                s.commit()
        except Exception:                          # noqa: BLE001
            logger.exception("[materials] 答案失败状态回写也失败 draft=%s", draft_id)
    finally:
        s.close()
        try:
            _os.unlink(abs_path)                   # 临时答案文件只活到解析结束
        except OSError:
            pass


def _fail_stale_answer_draft(db: Session, draft) -> None:
    """卡在 `parsing` 超过 40 分钟 → 判失败（多半是后台线程随重启没了）。"""
    if draft is None or getattr(draft, "status", "") != "parsing":
        return
    age = (datetime.now() - (draft.update_time or draft.create_time)).total_seconds()
    if age > _ANSWER_PARSE_STALE_SECONDS:
        draft.status = "failed"
        draft.message = "OCR 超时中断（>40 分钟），请重新上传"
        draft.update_time = datetime.now()
        try:
            db.commit()
        except Exception:                          # noqa: BLE001
            db.rollback()


@router.post("/admin/papers/{paper_id}/answers/parse",
             summary="上传答案文件并解析(管理员)")
async def admin_parse_answers(paper_id: int,
                              background_tasks: BackgroundTasks,
                              file: UploadFile = File(...),
                              allow_extra: bool = Form(False),
                              current_user: SysUser = Depends(get_current_user),
                              db: Session = Depends(get_db)):
    """上传答案解析（**PDF 是一等通道**）→ 解析成「答案草稿」，不直接写库。

    实测（4 套卷 / 397 题）：题号 397/397、答案自动识别 397/397，只有 1 题与题型不符需人看。
    写入前必须预览：答案错一位，学生看到的解析就对不上。

    `allow_extra=true`（2026-11-27 新增）：官方答案 PDF 可能比库里这套卷多几题
    （实测某卷答案到 98 题、库里只录 96 题）。默认仍按"题号越界=传错卷"拒绝；
    管理员确认是同一套卷后可以开启，越界题号会被剔除，其余校验（是否同一套卷）照跑。
    """
    _require_admin(current_user)
    name = (file.filename or "答案").replace("\\", "/").split("/")[-1][:255]
    ext = _os.path.splitext(name)[1].lower().lstrip(".")
    if ext not in ANSWER_EXTS:
        raise HTTPException(400, "答案文件仅支持 pdf / docx / xlsx / txt / csv")

    # D4（2026-11-14）：与原件上传同一套 —— 上限按扩展名（PDF 60MB / 其余 20MB）、
    # >8MB **流式落盘**。原来 `file.file.read()` 整读进内存 + 30MB 一刀切，
    # 26.79MB 的扫描答案件就是 26.79MB 峰值内存，且与材料上限不一致。
    from ....services import answer_ingest
    limit = material_files.max_bytes_for(ext)
    size = _upload_size_of(file.file)
    if size is not None and size > limit:
        raise HTTPException(400, f".{ext} 答案文件超过 {limit // 1024 // 1024}MB 上限")
    head = _read_head(file.file, 8)
    magic = MAGIC_BYTES.get("." + ext)
    if magic and head and not head.startswith(magic):
        raise HTTPException(400, "文件实际格式与扩展名不符")
    tmp_path = _spool_upload(file.file, ext)
    real = _os.path.getsize(tmp_path)
    if real == 0:
        try:
            _os.unlink(tmp_path)
        except OSError:
            pass
        raise HTTPException(400, "空文件不能上传")
    if real > limit:
        try:
            _os.unlink(tmp_path)
        except OSError:
            pass
        raise HTTPException(400, f".{ext} 答案文件超过 {limit // 1024 // 1024}MB 上限")
    keep_tmp = False                 # 起后台任务时由 job 负责删；其余路径这里删
    try:
        # P4（2026-11-13）：扫描答案件 OCR 要 3–7 分钟（24–43 页），同步跑会把请求挂死。
        # 判扫描只看前 3 页文字层（毫秒级），扫描件转后台 + 进度写 draft.message（零迁移）。
        scanned = ext == "pdf" and answer_ingest.pdf_text_layer_empty(tmp_path)
        if scanned and not _ANSWER_INLINE:
            from ....models.models import PaperAnswerDraft
            running = (db.query(PaperAnswerDraft)
                       .filter(PaperAnswerDraft.paper_id == paper_id,
                               PaperAnswerDraft.status == "parsing")
                       .order_by(PaperAnswerDraft.draft_id.desc()).first())
            if running is not None:
                age = (datetime.now()
                       - (running.update_time or running.create_time)).total_seconds()
                if 0 <= age <= _ANSWER_PARSE_STALE_SECONDS:
                    # 幂等：OCR 已经在跑就复用，别起第二个（双份 CPU，前一份还会被置 discarded）
                    payload = answer_ingest.draft_payload(db, running, with_items=True)
                    payload["ok"] = True
                    payload["reused"] = True
                    payload["can_edit"] = False
                    return payload
            from sqlalchemy.orm import sessionmaker
            draft = answer_ingest.create_answer_draft(
                db, paper_id=paper_id, ext=ext, source_name=name,
                actor_id=current_user.user_id, status="parsing", message="OCR 排队中")
            _audit(db, current_user, "answer_parse", f"paper:{paper_id}",
                   f"扫描件转 OCR 异步解析 {name}")
            db.commit()
            db.refresh(draft)
            factory = sessionmaker(bind=db.get_bind(), autocommit=False, autoflush=False)
            background_tasks.add_task(run_in_threadpool, _answer_parse_job,
                                      draft.draft_id, ext, tmp_path, factory)
            keep_tmp = True
            payload = answer_ingest.draft_payload(db, draft, with_items=True)
            payload["ok"] = True
            payload["can_edit"] = False
            return payload

        draft = answer_ingest.parse_answers(
            db, paper_id=paper_id, ext=ext, abs_path=tmp_path,
            source_name=name, actor_id=current_user.user_id, allow_extra=allow_extra)
        _audit(db, current_user, "answer_parse", f"paper:{paper_id}",
               f"解析答案 {name}（{draft.item_count} 题，{draft.status}）")
        db.commit()
        db.refresh(draft)
    except answer_ingest.AnswerIngestError as e:
        db.rollback()
        raise HTTPException(400, str(e))
    finally:
        if not keep_tmp:
            try:
                _os.unlink(tmp_path)
            except OSError:
                pass

    # 2026-11-12 修：这里原来回的是 `draft_payload(db, draft)`（with_items 默认 False），
    # 回包**没有 items**，而前端上传后直接读 `data.items` → 抽屉空表（提示"已解析 97 题"、
    # 表格却 0 行、按钮"确认写入 0 题"）。关掉重开走 `/answers/latest`（带 items）才正常。
    # 现在与 `/latest`、`/drafts/{id}` 回同一份形状；前端另留了"无 items 时补拉明细"的兜底。
    payload = answer_ingest.draft_payload(db, draft, with_items=True)
    payload["ok"] = draft.status != "failed"
    payload["can_edit"] = draft.status == "pending"
    return payload


@router.get("/admin/papers/{paper_id}/answers/latest", summary="取该卷最近一份答案草稿(管理员)")
async def admin_latest_answer_draft(paper_id: int,
                                    current_user: SysUser = Depends(get_current_user),
                                    db: Session = Depends(get_db)):
    """给「补答案」抽屉用：打开时先看有没有**未确认**的草稿，有就直接续上。

    为什么需要：管理员上传后如果先关掉抽屉，草稿会留在库里；没有这个入口就变成
    "看不见的待办"，下次又传一遍，草稿越堆越多。
    """
    _require_admin(current_user)
    from ....services import answer_ingest

    draft = answer_ingest.latest_of(db, paper_id)
    if draft is None:
        return {"exists": False}
    _fail_stale_answer_draft(db, draft)
    payload = answer_ingest.draft_payload(db, draft, with_items=True)
    payload["exists"] = True
    payload["can_edit"] = draft.status == "pending"
    return payload


@router.get("/admin/answers/drafts/{draft_id}", summary="答案草稿明细(管理员)")
async def admin_get_answer_draft(draft_id: int,
                                 current_user: SysUser = Depends(get_current_user),
                                 db: Session = Depends(get_db)):
    """预览：逐题答案 / 来源层级 / 推断建议 / 解析摘要 / 标记（冲突、未识别）。"""
    _require_admin(current_user)
    from ....models.models import PaperAnswerDraft
    from ....services import answer_ingest

    draft = db.query(PaperAnswerDraft).filter(
        PaperAnswerDraft.draft_id == draft_id).first()
    if not draft:
        raise HTTPException(404, "答案草稿不存在")
    _fail_stale_answer_draft(db, draft)
    return answer_ingest.draft_payload(db, draft, with_items=True)


@router.put("/admin/answers/drafts/{draft_id}/items", summary="改答案草稿(管理员)")
async def admin_update_answer_items(draft_id: int, body: dict,
                                    current_user: SysUser = Depends(get_current_user),
                                    db: Session = Depends(get_db)):
    """整表保存（人工补空 / 改冲突 / 采纳"推断建议"）。

    校验：题号必须属于该卷、题号不重复、答案只允许 A–D；错误一次说清，不留半套数据。
    """
    _require_admin(current_user)
    from ....models.models import PaperAnswerDraft
    from ....services import answer_ingest

    draft = db.query(PaperAnswerDraft).filter(
        PaperAnswerDraft.draft_id == draft_id).first()
    if not draft:
        raise HTTPException(404, "答案草稿不存在")
    items = body.get("items")
    if not isinstance(items, list):
        raise HTTPException(400, "items 必须是数组")
    try:
        answer_ingest.update_items(db, draft, items)
    except answer_ingest.AnswerIngestError as e:
        db.rollback()
        raise HTTPException(400, str(e))
    db.commit()
    db.refresh(draft)
    return answer_ingest.draft_payload(db, draft)


@router.post("/admin/answers/drafts/{draft_id}/apply", summary="写入答案解析(管理员)")
async def admin_apply_answer_draft(draft_id: int, body: dict | None = None,
                                   current_user: SysUser = Depends(get_current_user),
                                   db: Session = Depends(get_db)):
    """把答案与解析写进题库（**只动 `answer` / `answer_analysis` 两列**）。

    - 默认**只填空位**；库里已有不同答案计入 `kept`，要覆盖必须 `overwrite=true`（决策 Q1）；
    - **不重算历史成绩**：`exam_record` 一概不动，只影响之后的新考试；
    - 空答案但有解析的题只补解析（素材不浪费）。
    """
    _require_admin(current_user)
    body = body or {}
    from ....models.models import PaperAnswerDraft
    from ....services import answer_ingest

    draft = db.query(PaperAnswerDraft).filter(
        PaperAnswerDraft.draft_id == draft_id).first()
    if not draft:
        raise HTTPException(404, "答案草稿不存在")
    try:
        result = answer_ingest.apply_draft(db, draft, overwrite=bool(body.get("overwrite")))
    except answer_ingest.AnswerIngestError as e:
        db.rollback()
        # D3（2026-11-28 修）：草稿不是「待确认」时要把**真实原因**透出去。
        # 原来一律回「只有『待确认』的答案草稿可以写入」，把 OCR 环境坏 / 题号越界 /
        # 答案与卷冲突全盖住了——用户拿着这句提示无从下手（实测 13 套受影响）。
        _reason = (draft.message or "").strip()
        if draft.status == "failed":
            raise HTTPException(400, "答案解析失败，无法写入："
                                     + (_reason[:300] or "草稿没有留下失败原因")
                                     + "（重新上传答案文件可重试）")
        if draft.status == "parsing":
            raise HTTPException(400, "答案还在 OCR 解析中，请等解析完成后再写入")
        if draft.status == "applied":
            raise HTTPException(400, "这份答案草稿已经写入过了"
                                     + (f"：{_reason[:200]}" if _reason else ""))
        raise HTTPException(400, str(e))
    # D87（2026-11-26）实测缺口：`check_paper_match` 只挡「不足 60%」，60%~99% 覆盖率仍会写入成功；
    # 而卷里还有题没答案时，学生点「进入考试」照样被 exam_ready 拦下。这里把剩余缺口回报给前端。
    from ....models.models import PaperQuestionRelation, QuestionBank

    db.flush()          # autoflush=False：不 flush 数不到 apply_draft 刚改的 answer
    missing = (db.query(func.count(PaperQuestionRelation.question_id))
               .join(QuestionBank, QuestionBank.question_id == PaperQuestionRelation.question_id)
               .filter(PaperQuestionRelation.paper_id == draft.paper_id,
                       or_(QuestionBank.answer.is_(None),
                           func.trim(QuestionBank.answer) == ""))
               .scalar()) or 0
    if missing:
        result["missing"] = int(missing)
        result["note"] = (f"已写入 {result['filled']} 题，但这套卷还有 {missing} 题没答案，"
                          "学生暂时仍然开不了考（再补一份答案，或逐题录入）")
        # ★ 用户口径（2026-11-28 二次确认）：**管理端一律硬门槛**，学生端软门槛。
        #   - 管理端（本接口）：缺 1 题就整批 rollback + 400，不许留下"缺答案的可考卷"；
        #     要放松必须显式传 `"require_full": false`（目前无调用方这么传）。
        #   - 学生端（my_private_upload / answers patch）：先收下、卷置 exam_open=0，
        #     在描述里写「待补答案：缺 N 题」，补齐后自动转可开考。
        #
        # D2（2026-11-28 修）：这段判定原来写在 `db.commit()` **之后** —— 于是 400 已经返回、
        #   答案却已落库、草稿已被置 `applied`（再也不能重试）、审计还记了「写入答案 N 题」。
        #   实测 7 套中招（paper 5/13/24/25/28/36/39）。现在先数缺口 → require_full 命中就
        #   整批 rollback，再报 400，行为与文案（「未写入」）一致。
        if body.get("require_full", True):
            # 缺题题号：优先 `question_number`，为空时退 `question_order`（测试夹具/脏数据里
            # question_number 可能是 NULL，原先会拼出「第 None 题」这种没法看的提示）。
            _rows = (db.query(QuestionBank.question_number,
                              PaperQuestionRelation.question_order)
                     .join(PaperQuestionRelation,
                           PaperQuestionRelation.question_id == QuestionBank.question_id)
                     .filter(PaperQuestionRelation.paper_id == draft.paper_id,
                             or_(QuestionBank.answer.is_(None),
                                 func.trim(QuestionBank.answer) == ""))
                     .limit(60).all())
            _nums = sorted(int(n if n is not None else (o or 0)) for n, o in _rows)
            _head = "、".join(str(n) for n in _nums[:8])
            db.rollback()
            raise HTTPException(400, (
                f"这套卷还有 {missing} 题没答案（第 {_head} 题…），**未写入**。"
                "请补一份完整答案，或逐题录入后再发布"))
    _audit(db, current_user, "answer_apply", f"paper:{draft.paper_id}",
           f"写入答案 {result['filled']} 题"
           + (f"、覆盖 {result['overwritten']} 题" if result["overwritten"] else "")
           + (f"、保留 {result['kept']} 题" if result["kept"] else ""))
    db.commit()
    return {"ok": True, **result}


@router.delete("/admin/answers/drafts/{draft_id}", summary="放弃答案草稿(管理员)")
async def admin_discard_answer_draft(draft_id: int,
                                     current_user: SysUser = Depends(get_current_user),
                                     db: Session = Depends(get_db)):
    _require_admin(current_user)
    from ....models.models import PaperAnswerDraft
    from ....services import answer_ingest

    draft = db.query(PaperAnswerDraft).filter(
        PaperAnswerDraft.draft_id == draft_id).first()
    if not draft:
        raise HTTPException(404, "答案草稿不存在")
    try:
        answer_ingest.discard_draft(db, draft)
    except answer_ingest.AnswerIngestError as e:
        db.rollback()
        raise HTTPException(400, str(e))
    _audit(db, current_user, "answer_discard", f"paper:{draft.paper_id}",
           f"放弃答案草稿 #{draft_id}")
    db.commit()
    return {"ok": True, "draft_id": draft_id, "status": draft.status}


@router.delete("/admin/{material_id}/files/{file_id}", summary="删除单份原件(管理员)")
async def admin_delete_file(material_id: int, file_id: int,
                            current_user: SysUser = Depends(get_current_user),
                            db: Session = Depends(get_db)):
    """删除资料下的一份原件（C2b 补漏，2026-11-08）。

    场景：验收时把「模拟卷.pdf」误挂到了 2019 北京真题上——没有删除入口就只能删整条资料。
    口径：
      · 只删登记行；**同一内容（sha256）没有别的资料引用时**才删物理文件（存储是内容寻址的，
        别的资料可能引用同一份文件，无条件删会把人家正在用的文件删掉）；
      · 物理文件删失败（占用/权限）不阻断，`orphan_count()` 能对账出来；
      · 写审计（`delete_file`）。
    """
    _require_admin(current_user)
    row = db.query(MaterialFile).filter(
        MaterialFile.file_id == file_id,
        MaterialFile.material_id == material_id).first()
    if not row:
        raise HTTPException(404, "原件不存在或不属于该资料")

    info = material_files.delete_file(db, row)
    db.commit()
    _audit(db, current_user, "delete_file", f"material:{material_id}",
           f"file:{file_id} {info['physical_deleted'] and '物理文件已删' or '物理文件保留'}")
    db.commit()

    remaining = material_files.list_for_material(db, material_id)
    return JSONResponse({
        "ok": True,
        "deleted": info,
        "files": [material_files.serialize(f) for f in remaining],
    })


@router.patch("/admin/{material_id}/meta", summary="改试卷/讲义信息(管理员)")
async def admin_update_meta(material_id: int, body: dict,
                            current_user: SysUser = Depends(get_current_user),
                            db: Session = Depends(get_db)):
    """C2b（2026-11-08）：列表「改信息」→ 改标题 / 分类 / 试卷元数据。

    为什么只写 `study_material`、不写 `exam_paper`：见 `services/paper_meta_edit.py` 开头
    （跨域写会被 L4 模块边界门禁拦；且资料描述的是"原卷"，与在线卷的题量本就可能不同）。

    字段（全部非必填，`null`/空串 = 清除该项）：
      · `title` / `category`：普通资料字段；
      · `year` / `region_code`|`region_name` / `book_kind` / `volume` / `question_count` /
        `total_score` / `duration`：写进 `paper_meta`（JSON），优先级高于文件名解析；
      · `paper_code`：人读编号；传空串且资料未关联可作答卷时，系统按新元数据自动重算。
    """
    from ....services import paper_meta_edit

    _require_admin(current_user)
    m = db.query(StudyMaterial).filter(
        StudyMaterial.material_id == material_id,
        StudyMaterial.status >= 0).first()
    if not m:
        raise HTTPException(404, "资料不存在或已删除")

    changed: list = []

    if "title" in body:
        title = (body.get("title") or "").strip()
        if not title:
            raise HTTPException(400, "标题不能为空")
        if title != (m.title or ""):
            m.title = title[:200]
            changed.append("title")
    if "category" in body:
        category = (body.get("category") or "").strip() or None
        if category != m.category:
            m.category = category[:100] if category else None
            changed.append("category")
    # S4（2026-11-17）：科目此前不可改（前端也从不传），于是申论内容被落成公专后无法纠正。
    # Q-70(a)：改资料科目时同步一次在线卷，避免「资料显示申论、可作答卷还是公专」。
    # TEMP-DIAG（Q-72）：定位「传了 subject 但 changed=[]」
    if "subject" in body:
        want = (body.get("subject") or "").strip().lower()
        if want not in SUBJECTS:
            raise HTTPException(400, "科目只能是 xingce / shenlun / gongzhuan")
        if want != (m.subject or ""):
            m.subject = want
            changed.append("subject")
            try:
                from ....services import material_paper_sync
                sync = material_paper_sync.sync_material(db, m)
                if sync.get("note"):
                    changed.append(sync["note"])
            except Exception as exc:  # noqa: BLE001 — 同步失败不该阻断改科目本身
                changed.append("exam_paper_sync_failed:%s" % type(exc).__name__)
    # L1（2026-11-08）：投放位可改（D-L8）。改完立刻同步一次卷状态 —— 例如
    # both→library 要马上把已发布的卷落回 DRAFT，不能等到下次上架。
    if "placement" in body:
        if m.type != "paper":
            raise HTTPException(400, "只有试卷类资料才有投放位")
        want = (body.get("placement") or "").strip().lower()
        if want not in PLACEMENTS:
            raise HTTPException(400, "投放位只能是 exam（仅考试页）/ library（仅资料页）/ both（都投）")
        if want != (m.placement or "library"):
            m.placement = want
            changed.append("placement")
            from ....services import material_paper_sync
            sync = material_paper_sync.sync_material(db, m)
            if sync.get("note"):
                changed.append(sync["note"])

    meta_payload = {k: v for k, v in body.items()
                    if k in ("year", "region_code", "region_name", "book_kind",
                             "book_kind_label", "volume", "question_count",
                             "total_score", "duration")}
    if meta_payload or body.get("paper_meta_reset"):
        try:
            patch = paper_meta_edit.normalize_patch(meta_payload)
        except paper_meta_edit.MetaError as exc:
            raise HTTPException(400, str(exc))
        current = {} if body.get("paper_meta_reset") else paper_meta_edit.load_override(m)
        current.update(patch)
        # 全部清空后不留空 JSON，回到"按文件名解析"的状态
        current = {k: v for k, v in current.items() if v not in (None, "")}
        m.paper_meta = _json.dumps(current, ensure_ascii=False) if current else None
        changed.extend(sorted(patch))

    # 编号：显式传了就用传的；传空 + 未关联 + 能算出 → 自动重算
    if "paper_code" in body:
        want = (body.get("paper_code") or "").strip().upper()
        if want:
            clash = db.query(StudyMaterial).filter(
                StudyMaterial.paper_code == want,
                StudyMaterial.material_id != m.material_id,
                StudyMaterial.status >= 0).first()
            if clash:
                raise HTTPException(400, f"编号 {want} 已被资料 #{clash.material_id} 使用")
            if want != (m.paper_code or ""):
                m.paper_code = want
                m.badge = want
                changed.append("paper_code")
        else:
            merged = paper_meta_edit.merge_meta(m)
            merged["subject"] = m.subject or None
            suggestion = paper_meta_edit.suggest_paper_code(merged)
            if suggestion and suggestion != (m.paper_code or ""):
                m.paper_code = suggestion
                m.badge = suggestion
                changed.append("paper_code")

    db.commit()
    _audit(db, current_user, "update", f"material:{material_id}",
           "改信息：" + (", ".join(changed) if changed else "无变化"))
    db.commit()

    return JSONResponse({
        "ok": True,
        "changed": changed,
        "material": {"id": m.material_id, "title": m.title,
                     "category": m.category, "paper_code": m.paper_code,
                     "status": m.status, "type": m.type},
        "paper": (paper_registry.paper_block(db, m) if m.type == "paper" else None),
    })


@router.post("/admin/files/upload", summary="上传原件并建资料/挂附件(批量导入·单文件)")
async def admin_upload_file(
        file: UploadFile = File(...),
        subject: str = Form(...),
        type: str = Form("lecture"),
        category: str = Form(""),
        title: str = Form(""),
        material_id: Optional[int] = Form(None),
        placement: str = Form(""),
        auto_parse: str = Form("1"),
        publish: str = Form("0"),
        current_user: SysUser = Depends(get_current_user),
        db: Session = Depends(get_db)):
    """B2（2026-11-07）：**批量导入的单个文件入口**。

    为什么是"一次一个文件"而不是一次 50 个：50 个 × 20MB 放一个请求里既不能显示进度，
    失败整批重来；前端按队列逐个小请求发，进度、失败重试、跳过重复都能精确到行，
    服务端也不必为 2GB 请求体设超时。**数量（≤50）与总量（≤2GB）由前端队列把关**，
    服务端守**按类型**的单文件上限（`material_files.max_bytes_for`：PDF 60MB / 其余 20MB，
    2026-11-14 D3 起）；>8MB 走流式落盘，峰值内存与文件大小无关。

    两种用法：
      · 不带 `material_id` → **建一条资料**（`status=0` 未上架）+ 原件作 `primary`；
      · 带 `material_id` → 只挂 `attachment`（双格式配对：docx 主文件 + pdf 附件）。

    重复内容不报错、也不重复建：返回 `duplicate=true` 与已存在资料的 id
    （批量场景里"跳过"比"整批失败"有用）。
    """
    role = _staff_or_owner_gate(current_user)
    if subject not in SUBJECTS:
        raise HTTPException(400, "科目必选且有效")
    if type not in ("article", "lecture", "paper"):
        raise HTTPException(400, "文件类资料类型只能是 article / lecture / paper")

    # L1（2026-11-08）投放位：只有试卷类能选"仅考试页/仅资料页/都投"。
    # 默认值按 D-L2：试卷 = both（与改造前完全一致：学生既能看原卷也能考），
    # 其它类型恒 library（文章/讲义没有"考试页"这回事，传别的值直接 400 而不是静默忽略，
    # 因为静默忽略会让前端以为设置生效了）。
    want_placement = (placement or "").strip().lower()
    if want_placement and want_placement not in PLACEMENTS:
        raise HTTPException(400, "投放位只能是 exam（仅考试页）/ library（仅资料页）/ both（都投）")
    if type != "paper":
        if want_placement and want_placement != "library":
            raise HTTPException(400, "只有试卷类资料可以选投放位")
        target_placement = "library"
    else:
        target_placement = want_placement or "both"

    # W2（2026-11-09）：上传时可选「立即上架」。默认不上架（与"上架即审批"一致），
    # 只有显式 publish=1 才直接写成已上架并同步卷状态 —— 省掉"传完再去列表点一次"。
    want_publish = (publish or "0").strip().lower() in ("1", "true", "yes", "on")

    # 2026-11-13（P4）：真扫描试卷 41 页就有 56.97MB，原来 `file.file.read()` 一次读进内存
    # 再比 20MB 上限 → 真实真卷**根本传不进来**。现在：按类型取上限（PDF 60MB，其余 20MB），
    # 小文件仍走内存（快），大文件**流式落临时文件**再按 sha256 去重，峰值内存与文件大小无关。
    name = (file.filename or "未命名").replace("\\", "/").split("/")[-1][:255]
    ext = _os.path.splitext(name)[1].lower().lstrip(".")
    if ext not in material_files.ALLOWED_EXT_MIME:
        raise HTTPException(400, "仅支持 docx / doc / pdf / xlsx / xls 原件")
    stream = file.file
    tmp_path = None
    data: bytes | None = None
    try:
        size = _upload_size_of(stream)
        limit = material_files.max_bytes_for(ext)
        if size is not None and size > limit:
            raise HTTPException(400, f".{ext} 文件超过 {limit // 1024 // 1024}MB 上限")
        head = _read_head(stream, 8)              # 顺带把指针归零
        magic = MAGIC_BYTES.get("." + ext)
        if magic and head and not head.startswith(magic):
            raise HTTPException(400, "文件实际格式与扩展名不符")

        if size is not None and 0 < size <= _UPLOAD_MEM_LIMIT:
            data = stream.read()
            if not data:
                raise HTTPException(400, "空文件不能上传")
            sha = material_files.sha256_of_bytes(data)
        else:
            tmp_path = _spool_upload(stream, ext)
            real = _os.path.getsize(tmp_path)
            if real == 0:
                raise HTTPException(400, "空文件不能上传")
            if real > limit:
                raise HTTPException(400, f".{ext} 文件超过 {limit // 1024 // 1024}MB 上限")
            sha = material_files.sha256_of_file(tmp_path)
    except HTTPException:
        if tmp_path:
            try:
                _os.unlink(tmp_path)
            except OSError:
                pass
        raise
    # 同内容已存在（且资料没被删）→ 跳过，回已有 id，便于前端标"重复"
    dup = (db.query(MaterialFile, StudyMaterial)
           .join(StudyMaterial, StudyMaterial.material_id == MaterialFile.material_id)
           .filter(MaterialFile.sha256 == sha, StudyMaterial.status >= 0)
           .order_by(MaterialFile.file_id.asc()).first())
    if dup:
        dup_file, dup_material = dup
        if tmp_path:                       # 重复内容也要把临时文件清掉，别攒垃圾
            try:
                _os.unlink(tmp_path)
            except OSError:
                pass
        return JSONResponse({
            "duplicate": True, "created": False,
            "material_id": dup_material.material_id,
            "existing_file_id": dup_file.file_id,
            "file_name": dup_file.file_name,
            "title": dup_material.title,
        })

    target_material = None
    created_new = False          # 是否**本次新建**了资料（挂附件时必须为 False）
    if material_id is not None:
        target_material = db.query(StudyMaterial).filter(
            StudyMaterial.material_id == material_id,
            StudyMaterial.status >= 0).first()
        if not target_material:
            raise HTTPException(404, "要挂附件的资料不存在或已删除")
        # C2b：给**还没有任何原件**的资料补档时，这一份应当是主文件，
        # 否则会出现"只有附件、没有主文件"的畸形数据（补 2 套真题原卷时就会遇到）。
        has_files = (db.query(MaterialFile)
                     .filter(MaterialFile.material_id == material_id).first()) is not None
        role = "attachment" if has_files else "primary"
    else:
        role = "primary"

    try:
        paper_auto = None
        if target_material is None:
            stem = _os.path.splitext(name)[0][:200] or "未命名资料"
            # C2a 接线（2026-11-08）：试卷类上传时按**文件名**解析元数据，直接落人读编号。
            # 之前只有补录（C4）与改信息（C2b）会生成编号，B2 上传路径漏了这一步，
            # 结果「2024国考·公专题本.docx」导入后编号为空（验收时发现）。
            parsed_code = None
            if type == "paper":
                from ....services.paper_meta_parser import (
                    PaperMeta, build_paper_code, parse_paper_file_name)
                meta = parse_paper_file_name(stem)
                # ★ P1（2026-11-09）：文件名解析不出**科目**时，用上传表单里选的科目兜底。
                # 实测 #128「2016江西招警考试《人民警察基础知识》真题（部分）.docx」：
                # 年份/地区/卷别都能解析，唯独"人民警察基础知识"不在科目关键词里 →
                # build_paper_code 拒绝生成编号 → 列表里连「建卷」都不出现。
                if not getattr(meta, "subject", None):
                    meta = PaperMeta(**{**meta.as_dict(), "subject": subject})
                parsed_code = build_paper_code(meta)
            # 档 1（2026-11-26）：老师走同一导入链路，但落库即"私有 + 归属自己"。
            _owner_kw = ({"owner_id": current_user.user_id, "visibility": "private"}
                         if (getattr(current_user, "user_type", "") or "") == "teacher" else {})
            target_material = StudyMaterial(
                subject=subject, type=type,
                category=(category or None), title=(title or stem)[:200],
                badge=parsed_code, paper_code=parsed_code,
                placement=target_placement,
                # W2（2026-11-09）：默认未上架；`publish=1` 时直接上架（省掉"传完再点一次"）。
                # 上架仍要过一次 P5 联动，保证卷状态与资料状态一致（见下方 db.flush 之后的同步）。
                content="", status=(1 if want_publish else 0),
                creator_id=current_user.user_id, **_owner_kw)
            db.add(target_material)
            db.flush()
            created_new = True
        elif type == "paper" and want_placement and (target_material.placement or "library") != target_placement:
            # 给已有试卷补原件时可顺带改投放位；改完必须同步一次卷状态，
            # 否则 both→library 这种"撤出考试页"的操作要等下次上架才生效。
            target_material.placement = target_placement
            from ....services import material_paper_sync
            material_paper_sync.sync_material(db, target_material)

        # ★ P1（2026-11-09）上传即建卷：投放位落在「仅考试页 / 都投」时，上传当场建好可作答卷。
        #   · 用户决策 ①：只在考试相关投放位触发 —— 纯资料库不该平白多出 0 题草稿卷塞满题库；
        #   · 用户决策 ②：卷名 = 文件名去扩展名（不用资料展示标题），与原件同名最好认；
        #   · 幂等：ensure_paper_for_material 以 paper_code 为唯一键，同编号重复上传不建第二张，
        #     也不会把已发布卷改回草稿；
        #   · 编号解析不出来（缺年份/地区）时**绝不阻断上传**：资料照存，回包里给 hint，
        #     管理员在「改信息」补编号后仍可点「建卷」——这是 #128 的真实踩坑路径。
        if created_new and type == "paper" and target_placement in EXAM_PLACEMENTS:
            if not material_paper_link.paper_code_of(target_material):
                paper_auto = {
                    "created": False, "reason": "no_code",
                    "hint": "文件名里没解析出「年份 + 地区」，未自动建卷；"
                            "在「改信息」补编号后可点「建卷」",
                }
            else:
                try:
                    paper_auto = material_paper_link.paper_brief(
                        material_paper_link.ensure_paper_for_material(
                            db, target_material, actor_id=current_user.user_id,
                            paper_name=stem))
                    paper_auto["reason"] = None
                    paper_auto["hint"] = None
                except ValueError as exc:      # 理论上不会走到（已判过编号）
                    paper_auto = {"created": False, "reason": "invalid",
                                  "hint": str(exc)}
        if tmp_path:                       # 大文件：直接从临时文件流式入档（不经过内存）
            row = material_files.save_from_path(
                db, target_material.material_id, tmp_path, name,
                role=role, source="upload", uploader_id=current_user.user_id)
            _os.unlink(tmp_path)
            tmp_path = None
        else:
            row = material_files.save_bytes(
                db, target_material.material_id, data, name,
                role=role, source="upload", uploader_id=current_user.user_id)
        # C1：讲义 docx 上传后顺手抽大纲（字数/章节），列表与抽屉直接有数据
        if role == "primary" and name.lower().endswith(".docx"):
            try:
                doc_outline.apply_to_material(
                    db, target_material, material_files.resolve_abs_path(row))
            except Exception:      # 抽不出大纲不影响上传成功
                logger.warning("[materials] 讲义大纲抽取失败 material=%s",
                               target_material.material_id, exc_info=True)
        db.commit()
    except ValueError as exc:
        db.rollback()
        if tmp_path:
            try:
                _os.unlink(tmp_path)
            except OSError:
                pass
        raise HTTPException(400, str(exc))
    except OSError:
        db.rollback()
        if tmp_path:
            try:
                _os.unlink(tmp_path)
            except OSError:
                pass
        logger.exception("[materials] 原件写盘失败")
        raise HTTPException(503, "原件写入失败（磁盘不可用），请稍后重试")

    _audit(db, current_user, "upload_file",
           f"material:{target_material.material_id}",
           f"{name}（{role}）"
           + ("，立即上架" if want_publish and created_new else ""))
    if paper_auto:
        # 建卷是**独立可追溯**的动作（自动触发也要留痕），失败/跳过同样记一笔原因
        _audit(db, current_user, "auto_create_paper",
               f"material:{target_material.material_id}",
               (f"卷 {paper_auto.get('paper_code')} #{paper_auto.get('paper_id')}"
                if paper_auto.get("created")
                else f"跳过：{paper_auto.get('hint') or paper_auto.get('reason')}"))
    if want_publish and created_new:
        # 立即上架也要走 P5 联动（否则会出现"资料已上架但卷还是 DRAFT"，
        # 学生看不到刚传上来的真题 —— #127 就是这种）。
        from ....services import material_paper_sync
        sync_publish = material_paper_sync.sync_material(db, target_material)
        _audit(db, current_user, "status", f"material:{target_material.material_id}",
               "上传即上架" + (f"（卷 {sync_publish.get('after')}）" if sync_publish.get("after") else ""))
    db.commit()

    # ★ P3（2026-11-09）上传即导题：试卷主文件是 docx/pdf 时**当场解析**成待确认草稿。
    #   · 为什么不放后台任务：`SessionLocal` 在测试里指向**真实库**（conftest 只用 get_db
    #     覆盖了请求会话），后台任务会绕过覆盖写到生产库。同步解析用同一个 request session，
    #     既安全又能把「解析出多少题」直接回给前端；
    #   · 为什么解析失败不报错：上传本身已经成功（资料+原件+卷都在），解析只是增值步骤；
    #   · 耗时：docx 97 题 ≈0.2s，2024 国考 pdf 100 题+25 图 ≈1.5s（实测），可接受；
    #     批量导入是逐文件请求，进度条会照常往前走。
    parse_auto = None
    if (role == "primary" and type == "paper" and ext in PARSE_EXTS
            and (auto_parse or "1").strip().lower() not in ("0", "false", "no")):
        # P3（2026-11-13）：扫描件 OCR 要几分钟，**不在上传请求里同步跑**；
        # 回包给"已跳过"的说明，引导用户回列表点「导题」（异步 + 进度）。
        scanned_upload = False
        if ext == "pdf":
            from ....services.material_parser import parse_pdf_once
            try:
                scanned_upload = bool(parse_pdf_once(
                    material_files.resolve_abs_path(row)).get("scanned"))
            except Exception:                    # noqa: BLE001 — 判定失败按文字版走
                scanned_upload = False
        if scanned_upload:
            parse_auto = {
                "status": "skipped",
                "reason": "扫描件：请回列表点「导题」，后台 OCR 约 10–20 秒/页",
            }
        else:
            try:
                from ....services import paper_ingest
                draft = paper_ingest.parse_material(
                    db, target_material, ext=ext,
                    abs_path=material_files.resolve_abs_path(row),
                    actor_id=current_user.user_id)
                _audit(db, current_user, "paper_parse",
                       f"material:{target_material.material_id}",
                       f"上传即导题：{draft.item_count} 题（{draft.status}）")
                db.commit()
                db.refresh(draft)
                parse_auto = _draft_payload(db, draft, target_material)
                # ★ 用户决策（2026-11-28）：顺手把草稿确认入库（= 顺带导题）。
                #   不这么做的话，管理员上传完直接去「补答案」会撞
                #   「这张卷还没有题目：先导题，再补答案」，中间那步得人工点。
                #   质量闸门见 `_maybe_auto_confirm_draft`（题量≥3 且每题都有题干才入库）。
                parse_auto["auto_import"] = _after_upload_import(
                    db, target_material, current_user, row, draft)
                # D6（2026-11-28 修）：`parse_auto` 是在自动入库**之前**拼的，status 会一直停在
                # `pending`，与同一份响应里的 `auto_import.confirmed=true` 自相矛盾。
                # 这里直接取内存里的最新状态（`confirm_draft` 已置 confirmed）；注意不能用
                # `db.refresh()` —— 改动还没 flush，refresh 会读到库里的旧值 pending。
                parse_auto["status"] = draft.status
                _audit(db, current_user, "auto_import_questions",
                       f"material:{target_material.material_id}",
                       ("已自动导题 " + str(parse_auto["auto_import"].get("created")) + " 题"
                        if parse_auto["auto_import"].get("confirmed")
                        else "未自动导题：" + str(parse_auto["auto_import"].get("reason"))))
                db.commit()
            except Exception:       # noqa: BLE001 — 解析失败绝不影响上传结果
                db.rollback()
                logger.warning("[materials] 上传即导题失败 material=%s",
                               target_material.material_id, exc_info=True)

    return JSONResponse({
        "duplicate": False, "created": created_new,
        "material_id": target_material.material_id,
        "file": material_files.serialize(row),
        "title": target_material.title,
        # P1：投放位∈{exam,both} 的试卷上传会当场建卷；前端据此提示「已建卷/未建卷原因」
        "paper": paper_auto,
        # P3：docx/pdf 试卷上传会当场解析出「待确认」草稿；前端提示「已拆出 N 题，去确认」
        "parse": parse_auto,
        # W2：是否本次就上架了（前端据此提示「已上架 / 仍是未上架」）
        "published": bool(want_publish and created_new),
        "status": target_material.status,
    })


@router.post("/admin", summary="创建资料(管理员)")
async def admin_create(body: dict,
                       current_user: SysUser = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    """建一条资料。**默认未上架**（W2 / 方案 D1，2026-11-09）。

    为什么改默认：以前 `POST /admin` 不带 status 时走模型默认 `status=1`，
    也就是"建好就等于审批通过、学生立刻可见"——与「上架即审批」的唯一真源冲突。
    现在：
      · 不传 status → **0（未上架）**，要上线必须显式点「上架」或传 `status=1`；
      · 同内容（`content_hash`）已存在且未删除 → 409 并回已有 id，不再产生第二条；
      · `status` 只接受 0/1。
    """
    _require_admin(current_user)
    data = _validate_material_body(body)
    _finalize_classification(db, data)

    status = body.get("status", 0)
    if status not in (0, 1):
        raise HTTPException(400, "status 只能是 0（未上架）或 1（已上架）")

    content_hash = _material_content_hash(data)
    if content_hash:
        dup_id = _find_duplicate_material_id(db, content_hash, current_user.user_id)
        if dup_id:
            raise HTTPException(409, f"与已有资料 #{dup_id} 内容重复（同内容不重复建）")

    # 档 1（2026-11-26）：老师走同一条导入链路，但落库即"私有 + 归属自己"，
    # 这样他能在「我的资料」看到、且发布给学生时按 owner 校验。
    # 2026-11-29（合并后修）：这里曾留一段 `if role == "teacher":` 的重复赋值，而该函数
    # 内根本没有 `role` 变量 → 管理员调用 POST /admin 必抛 NameError（pytest 51 条失败里
    # 的 materials_admin_search / admin 建资料用例就是它）。`_owner_kw` 已等价覆盖三字段，直接删。
    _owner_kw = ({"owner_id": current_user.user_id, "visibility": "private"}
                 if (getattr(current_user, "user_type", "") or "") == "teacher" else {})
    m = StudyMaterial(**data, status=status, content_hash=(content_hash or None),
                      creator_id=current_user.user_id, **_owner_kw)
    db.add(m)
    db.commit()
    db.refresh(m)
    _audit(db, current_user, "create", f"material:{m.material_id}",
           f"{m.title}（{'已上架' if status else '未上架'}）")
    db.commit()
    return {"id": m.material_id, "status": status,
            "duplicate": False, "content_hash": content_hash or None}


@router.put("/admin/{material_id}", summary="更新资料(管理员)")
async def admin_update(material_id: int, body: dict,
                       current_user: SysUser = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    role = _staff_or_owner_gate(current_user)  # T73
    m = db.query(StudyMaterial).filter(
        StudyMaterial.material_id == material_id).first()
    if not _owner_ok(current_user, m):  # T73：老师只能改自己的
        raise HTTPException(404, "资料不存在")
    if not m:
        raise HTTPException(404, "资料不存在")
    data = _validate_material_body(body, partial=True)
    if "category" in data or "point_id" in data:
        subj = data.get("subject") or m.subject
        if "category" in data:
            data["category"] = _validate_category(db, subj, data["category"])
        if "point_id" in data:
            data["point_id"] = _validate_point(db, subj, data["point_id"])
    for k, v in data.items():
        setattr(m, k, v)
    db.commit()
    _audit(db, current_user, "update", f"material:{material_id}")
    db.commit()
    return {"ok": True}


@router.put("/admin/{material_id}/status", summary="上架/下架(管理员)")
async def admin_set_status(material_id: int, body: dict,
                           current_user: SysUser = Depends(get_current_user),
                           db: Session = Depends(get_db)):
    role = _staff_or_owner_gate(current_user)  # T73
    st = body.get("status")
    if st not in (0, 1):
        raise HTTPException(400, "status 只能为 0 或 1")
    m = db.query(StudyMaterial).filter(
        StudyMaterial.material_id == material_id).first()
    if not _owner_ok(current_user, m):  # T73：老师只能改自己的
        raise HTTPException(404, "资料不存在")
    if not m:
        raise HTTPException(404, "资料不存在")
    prev = m.status
    m.status = st
    if prev == -1:
        # ID 方案 A（2026-11-08）：从回收站恢复 → 排到列表最前面。
        # 只改排序键 `list_time`，**不改 `create_time`**（"上传时间"列必须保持真实）；
        # 倒序编号下该行随即拿到"当前最大序号"（= total），等价于"新号"且不复用旧号。
        m.list_time = datetime.now()
    # P5（2026-11-08）：资料可见性 → 可作答性（方案《试卷管理收敛》§2.3）。
    # 与状态变更、审计写在同一个事务里：要么全成，要么全不成。
    from ....services import material_paper_sync
    sync = material_paper_sync.sync_material(db, m)
    # 从回收站（status=-1）回到 0/1 记为「恢复资料」，与普通上/下架在审计里可区分
    base = (("恢复为" + ("上架" if st == 1 else "未上架")) if prev == -1
            else ("上架" if st == 1 else "下架"))
    detail = f"{base}；{sync['note']}" if sync.get("note") else base
    _audit(db, current_user, "restore" if prev == -1 else "status",
           f"material:{material_id}", detail)
    db.commit()
    return {"ok": True, "paper_sync": _paper_sync_payload(sync)}


@router.patch("/admin/batch-meta", summary="批量改资料信息(管理员)")
async def admin_batch_meta(
    body: dict,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """D7（2026-11-15）：一次改多条的 **科目 / 分类 / 投放位**（只改传进来的字段）。

    背景：列表早就有"勾选 + 批量上架/下架/删除"，但没有批量改信息——38 份卡片统一改科目
    只能逐条点「改信息」。这里按与单条 `PATCH /admin/{id}/meta` **完全同口径**实现，避免两套校验。

    body::

        {"ids": [116, 117], "subject": "gongzhuan", "category": "行测", "placement": "both"}

    规则：
      · ids 1–100 条、自动去重；`status<0`（回收站）的进 `skipped: deleted`；
      · 三个字段至少给一个；`subject` 必须在允许科目里；`placement` ∈ exam/library/both；
      · `placement` **只对试卷类生效**，批次里的非试卷进 `skipped: not_paper`，不整批失败；
      · 改了投放位的试卷逐条 `material_paper_sync.sync_material()`（与单条改信息同一路径）；
      · 审计一条 `batch_update_meta`。

    ⚠️ 路由顺序：与 `DELETE /admin/batch` 同一个坑 —— 必须声明在任何
    `/admin/{material_id}...` 动态段之前（本例是 PATCH，且 `batch-meta` 与 `{id}/meta` 段数不同，
    但仍按"批量在前"的既有约定放这里）。
    """
    _require_admin(current_user)

    raw_ids = body.get("ids") or []
    if not isinstance(raw_ids, (list, tuple)):
        raise HTTPException(400, "ids 必须是数组")
    ids: list = []
    for v in raw_ids:
        try:
            n = int(v)
        except (TypeError, ValueError):
            continue
        if 0 < n and n not in ids:
            ids.append(n)
    if not ids:
        raise HTTPException(400, "ids 不能为空")
    if len(ids) > 100:
        raise HTTPException(400, "一次最多改 100 条")

    fields = [k for k in ("subject", "category", "placement") if k in body]
    if not fields:
        raise HTTPException(400, "至少要改一项（subject / category / placement）")

    subject = None
    if "subject" in body:
        subject = (body.get("subject") or "").strip()
        if subject not in _SUBJECT_LABEL:
            raise HTTPException(400, "科目只能是 xingce / shenlun / gongzhuan")

    category_given = "category" in body
    category = (body.get("category") or "").strip() or None
    if category and len(category) > 100:
        raise HTTPException(400, "分类太长（≤100 字）")

    placement = None
    if "placement" in body:
        placement = (body.get("placement") or "").strip().lower()
        if placement not in PLACEMENTS:
            raise HTTPException(400, "投放位只能是 exam（仅考试页）/ library（仅资料页）/ both（都投）")

    targets = (db.query(StudyMaterial)
                 .filter(StudyMaterial.material_id.in_(ids)).all())
    by_id = {m.material_id: m for m in targets}
    updated = 0
    skipped: list = []
    syncs: list = []
    for mid in ids:
        m = by_id.get(mid)
        if m is None or (m.status or 0) < 0:
            skipped.append({"id": mid, "reason": "deleted"})
            continue
        # 2026-11-28 用户口径：学生自己上传的试卷管理端只读
        from ....services.material_permissions import is_student_uploaded
        if is_student_uploaded(db, m):
            skipped.append({"id": mid, "reason": "student_uploaded"})
            continue
        if placement and (m.type or "") != "paper":
            skipped.append({"id": mid, "reason": "not_paper"})
            continue
        if subject and subject != (m.subject or ""):
            m.subject = subject
        if category_given and category != m.category:
            m.category = category
        if placement and placement != (m.placement or "library"):
            m.placement = placement
            from ....services import material_paper_sync
            syncs.append(material_paper_sync.sync_material(db, m))
        updated += 1

    db.flush()
    _audit(db, current_user, "batch_update_meta", f"updated={updated}",
           f"改信息：{','.join(fields)}" + (f"；跳过 {len(skipped)} 条" if skipped else ""))
    db.commit()
    changed = [p for p in (_paper_sync_payload(s) for s in syncs) if p and p.get("changed")]
    return {"updated": updated, "fields": fields, "skipped": skipped,
            "paper_sync": changed}


@router.delete("/admin/batch", summary="批量删除资料(管理员)")
async def admin_batch_delete(
    body: dict,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """批量删除多条资料（软删除）。body.ids 为资料 ID 数组。

    2026-11-07 裁定 B：与单条删除一致改为 `status=-1`，不再物理删行、不再清学习进度。
    返回 `deleted` = 本次真正被标记为删除的条数（已删除的不重复计数）。

    ⚠️ **路由顺序**：本路由必须声明在 `DELETE /admin/{material_id}` **之前**。
    FastAPI/Starlette 按声明顺序匹配，`/admin/batch` 若排在动态段之后会被当成
    `material_id="batch"` → 422「Input should be a valid integer」（实测：批量删除从来没调通过）。
    """
    _require_admin(current_user)
    ids = body.get("ids", [])
    if not ids:
        raise HTTPException(400, "ids 不能为空")

    # 2026-11-08（P5）：改为逐条置 -1（原来是 bulk update），原因是联动要按 ORM 对象
    # 计算「同编号是否还有其它已上架资料」，bulk update 用 synchronize_session=False
    # 会让会话里的 status 仍是旧值，导致该下架的卷没下架。条数由前端勾选，量级很小。
    targets = (db.query(StudyMaterial)
               .filter(StudyMaterial.material_id.in_(ids),
                       StudyMaterial.status >= 0)
               .all())
    # 2026-11-28 用户口径：学生自己上传的试卷管理端不能删（逐条过滤，其余照删）
    from ....services.material_permissions import is_student_uploaded as _isu
    _blocked = [m.material_id for m in targets if _isu(db, m)]
    if _blocked:
        targets = [m for m in targets if m.material_id not in _blocked]
    for m in targets:
        m.status = -1
    from ....services import material_paper_sync
    syncs = material_paper_sync.sync_materials(db, targets)
    deleted = len(targets)
    note = material_paper_sync.note_of_many(syncs)
    _audit(db, current_user, "batch_delete",
           f"deleted={deleted}" + (f"；{note}" if note else ""))
    db.commit()
    changed = [p for p in (_paper_sync_payload(s) for s in syncs)
               if p and p.get("changed")]
    return {"deleted": deleted, "paper_sync": changed,
            "blocked_student_uploaded": _blocked}


@router.delete("/admin/{material_id}", summary="删除资料(管理员)")
async def admin_delete(material_id: int,
                       current_user: SysUser = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    """软删除（`status=-1`），不物理删行。

    2026-11-07 用户裁定 B：统一为软删除，与《试卷管理收敛_单一入口与上架即审批_方案_v1.md》§2.2
    「（删除）|-1|软删除，不参与列表与统计」一致。原实现是 `db.delete(m)` 物理删除 + 清学习进度，
    误删后无法恢复（实测 121/122 两条就是这样消失的）。

    - **不移除 `UserMaterialProgress`**：恢复后学生学习进度还在；彻底清理由后续「回收站·彻底删除」承担。
    - **幂等**：对已删除行再次删除返回 `{"ok": true, "already_deleted": true}`，不报 404。
    - **恢复**：`PUT /admin/{id}/status` 传 `status=0`（恢复为未上架）。
    """
    _require_admin(current_user)
    m = db.query(StudyMaterial).filter(
        StudyMaterial.material_id == material_id).first()
    if not m:
        raise HTTPException(404, "资料不存在")
    if m.status == -1:
        return {"ok": True, "already_deleted": True}
    title = m.title
    m.status = -1
    # P5（2026-11-08）：删除即"不可见"，与下架同语义 → 关联卷同步 DRAFT（同事务）
    from ....services import material_paper_sync
    sync = material_paper_sync.sync_material(db, m)
    detail = f"{title}；{sync['note']}" if sync.get("note") else title
    _audit(db, current_user, "delete", f"material:{material_id}", detail)
    db.commit()
    return {"ok": True, "paper_sync": _paper_sync_payload(sync)}


# ============================ 统计概览 & 批量操作（Task3/4）============================

@router.get("/admin/stats", summary="统计概览(管理员)")
async def admin_stats(
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """返回资料总量、按类型/科目/状态的分布统计。

    口径（2026-11-07 修正，用户裁定 A）：**全部聚合统一排除软删除（status = -1）**。
    原实现 `total = count(*)` 把已删除也算进总数，而 `by_status` 只取 1/0 两档，
    导致「已上架 + 未上架 ≠ 总资料」（实测差 5 条：114 vs 119），`by_type` 也虚高。
    现在 total / by_type / by_subject / by_status 用同一个过滤条件，满足：
        total == sum(by_type) == sum(by_subject) == published + draft + 其它在用状态
    """
    _require_admin(current_user)

    alive = StudyMaterial.status >= 0   # 排除软删除（-1）；学生个人库 status=2 仍计入

    total = (db.query(func.count(StudyMaterial.material_id))
             .filter(alive).scalar() or 0)

    type_rows = (
        db.query(StudyMaterial.type, func.count(StudyMaterial.material_id))
        .filter(alive)
        .group_by(StudyMaterial.type)
        .all()
    )
    type_stats = dict(type_rows)

    subject_rows = (
        db.query(StudyMaterial.subject, func.count(StudyMaterial.material_id))
        .filter(alive)
        .group_by(StudyMaterial.subject)
        .all()
    )
    subject_stats = dict(subject_rows)

    status_rows = (
        db.query(StudyMaterial.status, func.count(StudyMaterial.material_id))
        .filter(alive)
        .group_by(StudyMaterial.status)
        .all()
    )
    status_stats = dict(status_rows)

    return {
        "total": total,
        "by_type": {
            "video_intro": type_stats.get("video_intro", 0),
            "video_advanced": type_stats.get("video_advanced", 0),
            "article": type_stats.get("article", 0),
            "card": type_stats.get("card", 0),
            "lecture": type_stats.get("lecture", 0),
            "paper": type_stats.get("paper", 0),
        },
        "by_subject": {
            "xingce": subject_stats.get("xingce", 0),
            "shenlun": subject_stats.get("shenlun", 0),
            "gongzhuan": subject_stats.get("gongzhuan", 0),
        },
        "by_status": {
            "published": status_stats.get(1, 0),
            "draft": status_stats.get(0, 0),
            # 学生个人库（status=2）单列，避免它悄悄混进"未上架"里
            "personal": status_stats.get(2, 0),
            "deleted": (db.query(func.count(StudyMaterial.material_id))
                        .filter(StudyMaterial.status == -1).scalar() or 0),
        },
    }


@router.post("/admin/batch", summary="批量创建资料(管理员)")
async def admin_batch_create(
    body: dict,
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """批量创建多条资料。body.items 为资料对象数组。

    W2（2026-11-09）与单条创建对齐：
      · **默认未上架**（`status=0`，可在 items 里显式传 1）；
      · 同内容（`content_hash`）**跳过**而不是整批失败 —— 批量场景里"跳过重复"比"整批回滚"有用，
        跳过的会在回包里以 `skipped_duplicates` 列出来（含已存在的 id）。
    """
    _require_admin(current_user)
    items = body.get("items", [])
    if not items:
        raise HTTPException(400, "items 不能为空")
    limit = 100
    if len(items) > limit:
        raise HTTPException(400, f"单次最多 {limit} 条")

    # 2026-11-09（用户点单）：一键上架。`publish=true` 覆盖 items 里各自的 status，
    # 并且**必须走 P5 联动**——否则会出现"资料已上架、卷还是 DRAFT、学生考不了"
    # （#127 那次就是这种：状态写 1 但没同步卷）。
    publish = bool(body.get("publish"))

    created_ids = []
    created_objs = []
    skipped = []
    for item in items:
        data = _validate_material_body(item)
        _finalize_classification(db, data)   # P2.4：批量建卡同样走两级自动分类
        status = 1 if publish else item.get("status", 0)
        if status not in (0, 1):
            raise HTTPException(400, "status 只能是 0（未上架）或 1（已上架）")
        content_hash = _material_content_hash(data)
        if content_hash:
            dup_id = _find_duplicate_material_id(db, content_hash, current_user.user_id)
            if dup_id:
                skipped.append({"title": data.get("title"), "existing_id": dup_id})
                continue
        # 2026-11-09：批量建「试卷资料」时也要能带上关联键与投放位，
        # 否则 P5 联动取不到卷（`paper_code` 为空 → skipped=empty_code），
        # 一键上架就只改了资料状态、卷仍是 DRAFT。两个字段都做显式校验。
        placement = (item.get("placement") or "").strip().lower()
        if placement and placement not in ("exam", "library", "both"):
            raise HTTPException(400, "placement 只能是 exam（仅考试页）/ library（仅资料页）/ both")
        paper_code = (item.get("paper_code") or "").strip() or None
        m = StudyMaterial(**data, status=status, content_hash=(content_hash or None),
                          creator_id=current_user.user_id,
                          paper_code=paper_code, placement=(placement or None))
        db.add(m)
        db.flush()
        created_ids.append(m.material_id)
        created_objs.append(m)

    db.commit()
    _audit(db, current_user, "batch_create", f"created={len(created_ids)}",
           f"批量建资料 {len(created_ids)} 条"
           + ("，一键上架" if publish and created_ids else "")
           + (f"，跳过重复 {len(skipped)} 条" if skipped else ""))
    db.commit()

    # P5 联动：批量上架时把对应可作答卷一并置为 PUBLISHED（不 commit 由这里统一提交）
    syncs: list = []
    if publish and created_objs:
        from ....services import material_paper_sync
        syncs = material_paper_sync.sync_materials(db, created_objs)
        note = material_paper_sync.note_of_many(syncs)
        if note:
            _audit(db, current_user, "status", f"materials:{len(created_objs)}", note)
        db.commit()

    return {"created": len(created_ids), "material_ids": created_ids,
            "skipped_duplicates": skipped,
            "published": len(created_objs) if publish else 0,
            "paper_sync": [s for s in syncs if s.get("changed")]}


@router.get("/admin/import-records", summary="导入记录列表(管理员)")
async def admin_import_records(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user: SysUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """查询导入记录分页列表。"""
    _require_admin(current_user)
    q = db.query(MaterialImportRecord)
    total = q.count()
    rows = (
        q.order_by(MaterialImportRecord.import_id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    items = []
    for r in rows:
        items.append({
            "import_id": r.import_id,
            "file_name": r.file_name,
            "file_type": r.file_type,
            "file_size": r.file_size,
            "parse_status": r.parse_status,
            "uploader_id": r.uploader_id,
            "create_time": r.create_time.isoformat() if r.create_time else None,
        })
    return {"total": total, "items": items}


# ============================ 智能导入（内容工厂四步流）============================

from fastapi import BackgroundTasks  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402
from starlette.concurrency import run_in_threadpool  # noqa: E402

ALLOWED_DOC_EXT = {".docx", ".xlsx", ".pdf"}
#: D3（2026-11-14）：docx 仍是 20MB；**PDF 已放宽到 60MB**（扫描试卷/讲义能到 26–57MB），
#: 上限口径统一走 `material_files.max_bytes_for()`，不再在这里各写一份。
DOC_SIZE_LIMIT = 20 * 1024 * 1024       # 仅 docx 使用（PDF 见 max_bytes_for）
XLSX_SIZE_LIMIT = 5 * 1024 * 1024
CARD_ROW_LIMIT = 500


def _save_tmp(file: UploadFile) -> tuple:
    """落临时文件并返回 `(路径, 扩展名, sha256)`。

    B3（2026-11-07）新增 sha256：用于**同一文件重复上传**的拦截。
    为什么用文件字节哈希而不是标题/内容：用户重复上传同一个 docx 时，文件名、
    大小、字节都相同，这是最不容易误判的"同一份东西"证据；
    不同文件名的同内容仍由 confirm 阶段的内容哈希去重负责。

    D3（2026-11-14）：原来只有「20MB 一刀切」，26.79MB 的扫描讲义会被 400 挡住，
    与原件上传（PDF 60MB）不一致。现在按扩展名取上限；>8MB 走**流式落盘**，
    峰值内存与文件大小无关（与 `admin_upload_file` 同一套）。
    """
    ext = _os.path.splitext(file.filename or "")[1].lower()
    if ext not in ALLOWED_DOC_EXT:
        raise HTTPException(400, "仅支持 docx/xlsx/pdf")
    kind = ext.lstrip(".")
    limit = (XLSX_SIZE_LIMIT if ext == ".xlsx"
             else (DOC_SIZE_LIMIT if kind == "docx" else material_files.max_bytes_for(kind)))
    stream = file.file
    size = _upload_size_of(stream)
    if size is not None and size > limit:
        raise HTTPException(400, f".{kind} 文件超过 {limit // 1024 // 1024}MB 上限")
    head = _read_head(stream, 8)
    magic = MAGIC_BYTES.get(ext)
    if magic and head and not head.startswith(magic):
        raise HTTPException(400, "文件实际格式与扩展名不符")

    UPLOAD_TMP_DIR.mkdir(parents=True, exist_ok=True)
    tmp_path = UPLOAD_TMP_DIR / f"{_uuid.uuid4().hex}{ext}"
    if size is not None and 0 < size <= _UPLOAD_MEM_LIMIT:
        content = stream.read()
        if not content:
            raise HTTPException(400, "空文件不能上传")
        tmp_path.write_bytes(content)
        return str(tmp_path), ext, _hashlib.sha256(content).hexdigest()

    # 大文件（或拿不到大小）：流式写 + 边写边算 sha256
    stream.seek(0)
    digest = _hashlib.sha256()
    total = 0
    with open(tmp_path, "wb") as out:
        while True:
            chunk = stream.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                out.close()
                try:
                    _os.unlink(tmp_path)
                except OSError:
                    pass
                raise HTTPException(400,
                                    f".{kind} 文件超过 {limit // 1024 // 1024}MB 上限")
            digest.update(chunk)
            out.write(chunk)
    if total == 0:
        try:
            _os.unlink(tmp_path)
        except OSError:
            pass
        raise HTTPException(400, "空文件不能上传")
    return str(tmp_path), ext, digest.hexdigest()


# 重复上传检测只看「已确认入库」的记录。
# 为什么不含 success（已解析未确认）：管理员解析完关掉对话框/换个科目再来一次是正常操作，
# 若把未确认记录也算"导入过"，他会被自己刚才那次上传挡住（实测踩到）。
# 已经建出资料的记录一定是 consumed，所以真重复仍然拦得住。
_IMPORT_DONE_STATUS = ("consumed", "success", "processing")


def _find_same_file_import(db: Session, file_name: str, file_size: int,
                           sha256: str) -> Optional[MaterialImportRecord]:
    """找"同一个文件"此前**已确认入库**的导入记录（同名 + 同大小 + 同 sha256）。

    候选按同名同大小先过滤（通常只有个位数），再逐个比对 parse_result._sha256，
    避免为了一个字段加列迁移（`material_file` 表在 B1 才建，届时改用正式列）。
    """
    candidates = (db.query(MaterialImportRecord)
                  .filter(MaterialImportRecord.file_name == file_name,
                          MaterialImportRecord.file_size == file_size,
                          MaterialImportRecord.parse_status.in_(_IMPORT_DONE_STATUS))
                  .order_by(MaterialImportRecord.import_id.desc())
                  .all())
    for rec in candidates:
        try:
            stored = _json.loads(rec.parse_result or "{}").get("_sha256")
        except (TypeError, ValueError):
            stored = None
        if stored == sha256:
            return rec
    return None


def _stash_fingerprint(db: Session, rec: MaterialImportRecord, sha256: str) -> None:
    """把文件指纹写进 parse_result（JSON 列，零迁移），供下次上传比对。"""
    result = _load_result(rec)
    result["_sha256"] = sha256
    result.setdefault("_tmp", "")
    rec.parse_result = _json.dumps(result, ensure_ascii=False)
    _commit_material_import(db, rec)


def _row_content_hash(m, *, allow_title_fallback: bool = True) -> str:
    """按**已入库行**重算内容哈希（与 `_material_content_hash` 同口径）。

    为什么需要：W2（2026-11-09）之前入库的 98 条资料 `content_hash` 是 NULL，
    而 `_find_duplicate_material_id` 只比这一列 → 老资料永远查不到重。
    回填脚本与"去重兜底"共用本函数，保证两处算法一致（改口径只改这一处）。
    """
    if (getattr(m, "type", "") or "") == "card":
        raw = f"{getattr(m, 'card_front', '') or ''}{getattr(m, 'card_back', '') or ''}"
    else:
        raw = getattr(m, "content", "") or ""
        if not raw and allow_title_fallback:
            # 与 `_material_content_hash` 的兜底一致：正文为空时用 标题+摘要。
            # 回填脚本会传 False，避免"无正文的试卷行"按标题算出一个可被误撞的 hash。
            raw = f"{getattr(m, 'title', '') or ''}{getattr(m, 'summary', '') or ''}"
    raw = (raw or "").strip()
    if not raw:
        return ""
    from ....services.material_sanitizer import content_cleaner
    return content_cleaner.calculate_content_hash(raw)


def _find_duplicate_material_id(db: Session, content_hash: str,
                                user_id: Optional[int] = None) -> Optional[int]:
    """按内容哈希找已入库的同内容资料 id。

    与 `MaterialDeduplicator.check_duplicate` 的差别：这里**直接比 `content_hash` 列**，
    与入库时写入的哈希同一口径（`calculate_content_hash` 会再清洗一次，
    拿原始字符串去算 MD5 有可能对不上）。口径同样排除软删除（status=-1），
    否则"删掉后重新导入"会被自己挡住。

    **兜底（2026-11-12）**：W2 之前入库的老资料该列为 NULL，按列比永远查不到；
    列匹配未命中时，只扫 `content_hash IS NULL` 的未删除行逐行重算（回填后是空集，
    成本≈0；上限 500 行防意外），命中即视为重复。
    """
    q = db.query(StudyMaterial.material_id).filter(
        StudyMaterial.content_hash == content_hash,
        StudyMaterial.status >= 0)
    if user_id is not None:
        # 私有卡（status=2）只在"自己的库"内参与去重，避免泄露别人有同内容
        q = q.filter(or_(StudyMaterial.status != 2,
                         StudyMaterial.creator_id == user_id))
    row = q.order_by(StudyMaterial.material_id.asc()).first()
    if row:
        return row[0]

    if not content_hash:
        return None
    legacy = db.query(StudyMaterial).filter(
        StudyMaterial.content_hash.is_(None),
        StudyMaterial.status >= 0)
    if user_id is not None:
        legacy = legacy.filter(or_(StudyMaterial.status != 2,
                                   StudyMaterial.creator_id == user_id))
    for m in legacy.order_by(StudyMaterial.material_id.asc()).limit(500).all():
        if _row_content_hash(m) == content_hash:
            return m.material_id
    return None


def _load_result(rec: MaterialImportRecord) -> dict:
    try:
        return _json.loads(rec.parse_result or "{}")
    except (TypeError, ValueError):
        return {}


def _migrate_images(import_id: int, result: dict, db: Session | None = None,
                    user_id: int | None = None) -> None:
    """把 parse_result.images 的临时图片迁入正式存储并改写 html 引用。

    F3 开启时写入对象存储，HTML 改写为 /media/{asset_id}；关闭时保留原
    uploads/materials/images/ 目录行为。图片字节只在确认入库时固化。
    """
    html = result.get("html") or ""
    dest_dir = UPLOAD_IMG_DIR / f"import_{import_id}"
    use_media = bool(settings.MEDIA_STORE_ENABLED and db is not None)

    def _persist(src: _Path, original_name: str) -> str:
        if use_media:
            try:
                with open(src, "rb") as fh:
                    asset = media_service.store_file(
                        db, fh, kind="material_image",
                        original_name=original_name, created_by=user_id,
                    )
            except media_service.MediaValidationError as exc:
                raise HTTPException(400, f"导入图片格式不支持: {exc}")
            except media_service.ObjectStoreUnavailable:
                raise HTTPException(503, "图片存储暂不可用，请稍后重试")
            src.unlink(missing_ok=True)
            return f"/media/{asset.asset_id}"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / original_name
        _shutil.move(str(src), str(dest))
        return f"/uploads/materials/images/import_{import_id}/{dest.name}"

    for img in result.get("images", []):
        if not isinstance(img, dict):
            continue
        src = _Path(img.get("src_path", ""))
        if not src.exists():
            continue
        name = img.get("name", src.name)
        new_ref = _persist(src, name)
        html = html.replace(f"/uploads/materials/tmp/{src.name}", new_ref)
    # Word 内嵌图引用同样从 tmp 迁移
    for name in result.get("images", []):
        if isinstance(name, str):
            src = UPLOAD_TMP_DIR / name
            if src.exists():
                new_ref = _persist(src, name)
                html = html.replace(f"/uploads/materials/tmp/{name}", new_ref)
    result["html"] = sanitize_html(html)


def _commit_material_import(db: Session, rec: MaterialImportRecord) -> None:
    """业务行与文档投影事件同事务提交，避免文档库与导入记录漂移。"""
    db.flush()
    from ....foundation.document_events import emit_import_snapshot
    emit_import_snapshot(
        db, "material_import_record", rec.import_id,
        producer="library.materials",
    )
    db.commit()


#: P2（2026-11-12）：扫描件 OCR 引擎 —— `sidecar`（本地 RapidOCR，默认）/ `mineru`（历史路径，保留可切回）
_OCR_ENGINE = _os.environ.get("OCR_ENGINE", "sidecar").strip().lower()
#: 后台解析超过这个时长还没回写 → 查询时判定中断（O5/P2 D6=A：惰性判定，不加启动钩子）
_OCR_STALE_SECONDS = 40 * 60


def _write_import_progress(db: Session, import_id: int, **fields) -> None:
    """把解析进度写进 `parse_result._progress`（**零迁移**；文档类/OCR 共用一套）。

    OCR 的页级进度仍额外写 `_ocr`（P2 已有，含失败页号），`status` 优先读 `_progress`。
    """
    rec = (db.query(MaterialImportRecord)
             .filter(MaterialImportRecord.import_id == import_id).first())
    if rec is None:
        return
    result = _load_result(rec)
    info = dict(result.get("_progress") or {})
    info.update(fields)
    result["_progress"] = info
    if "failed_pages" in fields:
        ocr = dict(result.get("_ocr") or {})
        ocr.update({"done": fields.get("done", ocr.get("done", 0)),
                    "total": fields.get("total", ocr.get("total", 0)),
                    "phase": fields.get("phase", "ocr"),
                    "failed_pages": fields["failed_pages"]})
        result["_ocr"] = ocr
    rec.parse_result = _json.dumps(result, ensure_ascii=False)
    _commit_material_import(db, rec)


def _ocr_pdf_result(db: Session, import_id: int, path: str,
                    pages: int) -> dict:
    """扫描版 PDF → 解析结果字典（OCR 文本 → 段落 HTML + `_ocr` 元信息）。"""
    from ....services import ocr_html, ocr_sidecar

    if _OCR_ENGINE == "mineru":                    # 历史路径，可用 OCR_ENGINE=mineru 切回
        from ....services.mineru_material_service import run_mineru
        r = run_mineru(path, UPLOAD_TMP_DIR)
        return {"chapters": [], "html": r["html"], "images": r["images"],
                "word_count": len(r["html"]), "_seconds": r["seconds"]}

    _write_import_progress(db, import_id, phase="ocr", done=0, total=pages, percent=0)

    def on_progress(done: int, total: int) -> None:
        try:
            _write_import_progress(db, import_id, phase="ocr", done=done,
                                   total=total or pages,
                                   percent=int(done * 100 / (total or pages)) if (total or pages) else 0)
        except Exception:                          # 进度写失败不能拖死 OCR
            logger.warning("[materials] 进度写入失败 import=%s", import_id, exc_info=True)

    text, meta = ocr_sidecar.read_pdf_text(path, progress=on_progress)
    html_out, stats = ocr_html.text_to_html(text)
    if not stats["chars"]:
        raise ocr_sidecar.OcrError("OCR 跑完了但没识别出文字（扫描太糊或不是文字页）")
    failed_pages = [e.get("page") for e in (meta.get("errors") or [])]
    return {
        "chapters": [], "html": html_out, "images": [],
        "word_count": stats["chars"], "_seconds": meta.get("seconds"),
        "_ocr": {"done": meta.get("pages_done", 0), "total": meta.get("pages", 0),
                 "phase": "done", "seconds": meta.get("seconds"),
                 "paragraphs": stats["paragraphs"],
                 "truncated": bool(meta.get("truncated")),
                 "failed_pages": failed_pages},
    }


def _import_job(import_id: int, path: str, ext: str, sha256: str,
                session_factory=None) -> None:
    """后台线程：按扩展名解析并回写导入记录（**独立 DB 会话**）。

    O5（2026-11-13）：上传接口只落盘+建记录+写指纹，真正解析全在这里做。
    失败语义不变：写 `failed` + 具体原因；不建空资料。
    """
    from ....core.database import SessionLocal

    # 测试用「绑定到同一个 engine」的会话（内存库），生产用全局 SessionLocal
    s = (session_factory or SessionLocal)()
    try:
        _write_import_progress(s, import_id, phase="parse", percent=5)
        if ext == ".docx":
            from ....services.material_parser import parse_docx
            out = parse_docx(path, image_dir=UPLOAD_TMP_DIR)
            mode = "docx"
        elif ext == ".xlsx":
            from ....services.material_parser import parse_xlsx
            from ....services.material_format_validator import validate_rows
            out = parse_xlsx(path)
            out["validation"] = validate_rows(out.get("headers") or [],
                                              out.get("rows") or [])
            mode = "xlsx"
        elif ext == ".pdf":
            from ....services.material_parser import parse_pdf_once
            info = parse_pdf_once(path)
            if info.get("scanned"):
                out = _ocr_pdf_result(s, import_id, path, int(info.get("pages") or 0))
                mode = "ocr"
            else:
                info.pop("scanned", None)
                out, mode = info, "pdf"
        else:
            raise ValueError(f"不支持的扩展名：{ext}")

        rec = (s.query(MaterialImportRecord)
                 .filter(MaterialImportRecord.import_id == import_id).first())
        if rec is None:
            return
        result = _load_result(rec)
        result.update(out)
        result["_tmp"] = path
        result["_sha256"] = sha256      # 后台回写会整段覆盖，指纹必须带着走
        result["_progress"] = {"phase": "done", "done": 1, "total": 1, "percent": 100}
        rec.parse_mode = f"async({mode})"
        rec.parse_status = "success"
        rec.error_message = None
        rec.parse_result = _json.dumps(result, ensure_ascii=False)
        _commit_material_import(s, rec)
        logger.info("[materials] 解析完成 import=%s ext=%s mode=%s", import_id, ext, mode)
    except Exception as e:                         # noqa: BLE001
        logger.warning("[materials] 解析失败 import=%s ext=%s: %s",
                       import_id, ext, e, exc_info=True)
        try:
            rec = (s.query(MaterialImportRecord)
                     .filter(MaterialImportRecord.import_id == import_id).first())
            if rec is not None:
                rec.parse_status = "failed"
                if ext == ".docx":
                    rec.error_message = f"Word 文档损坏或格式不受支持: {e}"[:400]
                elif ext == ".xlsx":
                    rec.error_message = f"Excel 解析失败（空表或损坏）: {e}"[:400]
                else:
                    rec.error_message = f"解析失败：{e}"[:400]
                _commit_material_import(s, rec)
        except Exception:                          # noqa: BLE001
            logger.exception("[materials] 失败状态回写也失败 import=%s", import_id)
    finally:
        s.close()


@router.post("/admin/import/upload", summary="上传素材并解析(docx/xlsx/文字pdf同步；扫描pdf异步)")
async def import_upload(background_tasks: BackgroundTasks,
                        file: UploadFile = File(...),
                        force: bool = Form(False),
                        current_user: SysUser = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    """上传并解析。B3（2026-11-07）新增**同一文件重复上传拦截**。

    判定口径：**文件名 + 字节大小 + sha256 全同**，且该文件此前已解析成功或已入库。
    命中即 409，并在消息里给出旧记录号与入库条数，管理端直接就能判断"是不是我已经导过了"。
    `force=true`（表单字段）可强制再传一份——给"文件没变但我确实要再建一条"的场景留口子。
    """
    _require_admin(current_user)
    tmp_path, ext, sha256 = _save_tmp(file)
    fsize = _os.path.getsize(tmp_path)
    prev = _find_same_file_import(db, file.filename, fsize, sha256)
    if prev and not force:
        try:
            _os.remove(tmp_path)
        except OSError:
            pass
        when = prev.update_time or prev.create_time
        raise HTTPException(
            409,
            f"该文件已于 {when:%Y-%m-%d %H:%M} 导入过（记录 #{prev.import_id}，"
            f"状态 {prev.parse_status}），已拒绝重复上传。"
            f"想找它：去资料管理搜文件名即可；确需再存一份："
            f"用同一接口带 force=true 重传（B2 会做成向导里的勾选项）。")
    rec = MaterialImportRecord(
        file_name=file.filename, file_type=ext.lstrip("."),
        file_size=fsize, parse_status="pending",
        uploader_id=current_user.user_id)
    db.add(rec)
    _commit_material_import(db, rec)
    db.refresh(rec)

    # O5（2026-11-13）：**上传即返回** —— 这里只落盘/建记录/写指纹，解析全部转后台。
    # 背景：S-A 之后本机小文件已经 0.14–0.4s，但对 41 页扫描件/大文件/远程链路，
    # 同步解析会把请求拖到分钟级甚至被网关超时掐断。解析进 `_import_job`，前端看 status。
    rec.parse_mode = "async"
    rec.parse_status = "processing"
    rec.parse_result = _json.dumps(
        {"_tmp": tmp_path, "_sha256": sha256,
         "_progress": {"phase": "queued", "done": 0, "total": 0, "percent": 0}},
        ensure_ascii=False)
    _commit_material_import(db, rec)
    if _os.environ.get("IMPORT_INLINE") == "1":
        # 测试/排障：同步跑完后台 job，回包直接给最终状态（生产默认走后台）。
        # 会话绑到**本请求的 engine**——测试是内存库，用全局 SessionLocal 会写错库。
        from sqlalchemy.orm import sessionmaker
        factory = sessionmaker(bind=db.get_bind(), autocommit=False, autoflush=False)
        _import_job(rec.import_id, tmp_path, ext, sha256, session_factory=factory)
        db.expire(rec)
        db.refresh(rec)
    else:
        background_tasks.add_task(run_in_threadpool,
                                  _import_job, rec.import_id, tmp_path, ext, sha256)

    resp = {"import_id": rec.import_id, "parse_status": rec.parse_status}

    # 监控记录（Task 15）
    import_monitor.record_import(success=(rec.parse_status == "success"))
    alerts = import_monitor.check_alerts(db)
    if alerts:
        logger.warning("[materials] import alerts: %s", alerts)

    return JSONResponse(resp)


@router.get("/admin/import/{import_id}/status", summary="轮询导入状态(前端3s一次)")
async def import_status(import_id: int,
                        current_user: SysUser = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    _require_admin(current_user)
    rec = db.query(MaterialImportRecord).filter(
        MaterialImportRecord.import_id == import_id).first()
    if not rec:
        raise HTTPException(404, "导入记录不存在")
    elapsed = ((datetime.now() - rec.create_time).total_seconds()
               if rec.create_time else 0)
    # P2（2026-11-12，D6=A）：卡在 processing 超过 40 分钟 → 查询时惰性判失败
    # （后台线程随进程重启会丢，不判定就会永远显示"解析中"）
    if rec.parse_status == "processing" and elapsed > _OCR_STALE_SECONDS:
        rec.parse_status = "failed"
        rec.error_message = "OCR 超时中断（>40 分钟），请重试或拆分文件"
        _commit_material_import(db, rec)

    payload = {"parse_status": rec.parse_status, "elapsed_seconds": int(elapsed),
               "error_message": rec.error_message}
    # O5/P2：把解析进度回给前端（只加字段，不改路径；老前端会忽略）。
    # 文档类读 `_progress`，扫描件额外带页级 `done/total` 与失败页号。
    result_json = _load_result(rec)
    info = dict(result_json.get("_ocr") or {})
    generic = dict(result_json.get("_progress") or {})
    if generic:
        info.update({k: v for k, v in generic.items() if v is not None})
    if info:
        total = int(info.get("total") or 0)
        done = int(info.get("done") or 0)
        payload["progress"] = {
            "done": done,
            "total": total,
            "percent": (100 if rec.parse_status in ("success", "consumed")
                        else int(done * 100 / total) if total else 0),
            "phase": info.get("phase") or "parse",
            "truncated": bool(info.get("truncated")),
            "failed_pages": [p for p in (info.get("failed_pages") or []) if p],
        }
    return payload


@router.get("/admin/import/{import_id}/preview", summary="取解析预览")
async def import_preview(import_id: int,
                         current_user: SysUser = Depends(get_current_user),
                         db: Session = Depends(get_db)):
    _require_admin(current_user)
    rec = db.query(MaterialImportRecord).filter(
        MaterialImportRecord.import_id == import_id).first()
    if not rec:
        raise HTTPException(404, "导入记录不存在")
    if rec.parse_status != "success":
        raise HTTPException(409, f"尚未解析成功: {rec.parse_status}")
    result = _load_result(rec)
    result.pop("_tmp", None)   # 不向前端泄露服务器路径
    payload = {"file_type": rec.file_type, "result": result}
    # D3 澄清：parse_xlsx 已把表头拆进 headers，rows 只含数据行；
    # 这里回传 headers/row_count，管理员可确认表头是否被正确识别。
    if rec.file_type == "xlsx":
        payload["headers"] = result.get("headers") or []
        payload["row_count"] = len(result.get("rows") or [])
    return payload


@router.post("/admin/import/{import_id}/confirm", summary="确认入库(status=0下架态)")
async def import_confirm(import_id: int, body: dict,
                         current_user: SysUser = Depends(get_current_user),
                         db: Session = Depends(get_db)):
    _require_admin(current_user)
    rec = db.query(MaterialImportRecord).filter(
        MaterialImportRecord.import_id == import_id).first()
    if not rec:
        raise HTTPException(404, "导入记录不存在")
    if rec.parse_status != "success":
        raise HTTPException(409, f"尚未解析成功: {rec.parse_status}")
    subject = body.get("subject")
    if subject not in SUBJECTS:
        raise HTTPException(400, "科目必选且有效")
    category = body.get("category")
    badge = body.get("badge")
    result = _load_result(rec)
    created_ids = []
    skipped: list = []          # D4：重复/无效行明细，回传给前端
    warnings: list = []         # P2.5：分类列/考点列非法但已回退自动分类的行
    publish = bool(body.get("publish"))   # D2：导入即上线（默认 false）

    if rec.file_type == "xlsx":
        mapping = body.get("column_mapping") or {}
        try:
            col_front = int(mapping["front"])
            col_back = int(mapping["back"])
            col_cat = (int(mapping["category"])
                       if mapping.get("category") not in (None, "") else None)
            col_point = (int(mapping["point"])
                         if mapping.get("point") not in (None, "") else None)
            col_cover = (int(mapping["cover"])
                         if mapping.get("cover") not in (None, "") else None)
        except (KeyError, TypeError, ValueError):
            raise HTTPException(400, "列映射不完整（正面列/背面列必填）")
        from ....services.material_parser import build_cards, parse_xlsx
        # preview 只回传前200行；confirm 从原始文件重读全量行
        full = parse_xlsx(result["_tmp"], max_rows=CARD_ROW_LIMIT) \
            if result.get("_tmp") and _Path(result["_tmp"]).exists() else result
        raw_rows = list(full.get("rows") or [])
        # P2-B：入库前做一次带词表的全量校验。
        # 整表不可用（缺列/超行数）→ 400；行级问题（空值/超长/重复/危险标签）→ 跳过该行并回报
        from ....services.material_format_validator import (
            BLOCKING_CODES, ROW_CODES, validate_rows)
        full_rows = list(raw_rows)
        _val = validate_rows(full.get("headers") or [], raw_rows,
                             category_names=_category_names(db, subject),
                             point_names=list(taxonomy.point_map(db, subject).keys()),
                             category_as_warning=True)
        _blocking = [e for e in _val["errors"] if e["code"] in BLOCKING_CODES]
        if _blocking:
            head = "；".join(
                f"第{e['row']}行 {e['column']}：{e['message']}" if e["row"]
                else f"{e['column']}：{e['message']}" for e in _blocking[:5])
            raise HTTPException(
                400, f"表格格式校验未通过（共 {_val['stats']['error_count']} 处）：{head}")
        _bad_rows = {e["row"] for e in _val["errors"] if e["code"] in ROW_CODES}
        if _bad_rows:
            raw_rows = [r for i, r in enumerate(raw_rows, start=1)
                        if i not in _bad_rows]
        warnings.extend(_val.get("warnings") or [])
        # D5：build_cards 会静默丢弃正面或背面为空的行，这里先算出来回报
        invalid_rows = [
            i for i, r in enumerate(full_rows, start=1)
            if not (r[col_front].strip() if col_front < len(r) else "")
            or not (r[col_back].strip() if col_back < len(r) else "")
        ]
        invalid_rows = sorted(set(invalid_rows) | set(_bad_rows))
        cards = build_cards(raw_rows, col_front, col_back, col_cat,
                            limit=CARD_ROW_LIMIT, col_point=col_point,
                            col_cover=col_cover)
        if not cards:
            raise HTTPException(400, "按当前列映射未得到有效卡片（正反面均不能为空）")
        base_title = _os.path.splitext(rec.file_name)[0]
        for idx, c in enumerate(cards, start=1):
            # 内容清洗
            card_front = content_cleaner.clean_text(c["card_front"])
            card_back = content_cleaner.clean_text(c["card_back"])
            # 去重检测
            combined = card_front + card_back
            dup_check = deduplicator.check_duplicate(combined, db, user_id=current_user.user_id)
            if dup_check["is_duplicate"]:
                import_monitor.record_duplicate_match()
                skipped.append({"row": idx, "reason": "duplicate"})
                continue  # 跳过重复内容
            # 类型由「正/背面双列」这一输入契约唯一确定，不再交给启发式分类器：
            # 分类器只看扩展名+标题关键词，卡片正文短会判成 article，导致卡片
            # 落入文章区、翻卡 UI 永不触发（D1）。此处只按业务事实写 card。
            content_hash = content_cleaner.calculate_content_hash(combined)
            # 分类三级优先：表格分类列 > 关键词自动分类 > 请求体 category；
            # P2.2：同时解析考点列（表头「考点」），落 point_id
            # 导入是批量场景：非法分类不中断，回退自动分类并记 warning（P2.5 错误行回报）
            cls = _resolve_classification(
                db, subject, card_front, card_front, card_back,
                explicit_category=c.get("category") or category,
                explicit_point=_point_id_by_name(db, subject, c.get("point")),
                strict=False)
            for bad, kind in ((cls.get("rejected_category"), "category"),
                              (cls.get("rejected_point"), "point")):
                if bad:
                    warnings.append({"row": idx, "kind": kind,
                                     "value": str(bad)[:60],
                                     "replaced_by": cls.get("category") or ""})
            m = StudyMaterial(
                subject=subject, type="card",
                category=cls["category"],
                point_id=cls["point_id"],
                cover_image=(c.get("cover") or None),
                title=card_front, card_front=card_front,
                card_back=card_back,
                content_hash=content_hash,
                sort_order=idx, status=(1 if publish else 0),
                creator_id=current_user.user_id)
            db.add(m)
            db.flush()          # 立即取自增主键，避免 commit 前为 None
            created_ids.append(m.material_id)
        _ = base_title
    else:
        # B3（2026-11-07）根因修复：原来这里只允许 article，却在下面用
        # `classifier.classify()` 的结果覆盖了管理员的显式选择，而分类器把
        # **短文档一律判成 card**（`_classify_document`：len<500 → card），
        # 于是「作为文章」导入的 docx 落在卡片区、翻卡 UI 反而永不触发
        # （实测样本 04_讲义_正常.docx 两次导入 → material 121/122 都是 card）。
        # 现在：显式选择优先（白名单 article / lecture），不传则默认 **lecture（讲义）**。
        mtype = body.get("type") or "lecture"
        if mtype not in ("article", "lecture"):
            raise HTTPException(400, "文档类素材入库类型只能是 article（文章）或 lecture（讲义）")
        _migrate_images(import_id, result, db=db, user_id=current_user.user_id)
        word_count = result.get("word_count", 0)
        # 内容清洗
        raw_content = result.get("html") or ""
        content = content_cleaner.clean_text(raw_content)
        title = (body.get("title") or _os.path.splitext(rec.file_name)[0])[:200]
        summary_text = (body.get("summary") or "")[:500]
        # 去重：同一份内容第二次入库必须被拦（原来只记指标、照样创建重复行）
        content_hash = content_cleaner.calculate_content_hash(content)
        dup_id = _find_duplicate_material_id(db, content_hash,
                                             user_id=current_user.user_id)
        force = bool(body.get("force"))
        if dup_id is not None:
            import_monitor.record_duplicate_match()
            if not force:
                dup = db.query(StudyMaterial).filter(
                    StudyMaterial.material_id == dup_id).first()
                dup_title = (dup.title if dup else "")[:60]
                raise HTTPException(
                    409,
                    f"内容与已存在资料《{dup_title}》(#{dup_id}) 完全相同（内容哈希一致），"
                    f"已拒绝重复入库。确需保留两份：confirm 时带 force=true。")
            try:
                deduplicator.record_duplicate(dup_id, dup_id, "exact", 1.0, db)
            except Exception:      # 去重记录表写失败不应阻断入库
                logger.warning("[materials] record_duplicate failed", exc_info=True)
        m = StudyMaterial(
            subject=subject, type=mtype,
            category=category, badge=badge,
            title=title, summary=summary_text,
            content=content, content_hash=content_hash,
            # 2026-11-12 修：文档分支原来写死 status=0（`publish` 只对 xlsx 卡片生效），
            # 于是"批量上传文章"永远要逐条再点上架；而回包还照传 `published: publish`
            # —— 传了 publish=true 会谎报已上架。现在与卡片分支同口径。
            status=(1 if publish else 0),
            read_time=max(1, word_count // 400),
            creator_id=current_user.user_id)
        db.add(m)
        db.flush()
        created_ids.append(m.material_id)

    db.commit()
    rec.parse_status = "consumed"
    db.commit()
    # B1（2026-11-07）：**原件留档**——先落档，再删临时文件。
    # 只对文档类（docx/pdf）留档：一条资料 ? 一份源文件，语义清晰；
    # xlsx 是一张表转 N 张卡（源表与单卡不是一对一），留档放 B2 的批量导入按"批次"处理。
    if rec.file_type != "xlsx" and created_ids:
        tmp = result.get("_tmp")
        if tmp and _Path(tmp).exists():
            try:
                saved = material_files.save_from_path(
                    db, created_ids[0], tmp, rec.file_name,
                    role="primary", source="import",
                    uploader_id=current_user.user_id)
                # C1：导入的讲义同样抽大纲
                if rec.file_type == "docx":
                    target = db.query(StudyMaterial).filter(
                        StudyMaterial.material_id == created_ids[0]).first()
                    if target is not None:
                        try:
                            doc_outline.apply_to_material(
                                db, target, material_files.resolve_abs_path(saved))
                        except Exception:
                            logger.warning("[materials] 导入大纲抽取失败 import=%s",
                                           import_id, exc_info=True)
                db.commit()
            except (ValueError, OSError) as exc:
                # 留档失败不能回滚"资料已建好"这件事，但必须留痕，便于按记录补档
                logger.warning("[materials] 原件留档失败 import=%s: %s", import_id, exc)
    # 清理临时源文件
    tmp = result.get("_tmp")
    if tmp and _Path(tmp).exists():
        try:
            _os.remove(tmp)
        except OSError:
            pass
    _audit(db, current_user, "import_confirm", f"import:{import_id}",
           f"导入 {len(created_ids)} 条资料")
    db.commit()
    resp = {"created": len(created_ids), "material_ids": created_ids,
            # B3：文档类回传真实落库类型（article/lecture），不再写死 "article"
            "type": ("card" if rec.file_type == "xlsx" else mtype),
            "published": publish}
    if rec.file_type == "xlsx":
        resp["invalid_rows"] = invalid_rows
        resp["skipped"] = skipped
        resp["skipped_count"] = len(skipped) + len(invalid_rows)
        resp["warnings"] = warnings
    return JSONResponse(resp)

# ============================ P2-C 学生端上传（受限） ============================
STUDENT_UPLOAD_DAILY = 5          # 每人每天最多上传几次文件
STUDENT_UPLOAD_TOTAL = 500        # 每人累计最多 500 张卡
STUDENT_UPLOAD_MAX_MB = 5


@router.post("/my/upload", summary="上传卡片表格(进我的专属资料)")
async def my_upload(file: UploadFile = File(...),
                    subject: str = Query(..., description="xingce/shenlun/gongzhuan"),
                    current_user: SysUser = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    """学生上传 xlsx/csv：先过 P2-B 格式校验器，再按考点自动分类，**status=1 上传即公开**。

    2026-11-25（用户决定）：学生上传不再需要管理员审核——与「逐张创建」口径统一，
    两条路径建出来的卡片都立即可见。保留的能力：文件格式/体积校验、行级校验、
    内容去重（同库同内容不重复建）、每日/累计配额、审计留痕。
    """
    from ....services.material_format_validator import (
        BLOCKING_CODES, check_file, validate_rows)

    if subject not in SUBJECTS:
        raise HTTPException(400, "无效科目")

    raw = file.file.read()
    errs = check_file(file.filename or "", len(raw))
    if errs:
        raise HTTPException(400, errs[0]["message"])
    if len(raw) > STUDENT_UPLOAD_MAX_MB * 1024 * 1024:
        raise HTTPException(400, f"文件不能超过 {STUDENT_UPLOAD_MAX_MB}MB")

    # 配额：今日新建卡片数（MaterialImportRecord 无 creator_id 列，改用卡片自身计数）
    today = datetime.now().strftime("%Y-%m-%d")
    today_cards = db.query(func.count(StudyMaterial.material_id)).filter(
        StudyMaterial.creator_id == current_user.user_id,
        func.date(StudyMaterial.create_time) == today,
    ).scalar() or 0
    if today_cards >= STUDENT_UPLOAD_DAILY * 10:
        raise HTTPException(
            429, f"今日已上传 {today_cards} 张，达到上限（{STUDENT_UPLOAD_DAILY * 10} 张），明天再试")
    owned = db.query(func.count(StudyMaterial.material_id)).filter(
        StudyMaterial.creator_id == current_user.user_id,
        StudyMaterial.type == "card",
    ).scalar() or 0
    if owned >= STUDENT_UPLOAD_TOTAL:
        raise HTTPException(429, f"你的资料库已达上限（{STUDENT_UPLOAD_TOTAL} 张）")

    ext = _os.path.splitext(file.filename or "")[1].lower()
    tmp_dir = UPLOAD_TMP_DIR
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = str(tmp_dir / f"stu_{_uuid.uuid4().hex}{ext}")
    with open(tmp_path, "wb") as fh:
        fh.write(raw)

    try:
        if ext == ".xlsx":
            from ....services.material_parser import parse_xlsx
            parsed = parse_xlsx(tmp_path, max_rows=200)
        else:
            import csv as _csv
            import io as _io
            rows = []
            with _io.open(tmp_path, encoding="utf-8-sig", newline="") as fh:
                for r in _csv.reader(fh):
                    rows.append([(c or "").strip() for c in r])
            parsed = {"headers": rows[0] if rows else [], "rows": rows[1:201]}
    finally:
        try:
            _os.remove(tmp_path)
        except OSError:
            pass

    val = validate_rows(parsed.get("headers") or [], parsed.get("rows") or [],
                        category_names=_category_names(db, subject),
                        point_names=list(taxonomy.point_map(db, subject).keys()),
                        category_as_warning=True)
    blocking = [e for e in val["errors"] if e["code"] in BLOCKING_CODES]
    if blocking:
        head = "；".join(f"第{e['row']}行 {e['column']}：{e['message']}" for e in blocking[:5])
        raise HTTPException(400, f"格式校验未通过：{head}")

    bad_rows = {e["row"] for e in val["errors"] if e["row"]}
    created, skipped = [], []
    for idx, r in enumerate(parsed.get("rows") or [], start=1):
        if idx in bad_rows:
            skipped.append({"row": idx, "reason": "invalid"})
            continue
        cols = val["columns"]
        front = (r[cols["front"]] if cols.get("front") is not None and cols["front"] < len(r) else "").strip()
        back = (r[cols["back"]] if cols.get("back") is not None and cols["back"] < len(r) else "").strip()
        if not front or not back:
            skipped.append({"row": idx, "reason": "empty"})
            continue
        from ....services.material_sanitizer import content_cleaner
        front = content_cleaner.clean_text(front)
        back = content_cleaner.clean_text(back)
        combined = front + back
        dup = db.query(StudyMaterial).filter(
            StudyMaterial.content_hash == content_cleaner.calculate_content_hash(combined)
        ).first()
        if dup:
            skipped.append({"row": idx, "reason": "duplicate"})
            continue
        cls = _resolve_classification(db, subject, front, front, back, strict=False)
        m = StudyMaterial(
            subject=subject, type="card", category=cls["category"],
            point_id=cls["point_id"], title=front, card_front=front,
            card_back=back, content_hash=content_cleaner.calculate_content_hash(combined),
            status=1, visibility="private", owner_id=current_user.user_id, creator_id=current_user.user_id,
            difficulty=1, read_time=2)
        db.add(m)
        db.flush()
        created.append(m.material_id)
    db.commit()
    _audit(db, current_user, "student_upload", f"created={len(created)}", file.filename)
    db.commit()
    return {"created": len(created), "material_ids": created,
            "skipped": skipped, "skipped_count": len(skipped),
            "warnings": val.get("warnings") or [],
            "status": "published",
            "note": "已存入我的专属资料，只有你自己能看到"}


# ============================================================================
# 专属资料库（2026-11-25，实施方案 `专属资料库与老师开班发布_实施方案_v1.md`）
#   · POST /my/files        学生/老师上传自己的私有资料（文章/讲义/试卷）
#   · POST /{id}/publish    老师把资料发布给 全体/班级/指定学生
#   · DELETE /publish/{id}  撤销发布
# ============================================================================

PRIVATE_UPLOAD_TYPES = ("article", "lecture", "paper")


def _parse_dt(text: str):
    """把前端 `datetime-local`（2026-11-26T09:00）转成 datetime；空/非法 → None。"""
    from datetime import datetime as _dt
    raw = (text or "").strip()
    if not raw:
        return None
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            return _dt.strptime(raw, fmt)
        except ValueError:
            continue
    return None


def _make_private_paper(db: Session, m: StudyMaterial, actor, open_at: str, close_at: str):
    """D34：把「考试试卷」类私有资料做成可真考的卷（与管理员上传同口径）。

    链路：paper_code → `material_paper_link.ensure_paper_for_material()` 建/复用 exam_paper
      → 写时间窗（exam_open/exam_open_at/exam_close_at，并同步 start_time/end_time）
      → `material_paper_sync.sync_material()` 按投放位发布。
    必须 placement=both 且 status=1，否则 sync 会把卷落回 DRAFT（仅资料页就不出考试入口）。
    """
    from ....services import material_paper_link, material_paper_sync
    from ....services.paper_meta_parser import suggest_paper_code

    m.placement = "both"
    m.status = 1
    if not (m.paper_code or "").strip():
        m.paper_code = suggest_paper_code(m.title or "", m.subject or "",
                                          material_id=m.material_id)[:40]
    db.flush()

    try:
        result = material_paper_link.ensure_paper_for_material(db, m, actor_id=actor.user_id)
    except ValueError as e:  # 题库里没有可对应的卷等
        logger.warning("[materials] 私有试卷建卷失败 material=%s: %s", m.material_id, e)
        return {"created": False, "error": str(e)}

    brief = material_paper_link.paper_brief(result)
    start, end = _parse_dt(open_at), _parse_dt(close_at)
    if brief.get("paper_id"):
        from ....models.models import ExamPaper
        paper = db.query(ExamPaper).filter(ExamPaper.paper_id == brief["paper_id"]).first()
        if paper is not None:
            paper.exam_open = 1
            paper.exam_open_at = start or paper.exam_open_at
            paper.exam_close_at = end or paper.exam_close_at
            paper.start_time = start or paper.start_time
            paper.end_time = end or paper.end_time
            db.flush()

    sync = material_paper_sync.sync_material(db, m)
    brief.update({"sync": sync.get("note") or "",
                  "exam_open_at": str(start) if start else None,
                  "exam_close_at": str(end) if end else None})
    return brief


# 需求2：学生上传考试试卷必须有答案（无答案无法判分，直接拒绝比"能传不能考"好）
REQUIRE_ANSWER_FOR_STUDENT_EXAM = True
# D84-B（2026-11-26）：考试试卷的答案还必须**全覆盖**。
# 为什么：卷面只收录"有答案"的题，缺答案的题会被丢掉 → 卷面总分/及格线（total_score×60%）
# 随答案完整度变化，同一份题本在不同人手里分数不可比，管理端统计口径跟着偏。
REQUIRE_FULL_ANSWER_COVERAGE_FOR_EXAM = True


@router.post("/my/files", summary="上传我的私有资料(学生/老师；仅自己可见)")
async def my_private_upload(
        file: UploadFile = File(...),
        answer_file: Optional[UploadFile] = File(None, description="答案文件(docx/pdf)，考试试卷必填"),
        subject: str = Form(...),
        type: str = Form("lecture"),
        paper_kind: str = Form("material"),
        exam_open_at: str = Form(""),
        exam_close_at: str = Form(""),
        category: str = Form(""),
        title: str = Form(""),
        current_user: SysUser = Depends(get_current_user),
        db: Session = Depends(get_db)):
    """学生/老师「专属资料」上传：docx/pdf → 文章/讲义/试卷，**visibility=private**。

    D34（2026-11-25）：试卷可选用途 ——
      · `paper_kind=material`（默认）资料试卷：只留档，不建卷、不可作答；
      · `paper_kind=exam` 考试试卷：**与管理员上传一致**——建 `exam_paper` 并发布，
        同时把 `exam_open_at/exam_close_at` 写进卷的时间窗，学生可在窗口内进入考试。

    与管理端上传的区别（用户 2026-11-25 明确）：
      · 只进"我自己的资料库"，别人看不到；
      · 不上架、不进公共检索（考试试卷是例外：它要能作答，所以会建卷并发布）；
      · 免审（私有资料本来就不公开）。
    """
    from ....services import material_files as files_service

    if (getattr(current_user, "user_type", "") or "") not in ("student", "teacher"):
        raise HTTPException(403, "只有学生或老师可以上传私有资料")
    if subject not in SUBJECTS:
        raise HTTPException(400, "无效科目")
    if type not in PRIVATE_UPLOAD_TYPES:
        raise HTTPException(400, "私有资料类型只能是 article / lecture / paper")

    raw_name = (file.filename or "未命名").replace("\\", "/").split("/")[-1][:255]
    ext = (raw_name.rsplit(".", 1)[-1] if "." in raw_name else "").lower()
    if ext not in ("docx", "doc", "pdf"):
        raise HTTPException(400, "私有资料仅支持 docx / doc / pdf")

    # 需求2（2026-11-26）：学生上传「考试试卷」必须同时上传答案文件，否则不予通过
    # （没有答案的卷学生点进去会被 exam_ready 拦下，体验是"能传不能考"，不如直接拒绝）。
    if (type == "paper" and (paper_kind or "").strip().lower() == "exam"
            and (getattr(current_user, "user_type", "") or "") == "student"
            and REQUIRE_ANSWER_FOR_STUDENT_EXAM
            and answer_file is None):
        raise HTTPException(400, "上传考试试卷必须同时上传答案文件（否则无法判分），请用「上传答案」补上")

    data = await file.read()
    if not data:
        raise HTTPException(400, "空文件不能上传")

    # 需求3（2026-11-26）：同账号传过一模一样的内容 → 409，不重复占空间（sha256 判定，改名也算重复）
    # 需求3（2026-11-26）：同账号传过一模一样的内容 → 409，不重复占空间（sha256 判定，改名也算重复）
    # 例外（2026-11-26 实测补充）：同一份题本先当「资料试卷」留档、之后想当「考试试卷」用，
    #   这时不该报"重复"——直接把它**就地升级**成考试试卷（建卷），否则用户永远传不进来。
    upgrade_target = None
    is_exam_paper = (type == "paper" and (paper_kind or "").strip().lower() == "exam")
    try:
        from ....services.material_files import sha256_of_bytes

        _dup = _dup_by_hash(db, current_user, sha256_of_bytes(data))
        if _dup is not None:
            _dm, _mat = _dup
            if (is_exam_paper and getattr(_mat, "type", "") == "paper"
                    and not (_mat.paper_code or "").strip()):
                upgrade_target = _mat
            else:
                # 2026-11-27：若这份资料**已经建好可作答卷**，别再只说"传过了"——
                # 用户刚遇到"99/100 被拦"再来一次，看到"传过了"会以为又失败了。
                # 有卷就明确告诉他"卷已建好、可以直接考、不用再传"。
                #
                # 2026-11-28 补（任务3 实测踩到）：同一份题本重复上传其实有**三种**来意，
                #   一律回"已经建好了、可以直接考"会把用户带错方向：
                #   (a) 想换/补答案文件（题本一样、答案不一样）→ 要指到「补答案 ⚠ / 改答案」；
                #   (b) 这套卷还是「待补答案」状态 → 绝不能说他"可以直接考"；
                #   (c) 真的只是重复传 → 现在这套文案是对的。
                _hint = ""
                _extra = ""
                _pcode = (getattr(_mat, "paper_code", "") or "").strip()
                _paper = None
                if _pcode:
                    from ....models.models import ExamPaper as _EP
                    _paper = db.query(_EP).filter(_EP.paper_code == _pcode).first()

                # 说明：这里**不猜**"答案文件是否不同"——实测学生私有卷只把题本落成
                # `material_file`（role=primary），答案文件解析完就丢，没有可比对的哈希。
                # 所以走"把两种来意都写清楚"的口径，不会冤枉用户。
                if _paper is not None and int(_paper.question_count or 0) > 0:
                    _qn = int(_paper.question_count)
                    _desc = (_paper.description or "")
                    _pend = int(_paper.exam_open or 0) == 0 and "待补答案" in _desc
                    _pend_n = 0
                    if _pend:
                        try:
                            from ....services.paper_registry import _pending_answer_count
                            _pend_n = int(_pending_answer_count(_paper) or 0)
                        except Exception:                     # noqa: BLE001
                            _pend_n = 0
                    if _pend:
                        _extra = (f"；不过这套卷现在还缺 {_pend_n or '若干'} 题答案，**还不能开考**——"
                                  "点卡片上的「补答案 ⚠」补齐（要换答案也在那里，不用重传题本）")
                    else:
                        _hint = (f"；这套卷已经建好了（{_qn} 题），"
                                 f"可以在「我的专属资料」或试卷列表里直接点「进入考试」，"
                                 f"不用再上传")
                        if answer_file is not None:
                            _extra = ("；如果要换答案，点卡片上的「改答案」上传新答案文件即可，"
                                      "不用重传题本")
                raise HTTPException(
                    409,
                    f"你已经传过一模一样的资料了（《{(getattr(_mat, 'title', '') or '')[:24]}》，编号 {_mat.material_id}），未重复创建{_hint}{_extra}")
    except HTTPException:
        raise
    except Exception:
        pass
    try:
        files_service.check_size(ext, len(data))
    except ValueError as e:
        raise HTTPException(400, str(e))

    # ---- D84-B（2026-11-26）：考试试卷**先解析再落库**，答案必须全覆盖 ----
    # 放在建资料之前：判定不过直接 400，不会留下"传上去了但卷是残的"半条数据。
    exam_parsed = None
    partial_info = None
    if is_exam_paper:
        import tempfile as _tf

        # 2026-11-28 修：原来直接写 `tempfile.mkdtemp()`，一旦进程 TMP 目录不可写
        # （实测：从受限环境启动时 TMP 被指到一个 ACL 受限目录），这里会抛 OSError
        # 直接变成 500「系统内部错误」，用户完全看不出是环境问题。
        # 现在：优先 TMP，失败则退到 `backend/data/_tmp`（自己建、必定在应用目录内），
        # 再失败就给一条能读懂的 400，而不是裸 500。
        _tmpdir = None
        _qpath = None
        try:
            _tmpdir = _tf.mkdtemp(prefix="upload_parse_")
            _qpath = _os.path.join(_tmpdir, raw_name or "questions.docx")
            with open(_qpath, "wb") as _fh:
                _fh.write(data)
        except OSError as _e_tmp:  # noqa: BLE001 —— 临时目录不可用时改走应用内目录
            logger.warning("[materials] 系统临时目录不可用(%s)，改用 backend/data/_tmp", _e_tmp)
            _fallback = _os.path.join(_os.path.dirname(_os.path.dirname(
                _os.path.dirname(_os.path.abspath(__file__)))), "data", "_tmp")
            try:
                _os.makedirs(_fallback, exist_ok=True)
                _tmpdir = _tf.mkdtemp(prefix="upload_parse_", dir=_fallback)
                _qpath = _os.path.join(_tmpdir, raw_name or "questions.docx")
                with open(_qpath, "wb") as _fh:
                    _fh.write(data)
            except OSError:
                raise HTTPException(
                    500, "服务器临时目录不可写，无法解析上传文件。"
                         "请确认运行后端的账号对系统临时目录（TEMP/TMP）有写权限，"
                         f"或让运维把 TEMP 指到可写目录。原始错误：{_e_tmp}")
        _apath = None
        if answer_file is not None:
            _adata = await answer_file.read()
            if not _adata:
                raise HTTPException(400, "答案文件是空的")
            _aname = (answer_file.filename or "answers.docx").replace("\\", "/").split("/")[-1]
            _apath = _os.path.join(_tmpdir, _aname)
            with open(_apath, "wb") as _fh:
                _fh.write(_adata)
        if _apath:
            exam_parsed = _parse_exam_questions(_qpath, _apath)
            if exam_parsed["error"]:
                raise HTTPException(400, f"{exam_parsed['error']}"
                                         "；也可以把「用途」改成『资料试卷』只留档")
            if REQUIRE_FULL_ANSWER_COVERAGE_FOR_EXAM and exam_parsed["dropped"]:
                _ma = exam_parsed.get("missing_answers") or []
                _ms = exam_parsed.get("missing_stems") or []

                def _fmt(nums):
                    head = "、".join(str(i) for i in nums[:8])
                    return head + (" 等" if len(nums) > 8 else "")

                # ★ 2026-11-28 用户口径改成「软门槛」（方案 B）：
                #   缺答案/缺题干**不再整单拒绝**，而是先建卷、把卷置为「不可开考」，
                #   并在响应里带回缺号清单，前端据此显示「待补答案」+「补答案」入口。
                #   补齐后再把 exam_open 打开（见 `_apply_answers_to_paper`）。
                #   旧口径（缺 1 题整单 400）保留在 REQUIRE_FULL_ANSWER_COVERAGE_FOR_EXAM
                #   的语义里，只是改为"限制可考"而不是"拒绝上传"。
                parts = []
                if _ma:
                    parts.append(f"第 {_fmt(_ma)} 题没找到答案")
                if _ms:
                    parts.append(f"第 {_fmt(_ms)} 题没识别到题干（这些题可能是纯图片题）")
                partial_info = {
                    "soft": True,
                    "kept": exam_parsed["kept"],
                    "parsed_total": exam_parsed["parsed_total"],
                    "dropped": exam_parsed["dropped"],
                    "missing_answers": list(_ma),
                    "missing_stems": list(_ms),
                    "summary": (f"答案/题干只覆盖 {exam_parsed['kept']}/{exam_parsed['parsed_total']} 题"
                                f"（{'；'.join(parts)}）"),
                }
                logger.info("[materials] 上传试卷答案不全，按软门槛建卷（不可开考）：%s",
                            partial_info["summary"])

    clean_title = (title or "").strip() or raw_name.rsplit(".", 1)[0][:200]
    if upgrade_target is not None:
        # 同一份题本已在库（资料试卷）→ 就地升级，不新建资料、不重复存原件
        from ....models.models import MaterialFile

        m = upgrade_target
        m.status = 1
        m.deleted_at = None
        m.visibility = "private"
        m.placement = "both"
        db.flush()
        row = (db.query(MaterialFile)
               .filter(MaterialFile.material_id == m.material_id)
               .order_by(MaterialFile.file_id.asc()).first())
    else:
        m = StudyMaterial(
            subject=subject, type=type, category=(category or "").strip() or None,
            title=clean_title[:200],
            status=1,
            visibility="private",
            owner_id=current_user.user_id,
            creator_id=current_user.user_id,
            difficulty=1, read_time=5,
            list_time=datetime.now(),
        )
        db.add(m)
        db.flush()
        try:
            row = files_service.save_bytes(db, m.material_id, data, raw_name,
                                           role="primary", source="upload",
                                           uploader_id=current_user.user_id)
        except ValueError as e:
            db.rollback()
            raise HTTPException(400, str(e))
    paper_info = None
    if is_exam_paper:
        # 有答案 → 用上面已解析好的题建卷；无答案（仅老师）→ 按 paper_code 关联题库已有的卷
        if exam_parsed is not None:
            paper_info = _build_paper_from_questions(db, m, current_user, exam_parsed["questions"],
                                                     raw_name, exam_parsed["parsed_total"])
        else:
            paper_info = _make_private_paper(db, m, current_user, exam_open_at, exam_close_at)
        # 2026-11-28（软门槛 B）：答案不全的卷**建好但不开考**，等补齐再放行。
        # 缺的题本轮没有入库（`_build_paper_from_questions` 只收有答案+有题干的题），
        # 因此这里把"缺几题"写进卷描述，作为列表/详情页「待补答案」的判据。
        if partial_info and paper_info and paper_info.get("paper_id"):
            from ....models.models import ExamPaper as _EPaper

            _p = db.query(_EPaper).filter(_EPaper.paper_id == paper_info["paper_id"]).first()
            if _p is not None:
                _p.exam_open = 0
                _nums = (partial_info["missing_answers"] + partial_info["missing_stems"])
                _n = len(_nums)
                _gap = ("第 " + "、".join(str(x) for x in _nums[:8])
                        + (" 等" if _n > 8 else "") + " 题")
                # 文案里保留「缺 N 题」这个**稳定**片段：`paper_registry.paper_block`
                # 与前端徽标都用它判"待补答案 / 缺几题"，避免为一句话加一次迁移。
                if not (_p.description or "").strip():
                    _p.description = (f"待补答案：缺 {_n} 题（{_gap}）。"
                                      "补齐后自动转为可开考")[:500]
                else:
                    _p.description = (f"{_p.description[:380]}｜待补答案：缺 {_n} 题（{_gap}）")[:500]
                db.flush()

    _audit(db, current_user, "private_upload", f"material:{m.material_id}", raw_name)
    db.commit()
    note = "已存入「我的专属资料」，只有你自己能看到"
    if partial_info:
        # 软门槛（B）：上传成功但不放考，前端据此显示「待补答案」按钮
        note = (f"已存入「我的专属资料」；{partial_info['summary']}。"
                "这套卷**暂不可开考**，补齐答案后自动放行（点卡片上的「补答案」）")
    if paper_info and paper_info.get("paper_id"):
        _dropped = int(paper_info.get("dropped") or 0)
        _prefix = "这份题本已在你库里（资料试卷），已升级成考试试卷并" if upgrade_target is not None else ""
        if _dropped:
            note = (f"{_prefix}建卷 {paper_info.get('question_count')} 题；"
                    f"另有 {_dropped} 题因缺答案未收录（点「改答案」可补建）")
        else:
            note = f"{_prefix}建卷 {paper_info.get('question_count')} 题，可以点「进入考试」开始作答"
    elif paper_info and paper_info.get("error"):
        note = f"资料已存，但建卷失败：{paper_info['error']}"
    return {
        "ok": True,
        "material_id": m.material_id,
        "title": m.title,
        "type": m.type,
        "paper": paper_info,
        "partial": partial_info,
        "visibility": "private",
        "file": files_service.serialize(row),
        "note": note,
    }


@router.post("/{material_id}/publish", summary="老师发布资料(全体/班级/指定学生)")
async def publish_material(
        material_id: int,
        target_type: str = Form(...),
        target_id: Optional[int] = Form(None),
        note: str = Form(""),
        start_at: str = Form(""),
        end_at: str = Form(""),
        current_user: SysUser = Depends(get_current_user),
        db: Session = Depends(get_db)):
    """老师把自己的资料发布给学生；一次发布一行 `material_publish`，可撤销。"""
    if (getattr(current_user, "user_type", "") or "") not in ("teacher", "admin"):
        raise HTTPException(403, "只有老师可以发布资料")
    kind = (target_type or "").strip().lower()
    if kind not in ("all", "class", "user"):
        raise HTTPException(400, "target_type 只能是 all / class / user")
    if kind == "all":
        target_id = None
    elif not target_id:
        raise HTTPException(400, "指定班级/学生时必须给 target_id")

    m = db.query(StudyMaterial).filter(StudyMaterial.material_id == material_id).first()
    if not m:
        raise HTTPException(404, "资料不存在")
    is_admin = (getattr(current_user, "user_type", "") or "") == "admin"
    if not is_admin and getattr(m, "owner_id", None) != current_user.user_id:
        raise HTTPException(403, "只能发布自己的资料")

    if kind == "class":
        cls = db.query(Banji).filter(Banji.class_id == target_id,
                                     Banji.teacher_id == current_user.user_id).first()
        if not cls and not is_admin:
            raise HTTPException(404, "班级不存在或不是你的班")
    if kind == "user":
        stu = db.query(SysUser).filter(SysUser.user_id == target_id,
                                       SysUser.user_type == "student").first()
        if not stu:
            raise HTTPException(404, "学生不存在")

    win_start, win_end = _parse_dt(start_at), _parse_dt(end_at)
    row = MaterialPublish(material_id=material_id, teacher_id=current_user.user_id,
                          target_type=kind, target_id=target_id,
                          note=(note or "").strip()[:200] or None,
                          publish_start_at=win_start, publish_end_at=win_end)
    # D35：发布时给的时间窗同步写进可作答卷（老师可覆盖上传时设的开考/结束时间）
    if m.type == "paper" and (win_start or win_end) and (m.paper_code or "").strip():
        from ....models.models import ExamPaper
        paper = db.query(ExamPaper).filter(ExamPaper.paper_code == m.paper_code).first()
        if paper is not None:
            paper.exam_open = 1
            paper.exam_open_at = win_start or paper.exam_open_at
            paper.exam_close_at = win_end or paper.exam_close_at
            paper.start_time = win_start or paper.start_time
            paper.end_time = win_end or paper.end_time
    db.add(row)
    _audit(db, current_user, "material_publish",
           f"material:{material_id} -> {kind}:{target_id or '-'}", (note or "")[:60])
    db.commit()
    return {"ok": True, "publish_id": row.publish_id, "target_type": kind, "target_id": target_id}


@router.delete("/publish/{publish_id}", summary="撤销发布")
async def revoke_publish(
        publish_id: int,
        current_user: SysUser = Depends(get_current_user),
        db: Session = Depends(get_db)):
    row = db.query(MaterialPublish).filter(MaterialPublish.publish_id == publish_id).first()
    if not row:
        raise HTTPException(404, "发布记录不存在")
    is_admin = (getattr(current_user, "user_type", "") or "") == "admin"
    if not is_admin and row.teacher_id != current_user.user_id:
        raise HTTPException(403, "只能撤销自己的发布")
    if row.revoked_at is None:
        row.revoked_at = datetime.now()
        _audit(db, current_user, "material_unpublish", f"publish:{publish_id}", "")
        db.commit()
    return {"ok": True, "publish_id": publish_id, "revoked": True}


@router.get("/my/publishes", summary="我发布过的资料(老师)")
async def my_publishes(
        current_user: SysUser = Depends(get_current_user),
        db: Session = Depends(get_db)):
    if (getattr(current_user, "user_type", "") or "") not in ("teacher", "admin"):
        raise HTTPException(403, "只有老师可以查看发布记录")
    rows = (db.query(MaterialPublish, StudyMaterial)
            .join(StudyMaterial, StudyMaterial.material_id == MaterialPublish.material_id)
            .filter(MaterialPublish.teacher_id == current_user.user_id)
            .order_by(MaterialPublish.publish_id.desc()).limit(50).all())
    out = []
    for pub, m in rows:
        out.append({
            "publish_id": pub.publish_id,
            "material_id": m.material_id,
            "title": m.title,
            "type": m.type,
            "target_type": pub.target_type,
            "target_id": pub.target_id,
            "note": pub.note,
            "created_at": _iso_cn(pub.created_at),
            "revoked": pub.revoked_at is not None,
        })
    return {"items": out, "total": len(out)}

# ============================================================================
# T66（2026-11-26）：管理员「考试情况」看板
#   GET /api/materials/admin/{material_id}/exam-stat
# 口径：同一学生多次交卷取最高分；及格线=卷面 60%；耗时为 duration_used（缺失回退）。
# ============================================================================

@router.get("/admin/{material_id}/exam-stat", summary="试卷考试情况（分布/排名/及格率）")
async def admin_exam_stat(
        material_id: int,
        current_user: SysUser = Depends(get_current_user),
        db: Session = Depends(get_db)):
    _staff_or_owner_gate(current_user)
    from ....models.models import ExamPaper, ExamRecord, SysUser as _User

    m = db.query(StudyMaterial).filter(StudyMaterial.material_id == material_id).first()
    if not m:
        raise HTTPException(404, "资料不存在")
    if not _owner_ok(current_user, m):
        raise HTTPException(404, "资料不存在")

    code = (m.paper_code or "").strip()
    paper = db.query(ExamPaper).filter(ExamPaper.paper_code == code).first() if code else None
    if paper is None:
        return {"ok": True, "paper_id": None, "total_students": 0, "submitted": 0, "pass_line": 60,
                "summary": {"avg": 0, "max": 0, "min": 0, "pass_count": 0, "pass_rate": 0},
                "distribution": [], "cost_distribution": [], "ranking": [], "note": "这份资料还没有可作答卷"}

    pass_line = round(float(paper.total_score or 100) * 0.6, 1)

    rows = (db.query(ExamRecord, _User)
            .join(_User, _User.user_id == ExamRecord.user_id)
            .filter(ExamRecord.paper_id == paper.paper_id,
                    ExamRecord.is_completed == 1)
            .all())

    # 同一学生多次交卷：只留最高分那条（并记录次数）
    best: dict[int, dict] = {}
    for rec, user in rows:
        score = float(rec.total_score or 0)
        minutes = int(rec.duration_used or 0)
        if not minutes and rec.start_time and rec.submit_time:
            minutes = max(0, int((rec.submit_time - rec.start_time).total_seconds() // 60))
        cur = best.get(user.user_id)
        if cur is None:
            best[user.user_id] = {
                "user_id": user.user_id, "name": user.nickname or user.username,
                "class_name": user.class_name or "未分班",
                "best": score, "minutes": minutes, "attempts": 1,
                "last_submitted_at": _iso_cn(rec.submit_time),
            }
        else:
            cur["attempts"] += 1
            if score > cur["best"]:
                cur["best"] = score
                cur["minutes"] = minutes
            if (rec.submit_time or 0) and (cur.get("_last") is None or (rec.submit_time and rec.submit_time > cur.get("_last"))):
                cur["_last"] = rec.submit_time
                cur["last_submitted_at"] = _iso_cn(rec.submit_time)

    ranking = sorted(best.values(), key=lambda x: (-x["best"], x["minutes"]))
    for i, r in enumerate(ranking, start=1):
        r["rank"] = i
        r.pop("_last", None)

    scores = [r["best"] for r in ranking]
    avg = round(sum(scores) / len(scores), 1) if scores else 0
    pass_count = sum(1 for s in scores if s >= pass_line)

    buckets = [(0, 59, "0-59"), (60, 69, "60-69"), (70, 79, "70-79"), (80, 89, "80-89"), (90, 999, "90-100")]
    distribution = [{"label": lab, "count": sum(1 for s in scores if lo <= s <= hi)} for lo, hi, lab in buckets]

    cost_buckets = [(0, 30, "≤30分"), (31, 60, "30-60"), (61, 90, "60-90"), (91, 120, "90-120"), (121, 10 ** 6, ">120")]
    cost_distribution = [
        {"label": lab, "count": sum(1 for r in ranking if lo <= r["minutes"] <= hi)}
        for lo, hi, lab in cost_buckets
    ]

    return {
        "ok": True,
        "material_id": material_id,
        "material_title": m.title,
        "paper_id": paper.paper_id,
        "paper_name": paper.paper_name,
        "total_score": float(paper.total_score or 100),
        "pass_line": pass_line,
        "total_students": len(ranking),
        "submitted": len(rows),
        "summary": {
            "avg": avg,
            "max": max(scores) if scores else 0,
            "min": min(scores) if scores else 0,
            "pass_count": pass_count,
            "pass_rate": round(pass_count * 100 / len(scores), 1) if scores else 0,
        },
        "distribution": distribution,
        "cost_distribution": cost_distribution,
        "ranking": ranking[:50],
        "note": "同一学生多次交卷只占一档，按最高分排名",
    }

# ============================================================================
# T68（B1，2026-11-26）：docx 试卷解析任务
#   POST   /api/materials/my/paper/parse                上传题本（可带答案文件）→ 同步解析
#   GET    /api/materials/my/paper/parse/{job_id}       轮询状态
#   GET    /api/materials/my/paper/parse/{job_id}/preview  取草稿（逐题，含置信度）
#   PATCH  /api/materials/my/paper/parse/{job_id}       改草稿（补答案/删题）
#   POST   /api/materials/my/paper/parse/{job_id}/confirm  入库建卷（B3，未实现）
# ============================================================================

import json as _json_mod


def _parse_exam_questions(q_path, a_path):
    """解析题本(+答案文件) → 返回 {questions(有答案的), parsed_total, kept, dropped, missing, error}。

    只读文件、不碰数据库 —— 上传前就能拿它做"答案是否全覆盖"的判定（D84-B），
    判定不过就 400，不会留下半条资料。
    """
    from ....services import answer_ingest as _answers
    from ....services.ocr_service import extract_lines_hybrid
    from ....services.paper_docx_parser import (
        attach_judge_options,
        split_questions,
    )

    # T107：扫描件（图片型 PDF）自动 OCR 兜底；文字层正常时行为与以前完全一致。
    q_lines, q_meta = extract_lines_hybrid(q_path, allow_ocr=True)
    questions, _stats = split_questions(q_lines)
    if not questions:
        return {"questions": [], "parsed_total": 0, "kept": 0, "dropped": 0, "missing": [],
                "error": "题本里没识别到题目"}
    if a_path:
        judge_nums: set[int] = set()
        # 2026-11-29：答案文件统一走 answer_ingest 的读法（扫描件 300dpi + 定点二值化补漏），
        # 与「管理员补答案」同口径；文字版 PDF/Word 行为不变。
        a_ext = _os.path.splitext(a_path)[1].lstrip(".").lower()
        amap, a_meta = _answers.parse_answer_file(
            a_path, a_ext, expected=len(questions), judge_out=judge_nums)
        for q in questions:
            if not q.get("answer") and q["index"] in amap:
                q["answer"] = amap[q["index"]]
        # 判断题（用户口径 2026-11-27）：答案文件只给「正确/错误」，题本也没有选项，
        # 入库后学生看不到按钮 → 建卷前补上 A=正确 / B=错误 两个选项。
        _stats_judge = attach_judge_options(questions, judge_nums)
        if _stats_judge:
            logger.info("[materials] 判断题补选项 %s 题（题本 %s，答案 %s）",
                        _stats_judge, q_path, a_meta.get("via"))
    parsed_total = len(questions)
    # 只保留"有题干 + 有答案"的题：无答案的题会被 exam_ready 整卷拦下
    kept = [q for q in questions if q.get("answer") and q.get("stem")]
    # ★ 2026-11-28：把"缺答案"和"缺题干"分开统计。
    #   原来一律记成 missing，于是"题目本身是图片、没有文字题干"的卷（实测 2019 深圳辅警
    #   《行测》第 46–52/55 题共 8 题纯图形题、2019 公安部直属《综合测试》第 50 题）
    #   报错也是"第 N 题没找到答案"——用户会去答案文件里找，其实答案有、题干没有。
    miss_ans: list[int] = []
    miss_stem: list[int] = []
    for q in questions:
        if q.get("answer") and q.get("stem"):
            continue
        (miss_stem if not q.get("stem") else miss_ans).append(q["index"])
    missing = miss_ans + miss_stem     # 兼容旧调用方（按"这道题不可用"合计）
    if not kept:
        return {"questions": [], "parsed_total": parsed_total, "kept": 0,
                "dropped": parsed_total, "missing": missing,
                "missing_answers": miss_ans, "missing_stems": miss_stem,
                "error": ("题本里没识别到题干（这些题可能整页是图片/图片题干），无法建卷"
                          if miss_stem and not miss_ans else
                          "答案文件里没解析出答案（支持：整段答案表 `1-5 ABCDA`、"
                          "逐题 `答案：A`、解析体 `故正确答案为A`）")}
    return {"questions": kept, "parsed_total": parsed_total, "kept": len(kept),
            "dropped": parsed_total - len(kept), "missing": missing,
            "missing_answers": miss_ans, "missing_stems": miss_stem, "error": None}


def _build_paper_from_questions(db: Session, material, user, questions, raw_name, parsed_total):
    """用**已解析好**的题目建卷：返回 {paper_id, paper_code, question_count, ...} 或 {error}。"""
    from ....models.models import QuestionBank, ExamPaper, PaperQuestionRelation, QuestionSubject

    if not questions:
        return {"paper_id": None, "error": "没有可入库的题目"}

    subj_map = {"gongzhuan": "公专", "xingce": "行测", "shenlun": "申论"}
    want = subj_map.get(getattr(material, "subject", "gongzhuan"), "公专")
    subj = db.query(QuestionSubject).filter(QuestionSubject.subject_name == want).first() \
        or db.query(QuestionSubject).first()
    if subj is None:
        return {"paper_id": None, "error": "题库里没有可用科目"}

    import time as _t

    code = f"MY-{_t.strftime('%Y%m%d')}-{material.material_id}"
    # 2026-11-27：同一份资料的**同一天**重复建卷时 `MY-日期-material_id` 会撞唯一键 → 500。
    # 这里先让编号唯一（追加序号），避免把用户挡在 500 上。
    _base, _n = code, 2
    while db.query(ExamPaper).filter(ExamPaper.paper_code == code).first() is not None:
        code = f"{_base}-{_n}"
        _n += 1
    paper = ExamPaper(
        paper_name=(material.title or "我的试卷")[:120], original_title=raw_name,
        paper_code=code, subject_id=subj.subject_id, creator_id=user.user_id,
        duration=100, total_score=float(len(questions)), question_count=len(questions),
        exam_type="PRACTICE", paper_type="PUBLISHED", composition_method="MANUAL",
        exam_open=1,
        # 2026-11-27：自建练习卷不限次数。**不能写 None** —— `PaperListResponse.max_attempts`
        # 是非空 int（schemas.py:590），NULL 会让 `GET /api/papers/list` 直接 500
        # （实测：设成 NULL 后试卷列表整页「暂无已发布的试卷」）。故用一个足够大的数。
        # 依据 D44：同一份卷允许多次作答、取最高分；1 次会让手机端（走旧路由
        # /{paper_id}/start，按历史记录总数拦）在考完一次后再也进不去。
        max_attempts=999,
    )
    db.add(paper)
    db.flush()

    created = 0
    for order, q in enumerate(questions, start=1):
        qb = QuestionBank(
            subject_id=subj.subject_id, type_id=_type_id_of(q),
            question_content=(q["stem"] or "")[:2000],
            options=_json_mod.dumps(
                [{"key": o.get("label"), "value": o.get("text")} for o in (q.get("options") or [])],
                ensure_ascii=False),
            answer=(q.get("answer") or "")[:10], answer_analysis=(q.get("explanation") or None),
            difficulty=3, score=1, status=1, audit_status=1,
            creator_id=user.user_id, question_number=order,
        )
        db.add(qb)
        db.flush()
        db.add(PaperQuestionRelation(paper_id=paper.paper_id, question_id=qb.question_id,
                                     question_order=order, question_score=1))
        created += 1

    paper.question_count = created
    paper.total_score = float(created)
    material.paper_code = code
    material.badge = code
    return {"paper_id": paper.paper_id, "paper_code": code, "question_count": created,
            "parsed_total": parsed_total, "dropped": max(0, (parsed_total or created) - created)}


def _build_paper_from_files(db: Session, material, user, q_path, a_path, raw_name):
    """解析题本(+答案)后直接建卷（上传路径的便捷封装）。"""
    parsed = _parse_exam_questions(q_path, a_path)
    if parsed["error"]:
        return {"paper_id": None, "error": parsed["error"],
                "parsed_total": parsed["parsed_total"], "dropped": parsed["dropped"]}
    return _build_paper_from_questions(db, material, user, parsed["questions"], raw_name,
                                       parsed["parsed_total"])


def _parse_job_of(db: Session, job_id: int, user: SysUser):
    from ....models.models import MaterialParseJob

    job = db.query(MaterialParseJob).filter(MaterialParseJob.job_id == job_id).first()
    if not job:
        raise HTTPException(404, "解析任务不存在")
    if job.uploader_id != user.user_id and (getattr(user, "user_type", "") or "") != "admin":
        raise HTTPException(404, "解析任务不存在")
    return job




async def _read_docx_upload(file: UploadFile) -> tuple[bytes, str]:
    name = (file.filename or "未命名.docx").replace("\\", "/").split("/")[-1]
    # 需求3（2026-11-26）：解析支持 .pdf（docx 仍支持）；.doc 仍需另存
    if not name.lower().endswith((".docx", ".pdf")):
        raise HTTPException(400, "只支持 .docx / .pdf（.doc 请另存为 docx）")
    # D13（2026-11-28 Word 上传体检）：Word 打开文档时会在同目录生成 `~$xxx.docx`
    #   锁文件（0 字节）。以前它会被当成正常题本读 → 切出 0 题 → 报
    #   「没识别到题目，请检查格式」，用户根本猜不到是"Word 还开着"。
    if name.startswith("~$"):
        raise HTTPException(400, (
            "这是 Word 打开文档时生成的临时锁文件（文件名以 ~$ 开头、内容为空），不是正式试卷。"
            "请先关闭 Word，再上传真正的 .docx 文件"))
    data = await file.read()
    if not data:
        raise HTTPException(400, "空文件不能上传（0 字节）：Word 锁文件或保存失败都会这样")
    if len(data) > 20 * 1024 * 1024:
        raise HTTPException(400, "单个文件不能超过 20MB")
    return data, name


# ============================================================================
# T107（2026-11-27）：扫描件（图片型 PDF）OCR 能力
#   实测：题库里有 6 套答案 PDF 文字层 0 字符，必须 OCR 才可能建卷；RapidOCR
#   在本机 DPI150 下 5–6 s/页 → 24 页≈2.5 分钟、48 页≈4.4 分钟。
#   所以：**≤3 页同步跑，超过 3 页转后台任务**（避免请求挂几分钟被网关掐断）。
# ============================================================================
_OCR_PROGRESS: dict[int, str] = {}


def _ocr_needed_pages(*paths) -> int:
    """返回这些文件里"需要 OCR 的最大页数"，0 表示都不需要 OCR。"""
    from ....services.ocr_service import needs_ocr, pdf_text_stats

    pages = 0
    for p in paths:
        if not p:
            continue
        try:
            if needs_ocr(p):
                pages = max(pages, int(pdf_text_stats(p).get("pages") or 0))
        except Exception as e:  # noqa: BLE001
            logger.warning("[materials] OCR 判定失败 %s: %s", p, e)
    return pages


def _parse_papers_into_draft(q_path, ans_path=None, progress=None):
    """题本(+答案) → (questions, stats)。**同步请求与后台 OCR 任务共用**这一套逻辑。

    与旧版的唯一差别：取文本从 `extract_lines_any()` 换成 `extract_lines_hybrid()` ——
    先走文字层（行为和以前完全一致），抽不到才 OCR。
    """
    from ....services import answer_ingest as _answers
    from ....services.ocr_service import extract_lines_hybrid
    from ....services.paper_docx_parser import attach_judge_options, split_questions

    q_lines, q_meta = extract_lines_hybrid(q_path, allow_ocr=True, progress=progress)
    questions, stats = split_questions(q_lines)
    stats["question_source"] = q_meta
    if ans_path:
        judge_nums: set[int] = set()
        # 2026-11-29（用户要求）：学生解析建卷的答案也走 300dpi + 定点二值化补漏
        # （与管理员补答案同一口径），避免被水印压住的题号行整行丢。
        a_ext = _os.path.splitext(str(ans_path))[1].lstrip(".").lower()
        amap, a_meta = _answers.parse_answer_file(
            str(ans_path), a_ext, expected=len(questions), judge_out=judge_nums)
        for q in questions:
            if not q.get("answer") and q["index"] in amap:
                q["answer"] = amap[q["index"]]
        # 判断题（用户口径 2026-11-27）：补 A=正确 / B=错误 两个选项，
        # 否则草稿里是"有答案、无选项"，入库后学生答题页没有按钮可点。
        stats["judge_options_filled"] = attach_judge_options(questions, judge_nums)
        stats["answers_from_file"] = len(amap)
        stats["answer_source"] = a_meta
        # 回填答案后必须重算置信度，否则预览里明明是"有选项+有答案"却还标 mid
        for q in questions:
            q["confidence"] = ("high" if (len(q.get("options") or []) >= 2 and q.get("answer"))
                               else "mid" if (len(q.get("options") or []) >= 2 or q.get("answer"))
                               else "low")
    stats["answer_count"] = sum(1 for q in questions if q.get("answer"))
    stats["with_answer"] = stats["answer_count"]
    stats["high"] = sum(1 for q in questions if len(q.get("options") or []) >= 2 and q.get("answer"))
    return questions, stats


def _run_ocr_parse_job(job_id: int, q_path: str, ans_path, ans_name: str) -> None:
    """后台任务：把扫描件 OCR 完 → 写回草稿。自己开 session，失败只影响这个任务。"""
    from ....core.database import SessionLocal
    from ....models.models import MaterialParseJob

    db = SessionLocal()

    def _prog(done: int, total: int) -> None:
        _OCR_PROGRESS[job_id] = f"{done}/{total} 页"

    try:
        _OCR_PROGRESS[job_id] = "0/… 页"
        questions, stats = _parse_papers_into_draft(q_path, ans_path, progress=_prog)
        job = db.get(MaterialParseJob, job_id)
        if job is None:
            logger.warning("[materials] OCR 任务 %s 对应的 job 已不存在", job_id)
            return
        job.status = "ready"
        job.question_count = len(questions)
        job.answer_count = int(stats.get("answer_count") or 0)
        job.draft_json = _json_mod.dumps({"questions": questions, "stats": stats},
                                         ensure_ascii=False)
        job.error = None
        db.commit()
        logger.info("[materials] OCR 任务 %s 完成：%s 题 / 答案 %s",
                    job_id, len(questions), stats.get("answer_count"))
    except Exception as e:  # noqa: BLE001
        logger.warning("[materials] OCR 任务 %s 失败: %s", job_id, e)
        try:
            job = db.get(MaterialParseJob, job_id)
            if job is not None:
                job.status = "failed"
                job.error = f"OCR 失败：{type(e).__name__}: {e}"[:480]
                db.commit()
        except Exception:  # noqa: BLE001
            pass
    finally:
        _OCR_PROGRESS.pop(job_id, None)
        try:
            import shutil

            import os as _os2

            shutil.rmtree(_os2.path.dirname(q_path), ignore_errors=True)
        except Exception:  # noqa: BLE001
            pass
        db.close()


@router.post("/my/paper/parse", summary="上传题本(docx/pdf)并解析（可同时传答案文件）")
async def my_paper_parse(
        background_tasks: BackgroundTasks,
        file: UploadFile = File(..., description="题本 docx 或 pdf"),
        answer_file: Optional[UploadFile] = File(None, description="答案解析 docx/pdf（可选，配对上传）"),
        subject: str = Form("gongzhuan"),
        current_user: SysUser = Depends(get_current_user),
        db: Session = Depends(get_db)):
    """解析题本 → 落草稿（不直接入库）。答案优先取"答案文件"，缺失的留给预览页人工补。"""
    from ....models.models import MaterialParseJob
    from ....services.paper_docx_parser import extract_lines, extract_lines_any, split_questions

    role = getattr(current_user, "user_type", "") or ""
    if role not in ("student", "teacher"):
        raise HTTPException(403, "只有学生或老师可以使用试卷解析")
    if subject not in SUBJECTS:
        raise HTTPException(400, "无效科目")

    data, name = await _read_docx_upload(file)

    import tempfile, os

    # ★ 2026-11-27 修（真 bug）：临时文件名原来硬编码成 `.docx`，但本接口从 11-26 起
    #   允许 .pdf（见 `_read_docx_upload`）。当答案文件是 PDF 时，它被存成
    #   `answers.docx` → `extract_lines_any` 按扩展名选解析器 → 用 docx 解析器去读 PDF
    #   → 抛异常 → 被下面的兜底 catch 成「解析失败：文件可能已损坏或不是 docx」。
    #   实测：2017年多省联考（题本 711KB docx + 答案 1230KB pdf）必然失败，
    #   而题本单独传 docx 是正常的 —— 这就是"pdf 版无法上传"的根因。
    #   修法：**按真实扩展名落临时文件**，让解析器走对分支。
    tmpdir = tempfile.mkdtemp(prefix="parse_job_")
    q_ext = os.path.splitext(name)[1].lower() or ".docx"
    q_path = os.path.join(tmpdir, "questions" + q_ext)
    with open(q_path, "wb") as fh:
        fh.write(data)

    ans_name = ""
    ans_path = None
    if answer_file is not None and (answer_file.filename or "").strip():
        adata, ans_name = await _read_docx_upload(answer_file)
        # 同上：答案文件也要按真实扩展名落盘（pdf 必须留 .pdf）
        a_ext = os.path.splitext(ans_name)[1].lower() or ".docx"
        ans_path = os.path.join(tmpdir, "answers" + a_ext)
        with open(ans_path, "wb") as fh:
            fh.write(adata)

    # T107（2026-11-27）：扫描件分流。页数超过同步阈值就转后台任务，
    # 立刻把 job_id 还给前端去轮询 —— 否则 24/48 页的 OCR 会把请求挂 2.5–4.5 分钟。
    from ....services.ocr_service import OCR_SYNC_MAX_PAGES as _SYNC_MAX

    _ocr_pages = _ocr_needed_pages(q_path, ans_path)
    if _ocr_pages > _SYNC_MAX:
        job = MaterialParseJob(uploader_id=current_user.user_id, subject=subject,
                               file_name=name, answer_file_name=ans_name or None,
                               status="parsing", question_count=0, answer_count=0)
        db.add(job)
        db.commit()
        db.refresh(job)
        _OCR_PROGRESS[job.job_id] = f"0/{_ocr_pages} 页"
        background_tasks.add_task(_run_ocr_parse_job, job.job_id, q_path, ans_path, ans_name)
        _audit(db, current_user, "paper_parse_ocr", f"job:{job.job_id}",
               f"{name} → 扫描件转后台 OCR（{_ocr_pages} 页）")
        return {
            "ok": True, "job_id": job.job_id, "status": job.status,
            "question_count": 0, "answer_count": 0,
            "stats": {"ocr": True, "ocr_pages": _ocr_pages},
            "ocr": True, "ocr_pages": _ocr_pages,
            "note": (f"这份文件是扫描件（图片型 PDF，{_ocr_pages} 页），已转入后台 OCR 识别，"
                     f"约需 {max(1, round(_ocr_pages * 6 / 60))} 分钟，请稍候…"),
        }

    try:
        questions, stats = _parse_papers_into_draft(q_path, ans_path)
    except Exception as e:  # noqa: BLE001
        logger.warning("[materials] 试卷解析失败 %s: %s", name, e)
        job = MaterialParseJob(uploader_id=current_user.user_id, subject=subject, file_name=name,
                               answer_file_name=ans_name or None, status="failed",
                               error=f"{type(e).__name__}: {e}"[:480])
        db.add(job)
        db.commit()
        # 2026-11-27：文案原本只会说 docx，但接口同时接受 pdf，容易误导用户以为是格式问题。
        raise HTTPException(
            400,
            f"解析失败：{name} 读不出内容（可能已损坏、或是扫描件/图片 PDF）。"
            "支持 .docx 与 .pdf；.doc 请先另存为 .docx")

    # D85：解析阶段就把题本字节落到内容寻址存储（此时资料还没建，material_id 未知），
    # confirm 时再挂成 primary 原件 —— 否则"解析建的卷"没有原件可预览，与上传建卷产物不一致。
    stored_path = file_sha = None
    file_size = None
    try:
        from ....services import material_files as _files

        file_sha, stored_path, file_size = _files.ensure_blob(data, name)
    except Exception as e:  # noqa: BLE001 - 落盘失败不该让解析整体失败
        logger.warning("[materials] 题本落盘失败（%s）：%s", name, e)

    job = MaterialParseJob(
        uploader_id=current_user.user_id, subject=subject, file_name=name,
        answer_file_name=ans_name or None, status="ready",
        question_count=len(questions), answer_count=int(stats.get("answer_count") or 0),
        draft_json=_json_mod.dumps({"questions": questions, "stats": stats}, ensure_ascii=False),
        stored_path=stored_path, file_sha256=file_sha, file_size=file_size,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    _audit(db, current_user, "paper_parse", f"job:{job.job_id}",
           f"{name} → {len(questions)} 题 / 答案 {stats.get('answer_count') or 0}")

    return {
        "ok": True, "job_id": job.job_id, "status": job.status,
        "question_count": job.question_count, "answer_count": job.answer_count,
        "stats": stats,
        "note": "已解析出草稿，请预览确认后再入库" if questions else "这份文件里没有识别到题目，请检查格式",
    }


@router.get("/my/paper/parse/{job_id}", summary="解析任务状态")
async def my_paper_parse_status(
        job_id: int,
        current_user: SysUser = Depends(get_current_user),
        db: Session = Depends(get_db)):
    job = _parse_job_of(db, job_id, current_user)
    return {
        "ok": True, "job_id": job.job_id, "status": job.status,
        "file_name": job.file_name, "answer_file_name": job.answer_file_name,
        "question_count": job.question_count, "answer_count": job.answer_count,
        "material_id": job.material_id, "paper_id": job.paper_id, "error": job.error,
        # T107：扫描件走后台 OCR 时给前端一个进度（"12/24 页"），任务结束即为 None
        "progress": _OCR_PROGRESS.get(job.job_id),
        "ocr_running": job.status == "parsing",
    }


@router.get("/my/paper/parse/{job_id}/preview", summary="解析草稿预览（逐题）")
async def my_paper_parse_preview(
        job_id: int,
        limit: int = 200,
        current_user: SysUser = Depends(get_current_user),
        db: Session = Depends(get_db)):
    job = _parse_job_of(db, job_id, current_user)
    payload = _json_mod.loads(job.draft_json or "{}")
    questions = payload.get("questions") or []
    return {
        "ok": True, "job_id": job.job_id, "status": job.status,
        "total": len(questions),
        "stats": payload.get("stats") or {},
        "questions": questions[: max(1, min(limit, 500))],
    }


@router.patch("/my/paper/parse/{job_id}", summary="改解析草稿（补答案/删题/改题干）")
async def my_paper_parse_patch(
        job_id: int,
        body: dict,
        current_user: SysUser = Depends(get_current_user),
        db: Session = Depends(get_db)):
    job = _parse_job_of(db, job_id, current_user)
    if job.status not in ("ready", "parsing"):
        raise HTTPException(400, "该任务已确认入库，不能再改")
    payload = _json_mod.loads(job.draft_json or "{}")
    questions = payload.get("questions") or []
    by_index = {int(q["index"]): q for q in questions}

    for patch in (body.get("questions") or []):
        try:
            idx = int(patch.get("index"))
        except (TypeError, ValueError):
            continue
        q = by_index.get(idx)
        if not q:
            continue
        if "answer" in patch:
            q["answer"] = str(patch["answer"] or "").strip().upper()[:4]
        if "stem" in patch and patch["stem"]:
            q["stem"] = str(patch["stem"])[:800]
        if "drop" in patch and patch["drop"]:
            questions = [x for x in questions if int(x["index"]) != idx]

    for q in questions:
        q["confidence"] = ("high" if (len(q.get("options") or []) >= 2 and q.get("answer"))
                           else "mid" if (len(q.get("options") or []) >= 2 or q.get("answer"))
                           else "low")
    stats = payload.get("stats") or {}
    stats["questions"] = len(questions)
    stats["answer_count"] = sum(1 for q in questions if q.get("answer"))
    stats["with_answer"] = stats["answer_count"]
    payload["questions"] = questions
    payload["stats"] = stats
    job.draft_json = _json_mod.dumps(payload, ensure_ascii=False)
    job.question_count = len(questions)
    job.answer_count = stats["answer_count"]
    db.commit()
    return {"ok": True, "job_id": job.job_id, "question_count": job.question_count,
            "answer_count": job.answer_count}


@router.post("/my/paper/parse/{job_id}/confirm", summary="确认入库建卷（B3 待实现）")
async def my_paper_parse_confirm(
        job_id: int,
        body: Optional[dict] = None,
        current_user: SysUser = Depends(get_current_user),
        db: Session = Depends(get_db)):
    job = _parse_job_of(db, job_id, current_user)  # T69_confirm
    if job.status == "confirmed":
        return {"ok": True, "job_id": job.job_id, "material_id": job.material_id,
                "paper_id": job.paper_id, "note": "这个任务已经确认入库，未重复创建"}

    from ....models.models import QuestionBank, ExamPaper, PaperQuestionRelation, QuestionSubject

    payload = _json_mod.loads(job.draft_json or "{}")
    questions = payload.get("questions") or []
    if not questions:
        raise HTTPException(400, "草稿里没有题目，无法入库")

    # ★ 2026-11-27（用户口径）：**缺答案的题不允许建卷**。
    #   原来这条硬门槛只挡在上传口（D84-B 的 REQUIRE_FULL_ANSWER_COVERAGE_FOR_EXAM），
    #   解析建卷的 confirm 没挡 → 99/100 的草稿也能建出卷，卷建好了学生点进去却被
    #   exam_ready 拦住"还差 1 题"，等于白建。这里与上传口保持同一口径。
    if REQUIRE_FULL_ANSWER_COVERAGE_FOR_EXAM:
        _miss = [int(q.get("index") or (i + 1)) for i, q in enumerate(questions)
                 if not str(q.get("answer") or "").strip()]
        # 2026-11-28：题干为空同样不能建卷（建题时会 `continue` 悄悄丢掉，卷里题数会缩水）
        _no_stem = [int(q.get("index") or (i + 1)) for i, q in enumerate(questions)
                    if not str(q.get("stem") or "").strip()]
        if _miss or _no_stem:
            _parts = []
            if _miss:
                _head = "、".join(str(x) for x in _miss[:8])
                _tail = " 等" if len(_miss) > 8 else ""
                _parts.append(f"第 {_head}{_tail} 题没找到答案")
            if _no_stem:
                _head2 = "、".join(str(x) for x in _no_stem[:8])
                _tail2 = " 等" if len(_no_stem) > 8 else ""
                _parts.append(f"第 {_head2}{_tail2} 题没有题干（可能是纯图片题）")
            raise HTTPException(400, (
                f"这套卷有 {len(questions) - len(_miss) - len(_no_stem)}/{len(questions)} 题可用"
                f"（{'；'.join(_parts)}），**不能建卷**。"
                "请在上一步预览里逐题补上答案/题干，或重新上传一份完整的答案文件"))

    # 1) 科目：question_subject 按名称/编码匹配（库里只有"公专"这类中文名）
    subj_map = {"gongzhuan": "公专", "xingce": "行测", "shenlun": "申论"}
    want = subj_map.get(job.subject, "公专")
    subj = db.query(QuestionSubject).filter(QuestionSubject.subject_name == want).first()
    if subj is None:
        subj = db.query(QuestionSubject).first()
    if subj is None:
        raise HTTPException(400, "题库里没有可用科目，无法入库")
    subject_id = subj.subject_id

    # 2) 建卷（私有归属；PUBLISHED 才能被 /session 允许开考）
    import time as _t

    code = f"MY-{_t.strftime('%Y%m%d')}-{job.job_id}"
    # ★ 2026-11-27 修（真实 500）：同一份解析草稿被**重复确认**时，`paper_code`
    #   （= MY-日期-job_id）会重复插入 → `UNIQUE constraint failed: exam_paper.paper_code`
    #   → 全局 500「系统内部错误，请稍后重试」（实测 material 161 的 confirm 连报两次）。
    #   处理：先看这个 code 是不是已经建过卷——已存在就**复用**，不重复建
    #   （重复确认本该幂等）；若编号被别的卷占用，则追加序号保证唯一。
    _exist = db.query(ExamPaper).filter(ExamPaper.paper_code == code).first()
    if _exist is not None:
        _owner_ok = int(_exist.creator_id or 0) == int(current_user.user_id)
        if _owner_ok:
            # 幂等：直接沿用已有卷（老代码会在下面重复建题，故这里先清掉旧关联
            # 再由后续步骤重新写入，语义等同"重建这套卷"，但不会撞唯一键）
            code = _exist.paper_code
            for _rel in db.query(PaperQuestionRelation).filter(
                    PaperQuestionRelation.paper_id == _exist.paper_id).all():
                db.delete(_rel)
            db.flush()
            paper = _exist
            paper.question_count = len(questions)
            paper.total_score = round(sum(float(q.get("score") or 1) for q in questions), 1)
            paper.paper_type = "PUBLISHED"
            paper.exam_open = 1
            db.flush()
        else:
            _suffix = 2
            while db.query(ExamPaper).filter(ExamPaper.paper_code == f"{code}-{_suffix}").first():
                _suffix += 1
            code = f"{code}-{_suffix}"
            paper = None
    else:
        paper = None

    total = sum(float(q.get("score") or 1) for q in questions)
    if paper is None:
        paper = ExamPaper(
            paper_name=(job.file_name or "我的试卷").rsplit(".", 1)[0][:120],
            original_title=job.file_name,
            paper_code=code,
            subject_id=subject_id,
            creator_id=current_user.user_id,
            duration=100,
            total_score=round(total, 1),
            question_count=len(questions),
            # exam_type 是枚举（SIMULATION/PRACTICE/FORMAL）；老师/学生自建卷按 "练习" 记
            exam_type="PRACTICE",
            paper_type="PUBLISHED",
            # composition_method 是 NOT NULL（库里枚举），不给值会 IntegrityError；
            # 老师/学生自建卷来源是"手工/上传"，用 OTHER 语义最贴近既有取值。
            composition_method="MANUAL",
            exam_open=1,
            # 2026-11-27：自建练习卷不限次数。不能写 None（PaperListResponse.max_attempts
            # 是非空 int，NULL 会让 /api/papers/list 500），故用足够大的数。
            max_attempts=999,
        )
        db.add(paper)
        db.flush()

    # 3) 建题 + 绑题
    created = 0
    for order, q in enumerate(questions, start=1):
        opts = [{"key": o.get("label"), "value": o.get("text")} for o in (q.get("options") or [])]
        stem = (q.get("stem") or "").strip()
        if not stem:
            continue
        qb = QuestionBank(
            subject_id=subject_id,
            type_id=_type_id_of(q),  # 1=单选 / 2=多选（D8：按解析结果落库，不再一律单选）
            question_content=stem[:2000],
            options=_json_mod.dumps(opts, ensure_ascii=False),
            answer=(q.get("answer") or "")[:10],
            answer_analysis=(q.get("explanation") or None),
            difficulty=3,
            score=1,
            status=1,
            audit_status=1,
            creator_id=current_user.user_id,
            question_number=order,
        )
        db.add(qb)
        db.flush()
        db.add(PaperQuestionRelation(paper_id=paper.paper_id, question_id=qb.question_id,
                                     question_order=order, question_score=1))
        created += 1

    paper.question_count = created
    paper.total_score = round(created * 1.0, 1)

    # 4) 建一条私有「考试试卷」资料并关联（学生端"进入考试"靠它）
    mat = StudyMaterial(
        subject=job.subject, type="paper",
        title=(job.file_name or "我的试卷").rsplit(".", 1)[0][:200],
        badge=code, paper_code=code, placement="both", status=1,
        visibility="private", owner_id=current_user.user_id, creator_id=current_user.user_id,
        content="", list_time=datetime.now(),
    )
    db.add(mat)
    db.flush()

    # 5) D85：把解析阶段落盘的题本挂成资料原件（已有原件则跳过 → 幂等）
    file_attached = False
    stored_path = (getattr(job, "stored_path", None) or "").strip()
    if stored_path:
        from ....services import material_files as _files

        exists = _files.list_for_material(db, mat.material_id)
        if not exists:
            try:
                _files.save_from_path(db, mat.material_id, str(_files.resolve_abs_path(stored_path)),
                                      job.file_name or "我的试卷.docx", role="primary",
                                      source="parse", uploader_id=current_user.user_id)
                file_attached = True
            except Exception as e:  # noqa: BLE001 - 挂原件失败不该让建卷失败
                logger.warning("[materials] 解析建卷挂原件失败 material=%s: %s", mat.material_id, e)

    job.status = "confirmed"
    job.material_id = mat.material_id
    job.paper_id = paper.paper_id
    _audit(db, current_user, "paper_parse_confirm", f"job:{job.job_id}",
           f"建题 {created} / 卷 {code}" + (" / 已挂原件" if file_attached else ""))
    db.commit()

    return {
        "ok": True, "job_id": job.job_id, "material_id": mat.material_id,
        "paper_id": paper.paper_id, "paper_code": code,
        "question_count": created, "answer_count": job.answer_count,
        "file_attached": file_attached,
        "note": "已建卷并放进「我的专属资料」，可以进入考试了"
                + ("（原件已一并留档，可在卡片上「预览」）" if file_attached else ""),
    }

# ============================================================================
# 需求3（2026-11-26）：上传去重 + 回收站（软删除/恢复/7 天自动清理）
# ============================================================================

RECYCLE_KEEP_DAYS = 7


def _purge_expired_recycle(db: Session, user: SysUser) -> int:
    """清掉本账号回收站里超过 7 天的资料（连带原件/发布记录）。返回清理条数。"""
    from datetime import timedelta

    deadline = datetime.now() - timedelta(days=RECYCLE_KEEP_DAYS)
    rows = (db.query(StudyMaterial)
            .filter(or_(StudyMaterial.owner_id == user.user_id,
                        StudyMaterial.creator_id == user.user_id),
                    StudyMaterial.status == -1,
                    StudyMaterial.deleted_at.isnot(None),
                    StudyMaterial.deleted_at < deadline)
            .all())
    for m in rows:
        db.query(MaterialPublish).filter(MaterialPublish.material_id == m.material_id).delete()
        try:
            from ....models.models import MaterialFile
            db.query(MaterialFile).filter(MaterialFile.material_id == m.material_id).delete()
        except Exception:  # noqa: BLE001
            pass
        db.delete(m)
    if rows:
        db.commit()
    return len(rows)


def _purge_expired_recycle_all(db: Session, keep_days: int = RECYCLE_KEEP_DAYS) -> int:
    """**跨账号**清理超过 `keep_days` 天的回收站资料（D81：真定时任务调用）。

    与 `_purge_expired_recycle()`（按用户）的区别：这里没有"当前用户"，由调度器每日跑。
    只碰 `status=-1 且 deleted_at 非空 且 deleted_at < now-keep_days` 的行——
    `deleted_at` 只有新版删除接口会写，历史遗留行（`deleted_at` 为空）永远不会被这里删掉
    （用户要求保留，见 D84 说明）。边界**严格小于**：正好满 7 天当天仍可恢复。
    """
    from datetime import timedelta

    deadline = datetime.now() - timedelta(days=keep_days)
    rows = (db.query(StudyMaterial)
            .filter(StudyMaterial.status == -1,
                    StudyMaterial.deleted_at.isnot(None),
                    StudyMaterial.deleted_at < deadline)
            .all())
    if not rows:
        return 0
    from ....models.models import MaterialFile

    for m in rows:
        db.query(MaterialPublish).filter(MaterialPublish.material_id == m.material_id).delete()
        db.query(MaterialFile).filter(MaterialFile.material_id == m.material_id).delete()
        db.delete(m)
    db.commit()
    return len(rows)


def _dup_by_hash(db: Session, user: SysUser, sha256: str):
    """同账号下是否已上传过相同内容（sha256 命中且未删除）。"""
    from ....models.models import MaterialFile

    hit = (db.query(MaterialFile, StudyMaterial)
           .join(StudyMaterial, StudyMaterial.material_id == MaterialFile.material_id)
           .filter(MaterialFile.sha256 == sha256,
                   StudyMaterial.owner_id == user.user_id,
                   StudyMaterial.status != -1)
           .first())
    return hit


@router.get("/my/recycle", summary="我的回收站（7 天后自动清理）")
async def my_recycle(
        current_user: SysUser = Depends(get_current_user),
        db: Session = Depends(get_db)):
    purged = _purge_expired_recycle(db, current_user)
    # 归属口径与本文件其它「我的资料」一致：owner_id 或 creator_id 是本人（历史数据 owner_id 可能为空）
    mine = or_(StudyMaterial.owner_id == current_user.user_id,
               StudyMaterial.creator_id == current_user.user_id)
    rows = (db.query(StudyMaterial)
            .filter(mine, StudyMaterial.status == -1)
            .order_by(StudyMaterial.deleted_at.desc(), StudyMaterial.material_id.desc())
            .limit(200).all())
    return {
        "ok": True,
        "keep_days": RECYCLE_KEEP_DAYS,
        "purged": purged,
        "items": [{
            "id": m.material_id, "title": m.title, "type": m.type,
            "subject": m.subject, "deleted_at": _iso_cn(m.deleted_at),
            # E4：历史行（deleted_at 为空，来自旧版删除接口）不参与自动清理，
            # 前端据此显示「历史资料·不自动清理」，避免用户以为它们 7 天后会消失。
            "legacy": m.deleted_at is None,
            "days_left": max(0, RECYCLE_KEEP_DAYS - ((datetime.now() - m.deleted_at).days if m.deleted_at else 0)),
        } for m in rows],
    }


@router.post("/my/{material_id}/restore", summary="从回收站恢复")
async def my_restore_material(
        material_id: int,
        current_user: SysUser = Depends(get_current_user),
        db: Session = Depends(get_db)):
    m = db.query(StudyMaterial).filter(StudyMaterial.material_id == material_id).first()
    if not m or (getattr(m, "owner_id", None) != current_user.user_id
                 and m.creator_id != current_user.user_id):
        raise HTTPException(404, "资料不存在")
    m.status = 1
    m.deleted_at = None
    db.commit()
    return {"ok": True, "material_id": material_id, "note": "已恢复到「我的专属资料」"}


def _apply_answers_to_paper(db: Session, paper, amap: dict, *, require_full: bool, actor_title: str = "") -> dict:
    """把 `{题号: 答案}` 覆盖进卷内各题；返回 {changed, total, missing}。

    D87（2026-11-26）：学生端「改答案」与管理端「补答案」共用这一份逻辑，避免两条链路
    对"题号怎么对齐"各写一遍。对齐规则：**按 `paper_question_relation.question_order`**，
    取不到时退回 `question_bank.question_number`；答案里超出卷内题数的部分直接忽略。

    `require_full=True` 时（管理端补公共卷答案），只要有题拿不到答案就抛 400 并列出题号——
    因为"补了 90/96 题"的公共卷，学生照样开不了考，不如明确拒绝。
    """
    from ....models.models import QuestionBank, PaperQuestionRelation

    rows = (db.query(PaperQuestionRelation, QuestionBank)
            .join(QuestionBank, QuestionBank.question_id == PaperQuestionRelation.question_id)
            .filter(PaperQuestionRelation.paper_id == paper.paper_id)
            .order_by(PaperQuestionRelation.question_order.asc())
            .all())
    if not rows:
        raise HTTPException(400, "这套卷里还没有题目，无法录答案")

    changed = 0
    missing: list[int] = []
    for order, (rel, qb) in enumerate(rows, start=1):
        seq = int(getattr(rel, "question_order", 0) or order)
        ans = amap.get(seq) or amap.get(int(getattr(qb, "question_number", 0) or 0))
        if not ans:
            missing.append(seq)
            continue
        if (qb.answer or "").upper() != ans:
            qb.answer = ans
            changed += 1

    if require_full and missing:
        head = "、".join(str(x) for x in missing[:8])
        tail = " 等" if len(missing) > 8 else ""
        raise HTTPException(
            400,
            f"答案只覆盖 {len(rows) - len(missing)}/{len(rows)} 题（第 {head}{tail} 题没找到答案），"
            "未写入。请核对答案文件的题号是否与卷内题号一致")

    # 2026-11-28（软门槛 B）：**补齐了才真正开考**。
    # 原来这里无条件 `exam_open = 1` —— 缺答案的卷也会被标成"可考"，
    # 全靠 `exam_ready` 在入口兜底才没出事；现在与"待补答案"状态保持一致。
    if not missing:
        paper.exam_open = 1
    return {"changed": changed, "total": len(rows), "missing": missing}


@router.post("/my/paper/{material_id}/answers", summary="重传答案文件（改答案；可选补建缺答案的题）")
async def my_reupload_answers(
        material_id: int,
        answer_file: UploadFile = File(...),
        append_missing: bool = Form(False, description="true=把题本里有、卷里缺的题补建进卷"),
        current_user: SysUser = Depends(get_current_user),
        db: Session = Depends(get_db)):
    """需求4 + D84-A：重传答案，覆盖 `question_bank.answer`；可选**补建缺答案的题**。

    D84-A 为什么要"补建"：上传建卷只收录"有答案"的题，缺答案的题**从未落库**
    （`question_bank` 里没有行），所以只覆盖答案补不回来（实测 `parsed=3 changed=0`，
    卷仍少一题、卷面总分仍是 2.0）。`append_missing=true` 时会重新解析**留档的原始题本**，
    把卷里没有的题按原题号顺序补进卷，并重算 `question_count/total_score`。
    幂等：按题干文本判重，已存在的题绝不会重复添加。
    """
    from ....models.models import ExamPaper, QuestionBank, PaperQuestionRelation

    m = db.query(StudyMaterial).filter(StudyMaterial.material_id == material_id).first()
    if not m or getattr(m, "owner_id", None) != current_user.user_id:
        raise HTTPException(404, "资料不存在")
    code = (m.paper_code or "").strip()
    paper = db.query(ExamPaper).filter(ExamPaper.paper_code == code).first() if code else None
    if paper is None:
        raise HTTPException(400, "这份资料还没有可作答卷，无法改答案")

    name = (answer_file.filename or "answers.docx").replace("\\", "/").split("/")[-1]
    if not name.lower().endswith((".docx", ".pdf")):
        raise HTTPException(400, "答案只支持 docx / pdf")
    data = await answer_file.read()
    if not data:
        raise HTTPException(400, "答案文件是空的")

    import tempfile as _tf

    tmp = _tf.mkdtemp(prefix="answers_")
    apath = _os.path.join(tmp, name)
    with open(apath, "wb") as fh:
        fh.write(data)

    # 2026-11-29（用户要求）：学生「改答案」也走 300dpi + 定点二值化补漏，
    # expected 用卷内题数（缺号按卷面题号判断），与管理员补答案同口径。
    from ....services import answer_ingest as _answers

    _rows_total = db.query(PaperQuestionRelation).filter(
        PaperQuestionRelation.paper_id == paper.paper_id).count()
    amap, _a_meta = _answers.parse_answer_file(
        apath, _os.path.splitext(name)[1].lstrip(".").lower(),
        expected=_rows_total or None)
    if not amap:
        raise HTTPException(400, "答案文件里没解析出答案（支持：整段答案表 `1-5 ABCDA`、"
                                 "逐题 `答案：A`、解析体 `故正确答案为A`）")

    rows = (db.query(PaperQuestionRelation, QuestionBank)
            .join(QuestionBank, QuestionBank.question_id == PaperQuestionRelation.question_id)
            .filter(PaperQuestionRelation.paper_id == paper.paper_id)
            .order_by(PaperQuestionRelation.question_order.asc())
            .all())
    # D87：覆盖逻辑与「管理端补答案」共用 _apply_answers_to_paper()，避免两条链路各写一套对齐规则。
    # 学生端允许"只覆盖部分题"（其余题先空着，稍后 append_missing 补建），所以 require_full=False。
    applied = _apply_answers_to_paper(db, paper, amap, require_full=False)
    changed = applied["changed"]

    # ---- D84-A：重新解析留档题本，把卷里缺的题补进来 ----
    appended = 0
    missing_in_bank = 0
    source_file = _primary_material_file(db, material_id)
    parsed_all = []
    if source_file is not None:
        try:
            from ....services import material_files as _files

            qpath = str(_files.resolve_abs_path(source_file))
            parsed_all, _stats = _split_questions_safe(qpath)
        except Exception as e:  # noqa: BLE001
            logger.warning("[materials] 补题时读不到原始题本 material=%s: %s", material_id, e)
            parsed_all = []
    if parsed_all:
        existing_stems = {_stem_key(getattr(qb, "question_content", "")) for _r, qb in rows}
        order = max([int(getattr(r, "question_order", 0) or 0) for r, _q in rows] or [0])
        for q in parsed_all:
            key = _stem_key(q.get("stem") or "")
            if not key or key in existing_stems:
                continue
            missing_in_bank += 1
            if not append_missing:
                continue
            ans = (q.get("answer") or amap.get(int(q.get("index") or 0)) or "").strip().upper()[:10]
            if not ans:
                continue                       # 这次答案也没覆盖到它，先不动
            order += 1
            qb = QuestionBank(
                subject_id=paper.subject_id, type_id=_type_id_of(q),
                question_content=(q["stem"] or "")[:2000],
                options=_json_mod.dumps(
                    [{"key": o.get("label"), "value": o.get("text")} for o in (q.get("options") or [])],
                    ensure_ascii=False),
                answer=ans, answer_analysis=(q.get("explanation") or None),
                difficulty=3, score=1, status=1, audit_status=1,
                creator_id=current_user.user_id, question_number=order,
            )
            db.add(qb)
            db.flush()
            db.add(PaperQuestionRelation(paper_id=paper.paper_id, question_id=qb.question_id,
                                         question_order=order, question_score=1))
            existing_stems.add(key)
            appended += 1
    if appended:
        # autoflush=False（core/database.py），不 flush 的话 count 看不到刚 add 的关系行
        db.flush()
        total = db.query(PaperQuestionRelation).filter(
            PaperQuestionRelation.paper_id == paper.paper_id).count()
        paper.question_count = total
        paper.total_score = float(total)

    paper.exam_open = 1
    _audit(db, current_user, "paper_answers", f"material:{material_id}",
           f"更新 {changed} 题 / 补题 {appended} 题")
    db.commit()

    if appended:
        note = (f"已更新 {changed} 题答案，补建 {appended} 题，"
                f"现在共 {paper.question_count} 题（卷面 {paper.total_score:g} 分）")
    elif missing_in_bank and not append_missing:
        note = (f"已更新 {changed} 题答案；题本里还有 {missing_in_bank} 题没进卷"
                "（当初缺答案），可以点「补建」把它们补进来")
    elif missing_in_bank:
        note = f"已更新 {changed} 题答案；还有 {missing_in_bank} 题在这份答案里也没有，未补建"
    else:
        note = f"已更新 {changed} 题答案，可以重新考试了"
    return {"ok": True, "material_id": material_id, "paper_id": paper.paper_id,
            "parsed": len(amap), "changed": changed, "appended": appended,
            "missing_in_bank": missing_in_bank,
            "total_questions": paper.question_count, "total_score": paper.total_score,
            "note": note}


@router.post("/my/paper/{material_id}/answers/patch",
             summary="逐题补答案（学生/教师手动录入）")
async def my_patch_answers(material_id: int, body: dict | None = None,
                           current_user: SysUser = Depends(get_current_user),
                           db: Session = Depends(get_db)):
    """逐题录入答案 —— 软门槛（B）方案里「补答案」抽屉的「手动加一行」。

    为什么需要它：有些答案文件原文就写着「43. 题目缺失，全力搜集中」，
    永远补不出完整答案；只给"重传文件"这条路，这类卷就永远开不了考。
    这里直接按题号写 `question_bank.answer`，复用 `_apply_answers_to_paper` 的对齐规则
    （缺答案的题仍在卷外时，先用 `append_missing` 走重传口补建）。

    Body: `{"items": [{"no": 43, "answer": "A"}, ...]}`（答案支持 A/B/C/D 多选组合如 `ABC`）
    """
    from ....models.models import ExamPaper, StudyMaterial

    body = body or {}
    m = (db.query(StudyMaterial)
         .filter(StudyMaterial.material_id == material_id).first())
    if not m:
        raise HTTPException(404, "资料不存在")
    if not _can_view(db, current_user, m):
        raise HTTPException(404, "资料不存在或没有权限")
    paper = (db.query(ExamPaper)
             .filter(ExamPaper.paper_code == (m.paper_code or "").strip()).first())
    if paper is None:
        raise HTTPException(400, "这张资料还没有可作答卷，先建卷再补答案")

    amap: dict[int, str] = {}
    for it in (body.get("items") or []):
        if not isinstance(it, dict):
            continue
        try:
            no = int(it.get("no"))
        except (TypeError, ValueError):
            continue
        ans = str(it.get("answer") or "").strip().upper()
        if no > 0 and ans:
            amap[no] = ans
    if not amap:
        raise HTTPException(400, "没有可写入的答案（需要 no + answer）")

    # 2026-11-28：**按真实题号**对齐，不能用 `_apply_answers_to_paper`（它先按题序
    # `question_order` 对齐，而"待补答案"的卷题序与真实题号已经错位：
    # 例如第 81 题没答案被排除后，第 82 题在卷里变成题序 81）。
    from ....models.models import PaperQuestionRelation, QuestionBank

    rows = (db.query(PaperQuestionRelation, QuestionBank)
            .join(QuestionBank, QuestionBank.question_id == PaperQuestionRelation.question_id)
            .filter(PaperQuestionRelation.paper_id == paper.paper_id)
            .all())
    by_number = {int(getattr(qb, "question_number", 0) or 0): qb for _rel, qb in rows}
    changed = 0
    not_in_paper: list[int] = []
    for no, ans in amap.items():
        qb = by_number.get(no)
        if qb is None:
            not_in_paper.append(no)
            continue
        if (qb.answer or "").strip().upper() != ans:
            qb.answer = ans
            changed += 1
    db.flush()
    # 真实缺口 = 卷内已有题里仍然没答案的（不是"本批没覆盖"）
    empty = [int(getattr(qb, "question_number", 0) or 0)
             for _rel, qb in rows if not (qb.answer or "").strip()]
    # 2026-11-28：**这张卷可能整体处于「待补答案」**（有题当初就没进卷）。
    # 那种情况下"卷内题都有答案"并不代表可考 —— 手填一个不相关题号的答案
    # 绝不能把残卷放行（实测：给 99/100 的卷填了第 55 题，它就被标成可考了）。
    # 待补状态只能靠「上传答案文件 + 补建缺题」解除。
    _still_pending = "待补答案" in (getattr(paper, "description", "") or "")
    if not empty and not not_in_paper and not _still_pending:
        paper.exam_open = 1
    db.commit()
    db.refresh(paper)
    if not_in_paper:
        note = (f"第 {'、'.join(str(x) for x in not_in_paper[:8])} 题不在卷里"
                "（当初缺答案没收录）。请用上面「上传答案文件」并勾选『同时把缺的题补建进卷』")
    elif empty:
        note = (f"已写入 {changed} 题，但这套卷还有 {len(empty)} 题没答案（第 "
                + "、".join(str(x) for x in empty[:8]) + " 题）")
    elif _still_pending:
        note = ("已写入，但这套卷仍处于「待补答案」：当初有题没进卷，"
                "要用「上传答案文件」并勾选『补建进卷』补齐后才能开考")
    else:
        note = "已补齐，这套卷现在可以开考了"
    return {
        "ok": True,
        "material_id": material_id,
        "paper_id": paper.paper_id,
        "changed": changed,
        "not_in_paper": not_in_paper,
        "missing": empty,
        "still_pending": _still_pending,
        "total_questions": paper.question_count,
        "exam_open": int(getattr(paper, "exam_open", 0) or 0),
        "exam_ready": (not empty) and (not not_in_paper) and (not _still_pending)
                      and int(getattr(paper, "exam_open", 0) or 0) == 1,
        "note": note,
    }


def _maybe_auto_confirm_draft(db: Session, draft, user, expected: int = 0) -> dict:
    """把"上传即导题"产生的草稿**自动确认入库**（用户决策 2026-11-28）。

    为什么要它：管理端上传试卷本来就会自动拆题成**草稿**（P3），但草稿不会自动入库，
    于是管理员直接去「补答案」时会撞「这张卷还没有题目：先导题，再补答案」——
    中间那一步"确认入库"必须人工点。自动确认就是把这一步做掉。

    **质量闸门**（不满足就留在草稿里让人看，绝不静默入库垃圾题）：
      · 题量 ≥ 3；
      · **每一题都有题干**（纯图片题、切坏的题不入库）；
      · 与改进后的切题器（`split_questions`）题量相比 **≥90%** ——
        实测管理端这条链路用的解析器对部分排版明显偏弱
        （2023-2-26 只拆出 3 题/应 100 题、2024-3-17 只 18 题/应 100 题），
        不加这条会静默建出"3 题卷"。
    """
    from ....services import paper_ingest

    try:
        items = paper_ingest.items_of(draft)
        total = len(items)
        with_stem = sum(1 for it in items
                        if str(it.get("stem") or it.get("content") or "").strip())
        if total < 3:
            return {"confirmed": False,
                    "reason": f"只拆出 {total} 题，未自动入库（请在列表里人工确认）"}
        if with_stem < total:
            return {"confirmed": False,
                    "reason": f"{total - with_stem}/{total} 题没有题干（可能是图片题），"
                              "未自动入库（请在列表里人工确认）"}
        if expected and total < int(expected * 0.9):
            return {"confirmed": False, "under_parsed": True,
                    "reason": f"解析器只拆出 {total} 题（应约 {expected} 题），未自动入库"}
        res = paper_ingest.confirm_draft(db, draft, actor_id=user.user_id, auto_paper=True)
        logger.info("[materials] 上传后自动导题：%s 题 → 卷 %s", res.get("created"),
                    res.get("paper_id"))
        return {"confirmed": True, "created": res.get("created"),
                "paper_id": res.get("paper_id"), "paper_code": res.get("paper_code")}
    except Exception as e:  # noqa: BLE001 - 自动入库失败不影响上传
        logger.warning("[materials] 上传后自动确认草稿失败 draft=%s: %s",
                       getattr(draft, "draft_id", None), e, exc_info=True)
        # D5（2026-11-28 修）：原来只回异常类名（`自动入库失败：IngestError`），
        # 看不出是「同 paper_code 已被另一份题本建过题」还是真的解析崩了。
        # 现在带上异常消息（截断），前端 reason 可直接看懂。
        _why = str(e).strip().replace("\n", " ")[:180]
        return {"confirmed": False,
                "reason": f"自动入库失败：{type(e).__name__}"
                          + (f"（{_why}）" if _why else "（无异常消息）")}


def _split_count_of(row) -> int:
    """用**改进后的切题器**数一下这份题本应有多少题（给草稿质量闸门当基准）。"""
    try:
        from ....services.ocr_service import extract_lines_hybrid
        from ....services.paper_docx_parser import split_questions

        lines, _meta = extract_lines_hybrid(material_files.resolve_abs_path(row))
        qs, _st = split_questions(lines)
        return len(qs)
    except Exception as e:  # noqa: BLE001
        logger.warning("[materials] 数题失败（质量闸门跳过）：%s", e)
        return 0


def _after_upload_import(db: Session, material, user, row, draft) -> dict:
    """上传后顺手导题：**先试草稿确认（带闸门），闸门不过就用改进切题器兜底**。

    为什么要兜底：管理端"上传即导题"用的解析器对部分排版明显偏弱
    （实测 2023-2-26 只拆出 3 题 / 应 100 题、2024-3-17 只 18 题 / 应 100 题），
    直接确认这些草稿会**静默建出 3 题卷**——比不导题更糟。
    """
    expected = _split_count_of(row)
    res = _maybe_auto_confirm_draft(db, draft, user, expected=expected)
    # 闸门没过（题太少 / 有题没题干 / 明显少拆）→ 一律用改进切题器兜底，
    # 否则管理员上传完仍旧是"空壳卷"，补答案时又撞「先导题，再补答案」。
    if res.get("confirmed") or not expected:
        return res
    from ....services import paper_ingest

    alt = _auto_import_questions(db, material, user, row)
    if alt.get("imported"):
        try:
            paper_ingest.discard_draft(db, draft)      # 低质量草稿作废，列表里不留误导
        except Exception as e:  # noqa: BLE001
            logger.warning("[materials] 作废低质量草稿失败 draft=%s: %s",
                           getattr(draft, "draft_id", None), e)
        return {"confirmed": True, "source": "split_questions",
                "created": alt["imported"], "paper_id": alt.get("paper_id"),
                "note": f"草稿解析偏少（{res.get('reason')}），已用改进切题器导入 "
                        f"{alt['imported']} 题"}
    return res


def _auto_import_questions(db: Session, material, user, file_row=None) -> dict:
    """管理端上传试卷后**顺手导题**（用户决策 2026-11-28）。

    为什么要有它：管理员上传只做「存原件 + 建空壳卷」，而答案要写到
    `question_bank.answer` 上——卷里没有题，补答案就必然被拦
    「这张卷还没有题目：先导题，再补答案」。学生端上传时这一步是自动做的，
    管理员端原来没有，等于让管理员在"上传"和"补答案"之间手动补一环。

    行为（全部幂等、失败不阻断上传）：
      · 只处理 `type=paper` 且已经建出卷的资料；
      · 卷里**已有题**就直接跳过（重复上传不会把题翻倍）；
      · 取主原件 → `extract_lines_hybrid`（扫描件自动 OCR）→ `split_questions` 切题；
      · 每道题建 `question_bank` + `paper_question_relation`，并回写 `question_count`。
    返回 {"imported": n, "paper_id": id, "hint": 说明或 None}。
    """
    from ....models.models import PaperQuestionRelation, QuestionBank
    from ....services import material_paper_link
    from ....services.ocr_service import extract_lines_hybrid
    from ....services.paper_docx_parser import split_questions

    out: dict = {"imported": 0, "paper_id": None, "hint": None}
    try:
        code = material_paper_link.paper_code_of(material)
        paper = material_paper_link.find_paper(db, code) if code else None
        if paper is None:
            out["hint"] = ("还没有可作答卷（文件名里解析不出「年份 + 地区」）；"
                           "在「改信息」补编号后点「建卷」")
            return out
        out["paper_id"] = paper.paper_id
        exists = (db.query(PaperQuestionRelation)
                  .filter(PaperQuestionRelation.paper_id == paper.paper_id)
                  .count())
        if exists:
            out["hint"] = f"卷里已有 {exists} 题，跳过导入（幂等）"
            return out

        row = file_row or _primary_material_file(db, material.material_id)
        if row is None:
            out["hint"] = "找不到原件，无法导题"
            return out
        path = material_files.resolve_abs_path(row)
        lines, meta = extract_lines_hybrid(path, allow_ocr=True)
        questions, _st = split_questions(lines)
        if not questions:
            out["hint"] = ("题本里没切出题目（可能是扫描件，OCR 也读不出题号）；"
                           "可改用「解析建卷」逐步确认")
            return out

        for order, q in enumerate(questions, start=1):
            stem = (q.get("stem") or "").strip()
            if not stem:
                continue
            qb = QuestionBank(
                subject_id=paper.subject_id, type_id=_type_id_of(q),
                question_content=stem[:2000],
                options=_json_mod.dumps(
                    [{"key": o.get("label"), "value": o.get("text")}
                     for o in (q.get("options") or [])], ensure_ascii=False),
                answer=(q.get("answer") or "")[:10],
                answer_analysis=(q.get("explanation") or None),
                difficulty=3, score=1, status=1, audit_status=1,
                creator_id=user.user_id, question_number=order,
            )
            db.add(qb)
            db.flush()
            db.add(PaperQuestionRelation(paper_id=paper.paper_id, question_id=qb.question_id,
                                         question_order=order, question_score=1))
            out["imported"] += 1
        db.flush()
        total = (db.query(PaperQuestionRelation)
                 .filter(PaperQuestionRelation.paper_id == paper.paper_id).count())
        paper.question_count = total
        paper.total_score = float(total)
        db.flush()
        out["hint"] = (f"已导入 {total} 题（{meta.get('via')} 取文本）；"
                       "下一步可上传答案补答案")
        if not out["imported"]:
            out["hint"] = "题本里的题都没有题干（纯图片题），未导入"
    except Exception as e:  # noqa: BLE001 - 导题失败绝不能连累上传
        logger.warning("[materials] 上传后自动导题失败 material=%s: %s",
                       material.material_id, e, exc_info=True)
        out["hint"] = f"自动导题失败：{type(e).__name__}（可改用「解析建卷」）"
    return out


def _primary_material_file(db: Session, material_id: int):
    """取资料的主原件行（补题要重新解析它）。"""
    from ....models.models import MaterialFile

    return (db.query(MaterialFile)
            .filter(MaterialFile.material_id == material_id)
            .order_by(MaterialFile.file_id.asc())
            .first())


def _split_questions_safe(path: str):
    """解析题本文件 → (questions, stats)；异常由调用方兜（补题失败不应让改答案整体失败）。"""
    from ....services.paper_docx_parser import extract_lines_any, split_questions

    return split_questions(extract_lines_any(path))


def _stem_key(text: str) -> str:
    """题干判重用的归一化：去掉全部空白（题本解析出的空格/换行不稳定）。"""
    return "".join((text or "").split())[:200]

