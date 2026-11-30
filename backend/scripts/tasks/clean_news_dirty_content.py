#!/usr/bin/env python3
"""清洗新闻库中遗留的 HTML 标签与 [[IMG:n]] 占位符。

默认 dry-run；--apply 才写数据库。
"""

from __future__ import annotations

import argparse
import re

from bs4 import BeautifulSoup
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models.models import NewsArticle, NewsImage
from app.services.news_collector import _clean_title

IMG_RE = re.compile(r"\[\[IMG:(\d+)\]\]")


def clean_content(content: str, image_paths: dict[int, str]) -> str:
    text = content or ""
    if "<" in text:
        text = BeautifulSoup(text, "html.parser").get_text("\n", strip=True)

    def replace(match: re.Match) -> str:
        path = image_paths.get(int(match.group(1)))
        if not path:
            return ""
        return f"\n\n![新闻图片](/{path.lstrip('/')})\n\n"

    text = IMG_RE.sub(replace, text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def clean_summary(value: str | None) -> str | None:
    if not value:
        return value
    if "<" not in value and "[[IMG:" not in value:
        return value
    text = BeautifulSoup(value, "html.parser").get_text(" ", strip=True) if "<" in value else value
    return IMG_RE.sub("", text).strip()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    db: Session = SessionLocal()
    changed = 0
    errors = 0
    statuses: dict[str, int] = {}
    try:
        for news in db.query(NewsArticle).order_by(NewsArticle.news_id).all():
            images = {
                img.image_order: img.image_path
                for img in db.query(NewsImage)
                .filter(NewsImage.news_id == news.news_id)
                .order_by(NewsImage.image_order)
                .all()
            }
            title = _clean_title(news.title or "")
            content = clean_content(news.content or "", images)
            summary = clean_summary(news.summary)
            ai_summary = clean_summary(news.ai_summary)
            if (
                title == (news.title or "")
                and content == (news.content or "")
                and summary == news.summary
                and ai_summary == news.ai_summary
            ):
                continue
            status = news.review_status or "unknown"
            statuses[status] = statuses.get(status, 0) + 1
            changed += 1
            problems = []
            if "<br" in (news.title or "").lower():
                problems.append("title_br")
            if "<br" in (news.content or "").lower():
                problems.append("content_br")
            if "[[IMG:" in (news.content or ""):
                problems.append("content_img")
            print(
                f"[{'FIX' if args.apply else 'DRY-RUN'}] news_id={news.news_id} "
                f"status={status} problems={','.join(problems) or 'other'}"
            )
            if args.apply:
                news.title = title
                news.content = content
                news.summary = summary
                news.ai_summary = ai_summary
        if args.apply:
            db.commit()
    except Exception:
        db.rollback()
        errors += 1
        raise
    finally:
        db.close()
    print({"apply": args.apply, "changed": changed, "errors": errors, "statuses": statuses})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
