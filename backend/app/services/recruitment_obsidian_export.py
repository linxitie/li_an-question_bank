"""招考信息 → 独立 Obsidian Vault 的待审卡片导出。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from ..models.models import RecruitmentInfo
from .obsidian_export import _safe_path


def _uid(job: RecruitmentInfo) -> str:
    return f"job_{job.recruitment_id:06d}"


def _card(job: RecruitmentInfo) -> str:
    return "\n".join(
        [
            "---",
            f"recruitment_id: {job.recruitment_id}",
            f"uid: {_uid(job)}",
            "type: job",
            f"status: {job.parse_status or 'pending'}",
            f"source: {job.source_name or job.organization or ''}",
            f"category: {job.category or ''}",
            f"region: {job.region or ''}",
            f"publish_date: {job.publish_date or ''}",
            f"deadline: {job.registration_end or job.deadline or ''}",
            f"source_url: {job.url or ''}",
            "---",
            "",
            f"# {job.title}",
            "",
            f"- 发布单位：{job.organization or ''}",
            f"- 地区：{job.region or ''}",
            f"- 报名截止：{job.registration_end or job.deadline or ''}",
            f"- 原文：[{job.url or ''}]({job.url or ''})",
            "",
            "## 正文",
            "",
            job.content or "",
            "",
            "## 审核",
            "",
            "- [ ] 通过",
            "- [ ] 拒绝",
            "",
            "- 备注：",
            "",
        ]
    )


def export_jobs(db: Session, vault: Path, dry_run: bool = False) -> dict[str, Any]:
    vault = Path(vault).expanduser()
    if not vault.exists() or not vault.is_dir():
        return {"ok": False, "error": "vault_not_found", "vault": str(vault)}

    jobs = (
        db.query(RecruitmentInfo)
        .filter(RecruitmentInfo.parse_status == "pending")
        .order_by(RecruitmentInfo.recruitment_id)
        .all()
    )
    written = 0
    skipped = 0
    for job in jobs:
        target = _safe_path(vault, "01-待审核", f"{_uid(job)}.md")
        if target.exists():
            skipped += 1
            continue
        written += 1
        if dry_run:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(_card(job), encoding="utf-8")

    if not dry_run:
        index = _safe_path(vault, "01-待审核", "index.md")
        index.parent.mkdir(parents=True, exist_ok=True)
        index.write_text(
            "# 招考信息 · 待审核\n\n"
            f"> 更新时间：{datetime.now():%Y-%m-%d %H:%M:%S}；待审 {len(jobs)} 条。\n\n"
            + "\n".join(f"- [[{_uid(job)}|{job.title}]]" for job in jobs)
            + "\n",
            encoding="utf-8",
        )

    return {
        "ok": True,
        "vault": str(vault.resolve()),
        "candidates": len(jobs),
        "written": written,
        "skipped": skipped,
        "dry_run": dry_run,
    }
