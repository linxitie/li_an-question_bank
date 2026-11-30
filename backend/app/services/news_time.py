"""新闻发布时间的安全解析与未来时间防线。"""

from __future__ import annotations

import logging
from datetime import date, datetime

logger = logging.getLogger(__name__)


def as_datetime(value: datetime | date | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())
    return None


def safe_publish_datetime(
    value: datetime | date | None,
    *,
    now: datetime | None = None,
    label: str = "",
) -> datetime:
    """未来发布时间一律回退到当前爬虫时间，绝不直接入库。"""
    current = now or datetime.now()
    candidate = as_datetime(value)
    if candidate is None:
        return current
    if candidate > current:
        logger.warning(
            "新闻发布时间在未来，已回退当前时间: %s value=%s now=%s",
            label or "-",
            candidate.isoformat(),
            current.isoformat(),
        )
        return current
    return candidate
