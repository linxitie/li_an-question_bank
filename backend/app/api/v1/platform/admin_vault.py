# -*- coding: utf-8 -*-
"""管理员端联邦 Vault 只读浏览 + 同步/回滚触发（P3B）。

后端只读挂载 `/srv/liankao/vaults`，真正的 git 拉取在 vault-sync sidecar 里做。
这样 web 进程不需要 git/token，也不会因为一次慢拉取把请求线程拖住。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ....core.config import settings
from ....core.database import get_db
from ....core.security import get_current_admin
from ....models.models import SysOperationLog, SysUser

router = APIRouter(prefix="/api/admin/vault", tags=["管理员端-联邦知识库"])

MODULES: dict[str, dict[str, str]] = {
    "daily": {"name": "每日资讯", "content_root": "vault", "kinds": "quote,news,job"},
    "xiaozhi": {"name": "联考小智", "content_root": "vault", "kinds": ""},
    "weekly": {"name": "周任务", "content_root": "vault", "kinds": ""},
    "lecturer": {"name": "AI讲师", "content_root": "vault", "kinds": ""},
    "security": {"name": "AI自动化网络安全保障", "content_root": "vault", "kinds": ""},
    "moderation": {"name": "舆情审核", "content_root": "vault", "kinds": ""},
    "knowledge": {"name": "知识库", "content_root": "vault", "kinds": ""},
}


def _module(module: str) -> dict[str, str]:
    if module not in MODULES:
        raise HTTPException(status_code=404, detail=f"未知模块：{module}")
    return MODULES[module]


def _json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _audit(module_dir: Path, limit: int = 20) -> list[dict[str, Any]]:
    path = module_dir / "audit.jsonl"
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines()[-limit:]:
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def _frontmatter(text: str) -> tuple[dict[str, Any], str]:
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end < 0:
        return {}, text
    meta: dict[str, Any] = {}
    for line in text[3:end].splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        meta[key.strip()] = value.strip().strip('"').strip("'")
    return meta, text[end + 4 :].lstrip("\n")


def _content_root(module: str) -> Path | None:
    base = Path(settings.VAULT_ROOT) / module / "current"
    if not base.exists():
        return None
    root = base / MODULES[module]["content_root"]
    return root if root.is_dir() else None


@router.get("/modules", summary="七个知识库的同步状态")
async def modules(
    current_user: SysUser = Depends(get_current_admin),
):
    base = Path(settings.VAULT_ROOT)
    items = []
    for module, spec in MODULES.items():
        module_dir = base / module
        state = _json(module_dir / "state.json")
        current = module_dir / "current"
        items.append(
            {
                "module": module,
                "name": spec["name"],
                "kinds": [k for k in spec["kinds"].split(",") if k],
                "published": current.exists(),
                "commit": state.get("commit"),
                "published_at": state.get("published_at"),
                "result": state.get("result"),
                "file_count": state.get("file_count"),
                "repo": state.get("repo"),
                "audit": _audit(module_dir, 5),
            }
        )
    return {"total": len(items), "items": items}


@router.get("/{module}/documents", summary="只读列出已发布笔记")
async def documents(
    module: str,
    kind: str = Query("", max_length=16),
    status: str = Query("", max_length=16),
    q: str = Query("", max_length=100),
    limit: int = Query(50, ge=1, le=200),
    current_user: SysUser = Depends(get_current_admin),
):
    _module(module)
    root = _content_root(module)
    if root is None:
        return {"total": 0, "items": [], "message": "该模块还没有发布过版本"}
    needle = q.strip().lower()
    items = []
    for path in sorted(root.rglob("*.md")):
        rel = path.relative_to(root).as_posix()
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        meta, body = _frontmatter(text)
        if kind and str(meta.get("kind") or "") != kind:
            continue
        if status and str(meta.get("status") or "") != status:
            continue
        if needle and needle not in (str(meta.get("title") or "") + body).lower():
            continue
        items.append(
            {
                "id": meta.get("id"),
                "title": meta.get("title"),
                "kind": meta.get("kind"),
                "status": meta.get("status"),
                "owner": meta.get("owner"),
                "updated": meta.get("updated"),
                "path": rel,
                "preview": body.strip().replace("\n", " ")[:160],
            }
        )
        if len(items) >= limit:
            break
    return {"total": len(items), "items": items}


@router.get("/{module}/documents/detail", summary="只读读取一篇笔记")
async def document_detail(
    module: str,
    path: str = Query(..., max_length=300),
    current_user: SysUser = Depends(get_current_admin),
):
    _module(module)
    root = _content_root(module)
    if root is None:
        raise HTTPException(status_code=404, detail="该模块还没有发布过版本")
    target = (root / path).resolve()
    if root.resolve() not in target.parents or target.suffix.lower() != ".md" or not target.is_file():
        raise HTTPException(status_code=404, detail="笔记不存在")
    text = target.read_text(encoding="utf-8")
    meta, body = _frontmatter(text)
    return {"path": path, "meta": meta, "body": body}


def _call_sidecar(path: str, payload: dict[str, Any]) -> dict[str, Any]:
    import urllib.error
    import urllib.request

    url = f"{settings.VAULT_SYNC_URL.rstrip('/')}{path}"
    request = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise HTTPException(status_code=503, detail=f"vault-sync 不可用：{exc}") from exc
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=502, detail="vault-sync 返回非 JSON") from exc


def _log(db: Session, user: SysUser, desc: str, result: str) -> None:
    db.add(
        SysOperationLog(
            user_id=user.user_id,
            user_name=user.username,
            user_role=user.user_type,
            operation_type="知识库",
            module_name="联邦知识库",
            operation_desc=desc[:500],
            request_method="POST",
            response_result=result[:500],
        )
    )
    db.commit()


@router.post("/{module}/sync", summary="立即同步一个知识库")
def sync_module(
    module: str,
    current_user: SysUser = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    _module(module)
    result = _call_sidecar("/sync", {"module": module})
    _log(db, current_user, f"同步知识库 {module}", json.dumps(result, ensure_ascii=False))
    return result


@router.post("/{module}/approve", summary="审批通过 manual_approve 的暂存版本")
def approve_module(
    module: str,
    sha: str = Query(..., min_length=7, max_length=40),
    current_user: SysUser = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    _module(module)
    result = _call_sidecar("/approve", {"module": module, "sha": sha})
    _log(db, current_user, f"审批知识库 {module} {sha}", json.dumps(result, ensure_ascii=False))
    return result


@router.post("/{module}/rollback", summary="回滚到指定版本")
def rollback_module(
    module: str,
    sha: str = Query("", max_length=40),
    current_user: SysUser = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    _module(module)
    result = _call_sidecar("/rollback", {"module": module, "sha": sha})
    _log(db, current_user, f"回滚知识库 {module} {sha or 'last-good'}", json.dumps(result, ensure_ascii=False))
    return result
