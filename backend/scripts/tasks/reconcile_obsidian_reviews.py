#!/usr/bin/env python3
"""单向对账：数据库状态 → Obsidian 状态目录。

默认 dry-run；--apply 才移动文件。不修改数据库。
"""

from __future__ import annotations

import argparse
import re
import shutil
from pathlib import Path

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.models import EssayQuote, NewsArticle, RecruitmentInfo

STATUS_DIR = {
    "pending": "01-待审核",
    "published": "02-已发布",
    "rejected": "03-已拒绝",
}
CHECK_RE = re.compile(r"^\s*-\s*\[[ xX]\]\s*(通过|拒绝|退回修改).*$", re.M)
NOTE_RE = re.compile(r"^\s*-\s*备注[:：].*$", re.M)
STATUS_RE = re.compile(r"^status:\s*.*$", re.M)
NOTICE = "\n\n## 审核\n\n> 审核请在管理员端审核中心完成；本卡片为只读投影。\n"


def expected_status(value: str | None) -> str | None:
    value = (value or "").lower()
    if value in ("published", "approved"):
        return "published"
    if value == "rejected":
        return "rejected"
    if value in ("pending", "high_risk", "needs_changes", "draft"):
        return "pending"
    return None


def find_card(vault: Path, name: str) -> Path | None:
    status_dirs = set(STATUS_DIR.values())
    matches = []
    for path in vault.rglob(name):
        if any(part in {".obsidian", ".trash", ".git", ".worktrees", "node_modules"} for part in path.parts):
            continue
        try:
            top = path.relative_to(vault).parts[0]
        except (ValueError, IndexError):
            continue
        # 只整理生命周期目录中的卡片；不移动 01-金句素材库 等源资料。
        if top in status_dirs:
            matches.append(path)
    if not matches:
        return None
    # 优先待审核，其次按路径稳定排序。
    matches.sort(key=lambda p: (STATUS_DIR["pending"] not in p.parts, str(p)))
    return matches[0]


def target_for(source: Path, vault: Path, status: str) -> Path:
    relative = source.relative_to(vault)
    parts = list(relative.parts)
    if parts:
        parts = parts[1:]
    return vault / STATUS_DIR[status] / Path(*parts)


def clean_card(path: Path, status: str, apply: bool) -> bool:
    text = path.read_text(encoding="utf-8")
    cleaned = CHECK_RE.sub("", text)
    cleaned = NOTE_RE.sub("", cleaned)
    cleaned = STATUS_RE.sub(f"status: {status}", cleaned, count=1)
    if "管理员端审核中心完成" not in cleaned:
        cleaned = cleaned.rstrip() + NOTICE
    changed = cleaned != text
    if changed and apply:
        path.write_text(cleaned, encoding="utf-8")
    return changed


def reconcile_vault(vault: Path, records, name_fn, status_fn, apply: bool) -> dict:
    report = {"planned": 0, "moved": 0, "missing": 0, "cleaned": 0, "unknown": 0}
    for record in records:
        status = expected_status(status_fn(record))
        if status is None or status == "pending":
            report["unknown"] += 1
            continue
        name = name_fn(record)
        source = find_card(vault, name)
        if source is None:
            report["missing"] += 1
            print(f"[MISSING] {name}")
            continue
        target = target_for(source, vault, status)
        if source.resolve() != target.resolve():
            report["planned"] += 1
            print(f"[{'MOVE' if apply else 'DRY-RUN'}] {source} -> {target}")
            if apply:
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    target.unlink()
                shutil.move(str(source), str(target))
                report["moved"] += 1
                source = target
        if clean_card(source, status, apply):
            report["cleaned"] += 1
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    db = SessionLocal()
    try:
        news = db.query(NewsArticle).filter(
            NewsArticle.review_status.in_(("published", "rejected"))
        ).all()
        quotes = db.query(EssayQuote).filter(
            EssayQuote.review_status.in_(("published", "rejected"))
        ).all()
        jobs = db.query(RecruitmentInfo).filter(
            RecruitmentInfo.parse_status.in_(("published", "rejected"))
        ).all()
    finally:
        db.close()

    news_vault = Path(settings.VAULT_PATH_NEWS)
    quote_vault = Path(settings.VAULT_PATH_QUOTE)
    job_vault = Path(settings.VAULT_PATH_JOB)
    reports = {
        "news": reconcile_vault(
            news_vault,
            news,
            lambda n: f"news_{n.news_id:06d}.md",
            lambda n: n.review_status,
            args.apply,
        ),
        "quotes": reconcile_vault(
            quote_vault,
            quotes,
            lambda q: f"{q.quote_uid or f'q_{q.quote_id:06d}'}.md",
            lambda q: q.review_status,
            args.apply,
        ),
        "jobs": reconcile_vault(
            job_vault,
            jobs,
            lambda j: f"job_{j.recruitment_id:06d}.md",
            lambda j: j.parse_status,
            args.apply,
        ),
    }
    print({"apply": args.apply, "reports": reports})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
