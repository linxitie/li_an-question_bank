"""招考 Vault → DB 导回（人工在 Obsidian/GitHub 编辑的 md 卡片回写 recruitment_info）。

设计约束（见 新闻与招考导回DB_任务规格_v1.md）：
- 文件名 job_{id:06d}.md 直接编码主键，不猜 id。
- 只回写"人工可编辑"字段；parse_status/status 由审核 API 独家产出，禁止覆盖。
- 招考卡片正文是 DB content 的原样投影（无清洗），直接比对即可识别人工改动。
- report 结构对齐 vault_import_service.import_vault（scanned/inserted/updated/errors/items）。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from ..models.models import RecruitmentInfo
from scripts.content_hub.preview_vault import parse_frontmatter

_ID_RE = re.compile(r"^job_(\d{6})\.md$")
_FM_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.S)
_STATE_DIRS = ("01-待审核", "02-已发布", "03-已拒绝", "04-归档")
_TITLE_RE = re.compile(r"^#\s+(.+?)\s*$", re.M)
_SECTION_RE = re.compile(r"^##\s+(.+?)\s*\n(.*?)(?=^##\s|\Z)", re.M | re.S)
_ORG_RE = re.compile(r"^-[ \t]*发布单位[：:][ \t]*(.*?)[ \t]*$", re.M)
_REGION_RE = re.compile(r"^-[ \t]*地区[：:][ \t]*(.*?)[ \t]*$", re.M)
_IMG_INLINE_RE = re.compile(r"\[\[IMG:\d+\]\]")
_MD_IMG_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_BR_RE = re.compile(r"<br\s*/?>", re.I)


def _norm(text: Any) -> str:
    """归一化文本后比对，忽略图片标记 / <br/> / 空白的投影差异。

    取证（2026-12-13）：招考 5 条 content 差异归一化后逐字相同，来自
    乱码字节按 errors="replace" 读取的编码伪差异，非人工编辑。
    """
    value = _IMG_INLINE_RE.sub("", str(text or ""))
    value = _MD_IMG_RE.sub("", value)
    value = _BR_RE.sub("", value)
    return re.sub(r"\s+", "", value)


def _extract(text: str) -> dict[str, Any]:
    """从卡片提取 frontmatter + 标题 + 命名段落。"""
    match = _FM_RE.match(text)
    if not match:
        return {}
    fields = parse_frontmatter(match.group(1))
    rest = text[match.end():]
    title_match = _TITLE_RE.search(rest)
    sections = {m.group(1).strip(): m.group(2).strip() for m in _SECTION_RE.finditer(rest)}
    org_match = _ORG_RE.search(rest)
    region_match = _REGION_RE.search(rest)
    return {
        "fields": fields,
        "title": title_match.group(1).strip() if title_match else "",
        "sections": sections,
        "organization": org_match.group(1).strip() if org_match else "",
        "region": region_match.group(1).strip() if region_match else "",
    }


def _status_str(value: Any) -> str:
    if isinstance(value, list):
        return "" if not value else str(value[0])
    return str(value or "")


def import_jobs(
    db: Session,
    vault: Path,
    *,
    apply: bool = False,
) -> dict[str, Any]:
    """扫描招考 vault 所有状态目录，把卡片差异回写 DB。

    Args:
        db: 数据库会话（函数内 commit，调用方负责关闭）。
        vault: 招考 vault 根目录（settings.VAULT_PATH_JOB）。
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

    files: list[Path] = []
    for state in _STATE_DIRS:
        state_dir = root / state
        if state_dir.is_dir():
            files.extend(state_dir.rglob("job_*.md"))

    for path in sorted(files):
        match = _ID_RE.match(path.name)
        if not match:
            report["skipped_id"] += 1
            report["errors"].append(f"{path.name}: invalid filename")
            continue
        recruitment_id = int(match.group(1))

        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            parsed = _extract(text)
            if not parsed:
                report["errors"].append(f"{path.name}: invalid frontmatter")
                continue
            job = (
                db.query(RecruitmentInfo)
                .filter(RecruitmentInfo.recruitment_id == recruitment_id)
                .first()
            )
            if not job:
                # 卡片存在但 DB 无记录：招考由采集器独家入库，不插入，记 warning。
                report["errors"].append(f"{path.name}: recruitment_id={recruitment_id} not in DB")
                continue

            report["scanned"] += 1
            title = parsed["title"]
            fields = parsed["fields"]
            sections = parsed["sections"]
            # 正文段是 DB content 的原样投影；无 ## 正文 段时回退到 frontmatter 的整段说明。
            card_content = sections.get("正文", "")
            changes: dict[str, Any] = {}

            if title and job.title != title and _norm(title) != _norm(job.title):
                changes["title"] = title
            # 招考卡片把 organization 写在 frontmatter 的 source 字段（见导出服务 _card）。
            org = _status_str(fields.get("source")) or parsed.get("organization", "")
            region = _status_str(fields.get("region")) or parsed.get("region", "")
            for field, value in (("organization", org), ("region", region)):
                current = getattr(job, field, None) or ""
                if value and current != value and _norm(current) != _norm(value):
                    changes[field] = value
            if (
                card_content
                and (job.content or "") != card_content
                and _norm(job.content) != _norm(card_content)
            ):
                changes["content"] = card_content

            if not changes:
                report["unchanged"] += 1
                continue

            action = "updated" if apply else "would_update"
            if apply:
                for key, value in changes.items():
                    setattr(job, key, value)
                report["updated"] += 1
            else:
                report["would_update"] += 1
            report["items"].append(
                {
                    "file": str(path.relative_to(root)),
                    "recruitment_id": recruitment_id,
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
