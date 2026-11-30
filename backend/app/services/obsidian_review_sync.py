"""管理员端审核 → Obsidian 状态目录同步。

只做 best-effort：审核数据库成功后再移动卡片；Obsidian 失败不能回滚审核。
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from ..core.config import settings

logger = logging.getLogger(__name__)

_STATUS_RE = re.compile(r"^status:\s*.*$", re.M)
_NEWS_DIR = {"published": "02-已发布", "rejected": "03-已拒绝"}
_QUOTE_DIR = {"published": "02-已发布", "rejected": "03-已拒绝"}
_JOB_DIR = {"published": "02-已发布", "rejected": "03-已拒绝"}


def _rewrite_status(path: Path, status: str) -> None:
    text = path.read_text(encoding="utf-8")
    if _STATUS_RE.search(text):
        text = _STATUS_RE.sub(f"status: {status}", text, count=1)
    else:
        # 卡片按当前规范都有 frontmatter；缺 frontmatter 时不强行插入。
        logger.warning("obsidian review sync: no status field %s", path)
    path.write_text(text, encoding="utf-8")


def _move_reviewed(
    vault: Path,
    pending_name: str,
    status: str,
    target_dirs: dict[str, str],
) -> Path | None:
    pending = vault / "01-待审核"
    if not pending.is_dir():
        return None
    matches = list(pending.rglob(pending_name))
    if not matches:
        logger.info("obsidian review sync: pending card not found %s/%s", vault, pending_name)
        return None
    source = matches[0]
    target_dir = vault / target_dirs[status] / source.relative_to(pending).parent
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / source.name
    if target.exists():
        target.unlink()
    source.replace(target)
    _rewrite_status(target, status)
    return target


def sync_news_review(news_id: int, status: str, vault: Path | None = None) -> Path | None:
    if status not in _NEWS_DIR:
        return None
    try:
        return _move_reviewed(
            Path(vault or settings.VAULT_PATH_NEWS),
            f"news_{news_id:06d}.md",
            status,
            _NEWS_DIR,
        )
    except Exception:
        logger.exception("obsidian review sync failed: news=%s status=%s", news_id, status)
        return None


def sync_quote_review(quote_id: int, status: str, quote_uid: str | None = None, vault: Path | None = None) -> Path | None:
    if status not in _QUOTE_DIR:
        return None
    try:
        uid = quote_uid or f"q_{quote_id:06d}"
        return _move_reviewed(
            Path(vault or settings.VAULT_PATH_QUOTE),
            f"{uid}.md",
            status,
            _QUOTE_DIR,
        )
    except Exception:
        logger.exception("obsidian review sync failed: quote=%s status=%s", quote_id, status)
        return None


def sync_job_review(job_id: int, status: str, vault: Path | None = None) -> Path | None:
    if status not in _JOB_DIR:
        return None
    try:
        return _move_reviewed(
            Path(vault or settings.VAULT_PATH_JOB),
            f"job_{job_id:06d}.md",
            status,
            _JOB_DIR,
        )
    except Exception:
        logger.exception("obsidian review sync failed: job=%s status=%s", job_id, status)
        return None
