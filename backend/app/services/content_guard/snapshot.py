"""便携敏感词快照导入（2026-11-30）。

为什么需要：
- 运行时 DFA 读取 SQLite cg_term / cg_variant；
- 本机词库在 backend/data/example_db.sqlite，而 backend/data/* 被 gitignore；
- 其他设备拉分支后没有这份 SQLite，必须从仓库内的只读快照补齐。

快照由 backend/app/resources/content_guard/lexicon_snapshot.json 提供，
只增不覆盖：已有 normalized 词条/变体不会被人工改动覆盖。
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from ...models.content_guard import CgPolicy, CgTerm, CgVariant

logger = logging.getLogger(__name__)

SNAPSHOT_PATH = Path(__file__).resolve().parents[2] / "resources" / "content_guard" / "lexicon_snapshot.json"


def import_snapshot(db: Session, path: Optional[Path] = None) -> dict:
    """把便携快照中缺失的政策/词条/变体补进当前库；返回新增数量。"""
    file = Path(path) if path else SNAPSHOT_PATH
    if not file.is_file():
        return {"enabled": False, "reason": "snapshot_missing", "path": str(file)}

    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("敏感词快照读取失败: %s", exc)
        return {"enabled": False, "reason": "snapshot_invalid", "path": str(file)}

    policies = data.get("policies") or []
    terms = data.get("terms") or []
    variants = data.get("variants") or []
    created_policies = 0
    created_terms = 0
    created_variants = 0
    skipped = 0

    existing_codes = {row.code for row in db.query(CgPolicy.code).all() if row.code}
    for item in policies:
        code = str(item.get("code") or "").strip()
        if not code or code in existing_codes:
            continue
        db.add(CgPolicy(
            code=code,
            title=str(item.get("title") or code)[:200],
            category=str(item.get("category") or "other")[:40],
            level=str(item.get("level") or "reviewed")[:20],
            severity=int(item.get("severity") or 3),
            priority=int(item.get("priority") or 50),
            status=str(item.get("status") or "active")[:20],
            legal_basis=item.get("legal_basis"),
            content=item.get("content"),
            version=int(item.get("version") or 1),
        ))
        existing_codes.add(code)
        created_policies += 1
    db.flush()

    existing_terms = {row.normalized for row in db.query(CgTerm.normalized).all() if row.normalized}
    for item in terms:
        normalized = str(item.get("normalized") or item.get("term") or "").strip()
        if not normalized or normalized in existing_terms:
            skipped += 1
            continue
        db.add(CgTerm(
            term=str(item.get("term") or normalized)[:200],
            normalized=normalized[:200],
            level=str(item.get("level") or "masked")[:20],
            category=str(item.get("category") or "other")[:40],
            weight=float(item.get("weight") or 0.8),
            confidence=float(item.get("confidence") or 0.8),
            status=str(item.get("status") or "active")[:20],
            source="import",
            note="便携词库快照导入（仓库 resources/content_guard/lexicon_snapshot.json）",
            created_by=0,
        ))
        existing_terms.add(normalized)
        created_terms += 1
    db.flush()

    term_rows = {
        row.normalized: row.term_id
        for row in db.query(CgTerm.normalized, CgTerm.term_id).all()
        if row.normalized
    }
    existing_variants = {
        (row.term_id, row.normalized)
        for row in db.query(CgVariant.term_id, CgVariant.normalized).all()
    }
    for item in variants:
        term_key = str(item.get("term") or "").strip()
        normalized = str(item.get("normalized") or item.get("variant") or "").strip()
        term_id = term_rows.get(term_key)
        if not term_id or not normalized or (term_id, normalized) in existing_variants:
            continue
        db.add(CgVariant(
            term_id=term_id,
            variant=str(item.get("variant") or normalized)[:200],
            normalized=normalized[:200],
            kind=str(item.get("kind") or "symbol")[:20],
            status=str(item.get("status") or "active")[:20],
            created_by=0,
        ))
        existing_variants.add((term_id, normalized))
        created_variants += 1
    db.flush()

    result = {
        "enabled": True,
        "policies": created_policies,
        "terms": created_terms,
        "variants": created_variants,
        "skipped": skipped,
        "path": str(file),
        "snapshot_counts": data.get("counts") or {},
    }
    logger.info("便携敏感词快照导入结果: %s", result)
    return result
