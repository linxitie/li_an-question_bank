"""新闻 Vault → DB 导回（人工在 Obsidian/GitHub 编辑的 md 卡片回写 news_article）。

设计约束（见 新闻与招考导回DB_任务规格_v1.md）：
- 文件名 news_{id:06d}.md 直接编码主键，不猜 id。
- 只回写"人工可编辑"字段；状态字段 review_status/status 由审核 API 独家产出，禁止覆盖。
- 新闻卡片正文是 clean_article_text(DB 原文) 的清洗版：仅当卡片正文 != DB 原文清洗结果时才视为人工改动并回写。
- report 结构对齐 vault_import_service.import_vault（scanned/inserted/updated/errors/items）。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from ..models.models import NewsArticle
from .news_collector import clean_article_text
from scripts.content_hub.preview_vault import parse_frontmatter

_ID_RE = re.compile(r"^news_(\d{6})\.md$")
_FM_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.S)
_STATE_DIRS = ("01-待审核", "02-已发布", "03-已拒绝", "04-归档")
_TITLE_RE = re.compile(r"^#\s+(.+?)\s*$", re.M)
_BODY_RE = re.compile(r"^##\s+正文\s*\n(.*?)(?=^##\s|\Z)", re.M | re.S)

# 格式投影归一化：卡片是 DB 正文的旧格式快照，直接文本比对会把投影差异
# 误判为人工编辑。取证（2026-12-13）确认 121 条正文差异全部来自这里。
_IMG_INLINE_RE = re.compile(r"\[\[IMG:\d+\]\]")           # 采集器内联图片标记
_MD_IMG_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")          # 导出服务归一后的 Markdown 图片
_BR_RE = re.compile(r"<br\s*/?>", re.I)                   # HTML 换行


def _norm(text: Any) -> str:
    """剥离图片标记 / HTML 换行 / 所有空白后再比对。

    采集器写 [[IMG:n]]，导出服务 clean_article_text() 转成 ![图片]()；
    标题里 <br/> 与全角/半角空白也会制造伪差异。归一化后仍不同，才算
    真正的人工编辑，避免把旧投影写回 DB 覆盖采集器干净正文。
    """
    value = _IMG_INLINE_RE.sub("", str(text or ""))
    value = _MD_IMG_RE.sub("", value)
    value = _BR_RE.sub("", value)
    return re.sub(r"\s+", "", value)


def _extract(text: str) -> dict[str, Any]:
    """从卡片提取 frontmatter + 标题 + 正文段。"""
    match = _FM_RE.match(text)
    if not match:
        return {}
    fields = parse_frontmatter(match.group(1))
    rest = text[match.end():]
    title_match = _TITLE_RE.search(rest)
    body_match = _BODY_RE.search(rest)
    return {
        "fields": fields,
        "title": title_match.group(1).strip() if title_match else "",
        "body": body_match.group(1).strip() if body_match else "",
    }


def _status_str(value: Any) -> str:
    """parse_frontmatter 把空值解析成 []，统一成字符串。"""
    if isinstance(value, list):
        return "" if not value else str(value[0])
    return str(value or "")


def import_news(
    db: Session,
    vault: Path,
    *,
    apply: bool = False,
) -> dict[str, Any]:
    """扫描新闻 vault 所有状态目录，把卡片差异回写 DB。

    Args:
        db: 数据库会话（函数内 commit，调用方负责关闭）。
        vault: 新闻 vault 根目录（settings.VAULT_PATH_NEWS）。
        apply: False 时只报告 would_update，不写库。

    Returns:
        report: {ok, apply, library, scanned, inserted, updated, unchanged,
                 skipped_id, errors, items}
    """
    root = Path(vault)
    report: dict[str, Any] = {
        "ok": True,
        "apply": apply,
        "library": str(root),
        "scanned": 0,
        "inserted": 0,
        "updated": 0,
        "unchanged": 0,
        "would_update": 0,
        "skipped_id": 0,
        "errors": [],
        "items": [],
    }
    if not root.is_dir():
        report.update(ok=False, error="vault_not_found")
        return report

    # 只扫描五状态目录，避免把 00-收件箱/99-系统 等辅助目录里的 md 当成卡片。
    files: list[Path] = []
    for state in _STATE_DIRS:
        state_dir = root / state
        if state_dir.is_dir():
            files.extend(state_dir.rglob("news_*.md"))

    for path in sorted(files):
        match = _ID_RE.match(path.name)
        if not match:
            report["skipped_id"] += 1
            report["errors"].append(f"{path.name}: invalid filename")
            continue
        news_id = int(match.group(1))

        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            parsed = _extract(text)
            if not parsed:
                report["errors"].append(f"{path.name}: invalid frontmatter")
                continue
            article = db.query(NewsArticle).filter(NewsArticle.news_id == news_id).first()
            if not article:
                # 卡片存在但 DB 无记录：不插入新闻（新闻由采集器独家入库），记 warning。
                report["errors"].append(f"{path.name}: news_id={news_id} not in DB")
                continue

            report["scanned"] += 1
            fields = parsed["fields"]
            title = parsed["title"]
            category = _status_str(fields.get("category"))
            card_body = parsed["body"]

            # 正文比对（幂等 + 格式投影免疫）：
            # 1) DB content 已是卡片正文（上次导回写入）→ 无改动；
            # 2) DB 原文 clean 后 == 卡片正文（系统导出快照未变）→ 无改动；
            # 3) 归一化后相等（仅图片标记 / <br/> / 空白投影差异）→ 无改动；
            # 否则视为人工编辑，回写卡片正文。
            db_content = (article.content or "").strip()
            cleaned_db = clean_article_text(article.title, article.content or "").strip()
            n_card = _norm(card_body)
            body_changed = (
                bool(card_body)
                and db_content != card_body
                and cleaned_db != card_body
                and n_card != _norm(db_content)
                and n_card != _norm(cleaned_db)
            )
            # 标题同理：先剥离 <br/> / 空白投影再比，避免把格式伪差异写回。
            title_changed = bool(title) and article.title != title and _norm(title) != _norm(article.title)
            category_changed = bool(category) and (article.category or "") != category

            changes: dict[str, Any] = {}
            if title_changed:
                changes["title"] = title
            if category_changed:
                changes["category"] = category
            if body_changed:
                changes["content"] = card_body

            if not changes:
                report["unchanged"] += 1
                continue

            action = "updated" if apply else "would_update"
            if apply:
                for key, value in changes.items():
                    setattr(article, key, value)
                report["updated"] += 1
            else:
                report["would_update"] += 1
            report["items"].append(
                {
                    "file": str(path.relative_to(root)),
                    "news_id": news_id,
                    "action": action,
                    "fields": sorted(changes),
                }
            )
        except Exception as exc:  # noqa: BLE001 - 单卡失败不影响其他卡片
            report["errors"].append(f"{path.name}: {str(exc)[:200]}")

    if apply and report["updated"]:
        db.commit()
    return report


def summarize(report: dict[str, Any]) -> dict[str, Any]:
    """转换成 vault_sync 统一的精简 report 结构。"""
    return {
        "ok": bool(report.get("ok")),
        "scanned": report.get("scanned", 0),
        "inserted": report.get("inserted", 0),
        "updated": report.get("updated", 0),
        "would_update": report.get("would_update", 0),
        "error": "; ".join(report.get("errors", [])[:3]) if report.get("errors") else "",
    }
