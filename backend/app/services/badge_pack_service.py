# -*- coding: utf-8 -*-
"""徽章包导入与图片寻址（P3B）。

为什么包和成就分开：
    成就是业务规则（何时获得），徽章包是视觉资产（长什么样）。运营换一套图
    不应该改动成就阈值，也不应该让已获得记录失效，所以包单独存、按 badge_key
    与成就的 condition_code 对齐。
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image
from sqlalchemy.orm import Session

from ..core.config import settings
from ..models.models import BadgePack

PACK_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{2,63}$")
BADGE_KEY = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")
VERSION = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
IMAGE = re.compile(r"^assets/[A-Za-z0-9._/-]+\.(png|webp)$")
TIERS = {"bronze", "silver", "gold", "platinum", "diamond"}
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_TOTAL_BYTES = 200 * 1024 * 1024
MAX_FILES = 1000


class BadgePackError(ValueError):
    pass


def pack_root() -> Path:
    root = Path(settings.BADGE_PACK_DIR)
    if not root.is_absolute():
        root = Path.cwd() / root
    return root


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _validate(pack: dict) -> list[str]:
    errors: list[str] = []
    for key in ("schema_version", "pack_id", "name", "version", "owner", "published_at", "badges"):
        if key not in pack:
            errors.append(f"缺少字段 {key}")
    if pack.get("schema_version") != 1:
        errors.append("schema_version 必须是 1")
    if not PACK_ID.match(str(pack.get("pack_id", ""))):
        errors.append("pack_id 非法")
    if not VERSION.match(str(pack.get("version", ""))):
        errors.append("version 必须形如 1.0.0")
    if not str(pack.get("name") or "").strip():
        errors.append("name 不能为空")
    if not str(pack.get("owner") or "").strip():
        errors.append("owner 不能为空")
    badges = pack.get("badges")
    if not isinstance(badges, list) or not badges:
        errors.append("badges 必须是非空数组")
        return errors
    seen: set[str] = set()
    for index, badge in enumerate(badges):
        where = f"badges[{index}]"
        if not isinstance(badge, dict):
            errors.append(f"{where} 不是对象")
            continue
        key = str(badge.get("badge_key", ""))
        if not BADGE_KEY.match(key):
            errors.append(f"{where}.badge_key 非法")
        elif key in seen:
            errors.append(f"{where}.badge_key 重复：{key}")
        seen.add(key)
        if badge.get("tier") not in TIERS:
            errors.append(f"{where}.tier 非法")
        if not IMAGE.match(str(badge.get("image", ""))):
            errors.append(f"{where}.image 必须是 assets/ 下的 png/webp")
        if not str(badge.get("name") or "").strip():
            errors.append(f"{where}.name 不能为空")
    return errors


def _safe_member(name: str) -> str:
    path = Path(name)
    if path.is_absolute() or ".." in path.parts:
        raise BadgePackError(f"压缩包路径非法：{name}")
    return path.as_posix()


def import_zip(db: Session, data: bytes, user_id: int | None) -> dict[str, Any]:
    if len(data) > MAX_TOTAL_BYTES:
        raise BadgePackError("压缩包超过 200 MB")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise BadgePackError("不是有效的 zip") from exc
    infos = [i for i in archive.infolist() if not i.is_dir()]
    if len(infos) > MAX_FILES:
        raise BadgePackError(f"文件数超过 {MAX_FILES}")
    total = sum(i.file_size for i in infos)
    if total > MAX_TOTAL_BYTES:
        raise BadgePackError("解压后超过 200 MB")
    names = {_safe_member(i.filename): i for i in infos}
    if "pack.json" not in names:
        raise BadgePackError("压缩包根目录缺少 pack.json")
    raw = archive.read(names["pack.json"])
    try:
        pack = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BadgePackError(f"pack.json 解析失败：{exc}") from exc
    errors = _validate(pack)
    if errors:
        raise BadgePackError("；".join(errors[:8]))

    pack_id = str(pack["pack_id"])
    version = str(pack["version"])
    exists = (
        db.query(BadgePack)
        .filter(BadgePack.pack_id == pack_id, BadgePack.version == version)
        .first()
    )
    if exists:
        raise BadgePackError(f"版本已存在：{pack_id} v{version}；换版本号或先下架旧包")

    root = pack_root()
    incoming = root / ".incoming"
    incoming.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="pack-", dir=incoming))
    try:
        with archive:
            for badge in pack["badges"]:
                rel = str(badge["image"])
                if rel not in names:
                    raise BadgePackError(f"缺少图片：{rel}")
                payload = archive.read(names[rel])
                if len(payload) > MAX_IMAGE_BYTES:
                    raise BadgePackError(f"图片超过 10 MB：{rel}")
                try:
                    with Image.open(io.BytesIO(payload)) as image:
                        width, height = image.size
                        image.verify()
                except Exception as exc:  # Pillow 的异常类型很杂，统一转成可读错误
                    raise BadgePackError(f"图片损坏：{rel}（{exc}）") from exc
                expected = str(badge.get("image_sha256") or "")
                actual = _sha256(payload)
                if expected and expected != actual:
                    raise BadgePackError(f"图片 sha256 不一致：{rel}")
                if badge.get("width") and int(badge["width"]) != width:
                    raise BadgePackError(f"图片宽度与声明不一致：{rel}")
                if badge.get("height") and int(badge["height"]) != height:
                    raise BadgePackError(f"图片高度与声明不一致：{rel}")
                target = tmp / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(payload)
                badge["image_sha256"] = actual
                badge["width"] = width
                badge["height"] = height
        (tmp / "pack.json").write_text(
            json.dumps(pack, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        final = root / pack_id / version
        if final.exists():
            shutil.rmtree(final)
        final.parent.mkdir(parents=True, exist_ok=True)
        os.replace(tmp, final)
    finally:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)

    row = BadgePack(
        pack_id=pack_id,
        version=version,
        name=str(pack["name"]),
        owner=str(pack["owner"]),
        description=str(pack.get("description") or ""),
        manifest=pack,
        sha256=_sha256(raw),
        status="published",
        created_by=user_id,
        created_at=datetime.now(),
        published_at=datetime.now(),
    )
    db.add(row)
    db.commit()
    return {
        "ok": True,
        "pack_id": pack_id,
        "version": version,
        "badges": len(pack["badges"]),
        "sha256": row.sha256,
    }


def published_badge_map(db: Session) -> dict[str, dict[str, Any]]:
    rows = (
        db.query(BadgePack)
        .filter(BadgePack.status == "published")
        .order_by(BadgePack.published_at.desc())
        .all()
    )
    mapping: dict[str, dict[str, Any]] = {}
    for row in rows:
        for badge in (row.manifest or {}).get("badges") or []:
            key = str(badge.get("badge_key") or "")
            if not key or key in mapping:
                continue
            mapping[key] = {
                "image_url": f"/api/badge-packs/assets/{row.pack_id}/{row.version}/{badge['image']}",
                "pack_id": row.pack_id,
                "version": row.version,
                "tier": badge.get("tier"),
            }
    return mapping


def asset_path(pack_id: str, version: str, rel: str) -> Path:
    if not PACK_ID.match(pack_id) or not VERSION.match(version):
        raise BadgePackError("包 ID/版本非法")
    if not IMAGE.match(rel):
        raise BadgePackError("图片路径非法")
    root = pack_root().resolve()
    target = (root / pack_id / version / rel).resolve()
    if root not in target.parents:
        raise BadgePackError("图片路径逃逸")
    if not target.is_file():
        raise BadgePackError("图片不存在")
    return target
