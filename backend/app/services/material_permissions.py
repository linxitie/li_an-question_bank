"""学生上传卷的只读边界（用户口径，2026-11-28）。

**要求**：学生自己上传的试卷，管理端**只能预览内容**——不能导题、补答案、改信息、
设置考试开关/时间、上架下架、删原件、删资料。

判断口径：`study_material.creator_id` 指向的账号 `user_type == 'student'`。
为什么不用 `visibility`：公开/私有说明"谁能看见"，与"谁能改"是两件事；学生传的卷
即便被公开，管理端也不该替学生改答案、替他定考试时间。老师与管理端自建资料不受影响。

为什么单独成模块：管理端能改一份卷的入口有 8+ 个（导题、补答案、改信息、考试开关、
考试定时、上下架、删原件、删资料，另有解析草稿/答案草稿/批量三个间接入口），
逐个加守卫容易漏；路由层用中间件统一拦（`main.py::student_upload_readonly_guard`），
批量接口在各自处理器里用 `reject_student_uploaded()` 拦。
"""
from __future__ import annotations

from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

#: user_id → 是否学生。避免列表里每行一次查询（一次请求内复用）。
_CACHE: dict[int, bool] = {}


def is_student_uploaded(db: Session, material) -> bool:
    """这份资料是不是**学生自己上传**的。"""
    cid = getattr(material, "creator_id", None)
    if not cid:
        return False
    if cid in _CACHE:
        return _CACHE[cid]
    from ..models.models import SysUser

    u = db.query(SysUser).filter(SysUser.user_id == cid).first()
    ok = bool(u is not None and (getattr(u, "user_type", "") or "") == "student")
    _CACHE[cid] = ok
    return ok


def reject_student_uploaded(db: Session, material, action: str = "修改") -> None:
    """命中"学生上传"就抛 403；否则什么都不做。"""
    if material is None:
        return
    if is_student_uploaded(db, material):
        title = (getattr(material, "title", "") or "")[:24]
        raise HTTPException(403, (
            f"《{title}》是学生自己上传的试卷：管理员只能预览内容，不能{action}。"
            "（如需处理，请让学生在自己的「我的专属资料」里操作）"))


def material_for_paper(db: Session, paper_id: int):
    """paper_id → 对应的资料行（按 paper_code 关联；找不到返回 None）。"""
    from ..models.models import ExamPaper, StudyMaterial

    p = db.query(ExamPaper).filter(ExamPaper.paper_id == int(paper_id)).first()
    code = (getattr(p, "paper_code", "") or "").strip() if p is not None else ""
    if not code:
        return None
    return db.query(StudyMaterial).filter(StudyMaterial.paper_code == code).first()


def material_for_parse_draft(db: Session, draft_id: int):
    """解析草稿 → 资料行。"""
    from ..models.models import PaperParseDraft, StudyMaterial

    d = db.query(PaperParseDraft).filter(PaperParseDraft.draft_id == int(draft_id)).first()
    if d is None:
        return None
    mid = getattr(d, "material_id", None)
    if mid:
        return db.query(StudyMaterial).filter(StudyMaterial.material_id == mid).first()
    pid = getattr(d, "paper_id", None)
    return material_for_paper(db, pid) if pid else None


def material_for_answer_draft(db: Session, draft_id: int):
    """答案草稿 → 资料行。"""
    from ..models.models import PaperAnswerDraft

    d = db.query(PaperAnswerDraft).filter(
        PaperAnswerDraft.draft_id == int(draft_id)).first()
    if d is None or not getattr(d, "paper_id", None):
        return None
    return material_for_paper(db, d.paper_id)


def guard_path(db: Session, method: str, path: str) -> Optional[str]:
    """按"管理端改资料"的路径判定要不要拦；命中返回拒绝原因，否则 None。

    只认**写操作**（POST/PUT/PATCH/DELETE）；GET 永远放行（预览/列表/看考试情况都靠它）。
    批量接口（`/admin/batch*`）在这里放行，由处理器逐条过滤。
    """
    import re

    if method.upper() not in ("POST", "PUT", "PATCH", "DELETE"):
        return None
    if not path.startswith("/api/materials/admin/"):
        return None
    if path.startswith("/api/materials/admin/batch"):
        return None

    m = None
    action = "修改"
    mo = re.match(r"^/api/materials/admin/(\d+)(?:/|$)", path)
    if mo:
        from ..models.models import StudyMaterial

        m = db.query(StudyMaterial).filter(
            StudyMaterial.material_id == int(mo.group(1))).first()
        if "/exam-window" in path or "/exam-open" in path:
            action = "设置考试时间/考试开关"
        elif "/parse" in path:
            action = "导题（解析原件）"
        elif "/files/" in path:
            action = "删除原件"
        elif "/ensure-paper" in path:
            action = "建卷"
        elif path.rstrip("/").endswith("meta"):
            action = "改信息"
        elif "/status" in path:
            action = "上架/下架"
        elif method.upper() == "DELETE":
            action = "删除"

    if m is None:
        mo = re.match(r"^/api/materials/admin/parse-drafts/(\d+)", path)
        if mo:
            m, action = material_for_parse_draft(db, int(mo.group(1))), "导题"
        else:
            mo = re.match(r"^/api/materials/admin/answers/drafts/(\d+)", path)
            if mo:
                m, action = material_for_answer_draft(db, int(mo.group(1))), "补答案"
            else:
                mo = re.match(r"^/api/materials/admin/papers/(\d+)/answers/parse", path)
                if mo:
                    m, action = material_for_paper(db, int(mo.group(1))), "补答案"

    if m is None or not is_student_uploaded(db, m):
        return None
    title = (getattr(m, "title", "") or "")[:24]
    return (f"《{title}》是学生自己上传的试卷：管理员只能预览内容，不能{action}。"
            "（如需处理，请让学生在自己的「我的专属资料」里操作）")
