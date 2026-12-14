#!/usr/bin/env python3
"""回洗新闻正文首段粘连的标题重复块与发布噪音（问题 A 存量治理）。

设计约束（见 docs/superpowers/specs/新闻存量数据治理方案_v1.md §1.4）：
- 只处理命中「正文首段以标题开头」口径的记录（实测 101 条）。
- 保守回洗：仅剥首段噪音，其余段落原样保留——绝不用 clean_article_text()
  全量覆盖 DB content（那会丢图片、截断长文尾部、丢 80 段后的正文）。
- 硬护栏：回洗前后的 clean_article_text 投影必须一致，确保导回基准不变、
  导回幂等不被破坏；含 U+FFFD / 内联图片的首段直接跳过。
- 只改 content，不碰 title / review_status / status / ai_* 等字段。
- 默认 dry-run；--apply 才写库。写库前请用 sqlite3.backup() 备份（R10）。

用法：
    python -m scripts.tasks.clean_news_leading_noise           # dry-run
    python -m scripts.tasks.clean_news_leading_noise --apply   # 写库
"""
from __future__ import annotations

import argparse
import re
from collections import Counter
from typing import Any

from app.core.database import SessionLocal
from app.models.models import NewsArticle
from app.services.news_collector import clean_article_text, _strip_leading_title_noise

# 内联/独立图片标记：首段含此类的记录一律跳过，避免剥标题时误删图片。
_IMG_MARK_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)|\[\[IMG:\d+\]\]")
_FFFD = chr(0xFFFD)


def _is_echo(title: str, content: str) -> bool:
    """与审计口径一致：正文首 40 字（去空白）以标题前 20 字开头。"""
    lead = re.sub(r"\s+", "", content or "")[:40]
    key = re.sub(r"\s+", "", title or "")[:20]
    return bool(key) and len(key) >= 8 and lead.startswith(key)


def _wash_first_paragraph(title: str, content: str) -> str | None:
    """保守回洗：只替换首段，其余段落原样。返回 None 表示无需/不可回洗。"""
    paras = re.split(r"\r?\n+", content or "")
    if not paras:
        return None
    first = paras[0].strip()
    # 保护：含图片标记的整条跳过（内联图片、[[IMG:n]] 占位符）。
    if _IMG_MARK_RE.search(first):
        return None
    stripped = _strip_leading_title_noise(title or "", first)
    if stripped is None:
        return None
    if stripped == "":
        new_paras = [p.strip() for p in paras[1:] if p.strip()]
    else:
        new_paras = [stripped] + [p.strip() for p in paras[1:] if p.strip()]
    new_content = "\n\n".join(new_paras)
    return new_content if new_content != (content or "") else None


def _projection(title: str, content: str) -> str:
    return clean_article_text(title, content or "").strip()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    db = SessionLocal()
    report: dict[str, Any] = {
        "apply": args.apply, "scanned": 0, "changed": 0, "applied": 0,
        "skipped_short": 0, "skipped_img": 0, "skipped_projection": 0,
        "skipped_fffd": 0, "errors": 0, "ids": [],
    }
    try:
        for news in db.query(NewsArticle).order_by(NewsArticle.news_id).all():
            title, content = news.title or "", news.content or ""
            if not _is_echo(title, content):
                continue
            report["scanned"] += 1

            if _IMG_MARK_RE.search(content.split("\n")[0]):
                report["skipped_img"] += 1
                continue
            if _FFFD in content:
                report["skipped_fffd"] += 1
                continue

            washed = _wash_first_paragraph(title, content)
            if washed is None:
                continue
            # 护栏 1：剥后总正文须 ≥20 字且含句读，防止误删短正文。
            if len(re.sub(r"\s+", "", washed)) < 20 or not re.search(r"[。！？；：]", washed):
                report["skipped_short"] += 1
                continue
            # 护栏 2：投影必须一致——保证导回基准不变、幂等不被破坏。
            if _projection(title, washed) != _projection(title, content):
                report["skipped_projection"] += 1
                continue

            report["changed"] += 1
            report["ids"].append(news.news_id)
            if args.apply:
                news.content = washed
                report["applied"] += 1

        if args.apply and report["applied"]:
            db.commit()
    except Exception:
        db.rollback()
        report["errors"] += 1
        raise
    finally:
        db.close()

    print(f"[{('APPLY' if args.apply else 'DRY-RUN')}] {report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
