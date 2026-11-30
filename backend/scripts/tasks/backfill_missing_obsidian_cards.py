#!/usr/bin/env python3
"""补导出缺失的已审核 Obsidian 卡片。

只补新闻/招考的 published/rejected 卡片；不改数据库，不覆盖已有文件。
默认 dry-run，--apply 才写入。
"""

from __future__ import annotations

import argparse
from pathlib import Path

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.models import NewsArticle, RecruitmentInfo
from app.services.news_obsidian_export import _card as render_news_card
from app.services.recruitment_obsidian_export import _card as render_job_card

STATUS_DIR = {"published": "02-已发布", "rejected": "03-已拒绝"}
SKIP_PARTS = {".obsidian", ".trash", ".git", ".worktrees", "node_modules"}


def find_existing_names(vault: Path) -> set[str]:
    names: set[str] = set()
    for path in vault.rglob("*.md"):
        if any(part in SKIP_PARTS for part in path.parts):
            continue
        try:
            top = path.relative_to(vault).parts[0]
        except (ValueError, IndexError):
            continue
        if top in ("01-待审核", "02-已发布", "03-已拒绝", "04-归档"):
            names.add(path.name)
    return names


def normalize_status(value: str | None) -> str | None:
    value = (value or "").lower()
    if value == "published":
        return "published"
    if value == "rejected":
        return "rejected"
    return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    db = SessionLocal()
    try:
        news_rows = db.query(NewsArticle).filter(
            NewsArticle.review_status.in_(("published", "rejected"))
        ).all()
        job_rows = db.query(RecruitmentInfo).filter(
            RecruitmentInfo.parse_status.in_(("published", "rejected"))
        ).all()
    finally:
        db.close()

    news_vault = Path(settings.VAULT_PATH_NEWS)
    job_vault = Path(settings.VAULT_PATH_JOB)
    news_existing = find_existing_names(news_vault)
    job_existing = find_existing_names(job_vault)
    planned = 0
    written = 0
    skipped = 0

    db = SessionLocal()
    try:
        for news in news_rows:
            status = normalize_status(news.review_status)
            name = f"news_{news.news_id:06d}.md"
            if status is None or name in news_existing:
                skipped += 1
                continue
            date_dir = (
                news.publish_date.date().isoformat()
                if news.publish_date
                else news.create_time.date().isoformat()
            )
            target = news_vault / STATUS_DIR[status] / date_dir / name
            planned += 1
            print(f"[{'WRITE' if args.apply else 'DRY-RUN'}] {target}")
            if args.apply:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(render_news_card(db, news), encoding="utf-8")
                written += 1

        for job in job_rows:
            status = normalize_status(job.parse_status)
            name = f"job_{job.recruitment_id:06d}.md"
            if status is None or name in job_existing:
                skipped += 1
                continue
            target = job_vault / STATUS_DIR[status] / name
            planned += 1
            print(f"[{'WRITE' if args.apply else 'DRY-RUN'}] {target}")
            if args.apply:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(render_job_card(job), encoding="utf-8")
                written += 1
    finally:
        db.close()

    print(
        {
            "apply": args.apply,
            "planned": planned,
            "written": written,
            "skipped": skipped,
        }
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
