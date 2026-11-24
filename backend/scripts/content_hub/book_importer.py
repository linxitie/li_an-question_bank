#!/usr/bin/env python3
"""经典名著电子书拆分入库。

用法（在 backend 目录运行）：
    python -m scripts.content_hub.book_importer --input data/classics
    python -m scripts.content_hub.book_importer --input data/classics --apply --limit 20

默认 dry-run；--apply 才写入 essay_quote，全部进入 pending 审核池。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Callable

from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models.models import EssayQuote
from app.services.quote_enrich_service import enrich_quote

CATEGORY = "经典名著"
MIN_CHARS = 8
MAX_CHARS = 500
_SPLIT_RE = re.compile(r"(?<=[。！？!?；;])\s*|\r?\n+")
_HEADING_RE = re.compile(r"^#{1,6}\s*")
_NOISE_RE = re.compile(r"^(?:第[一二三四五六七八九十百千\d]+[章节篇]|卷[一二三四五六七八九十百千\d]+)")
_URL_RE = re.compile(r"(?:https?://|www\.|!\[|\]\(|<!--)")


def normalized_hash(content: str) -> str:
    normalized = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", content or "").lower()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _is_meaningful(value: str) -> bool:
    if _URL_RE.search(value):
        return False
    if len(re.findall(r"[\u4e00-\u9fff]", value)) < 4:
        return False
    if re.fullmatch(r"[\W_]+", value):
        return False
    if re.fullmatch(r"(.)\1{3,}", value):
        return False
    return True


def read_book(path: Path) -> str:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if path.suffix.lower() == ".md":
        text = re.sub(r"\A---\r?\n.*?\r?\n---\r?\n?", "", text, flags=re.S)
    return text


def split_sentences(text: str) -> list[str]:
    sentences: list[str] = []
    for raw in _SPLIT_RE.split(text or ""):
        value = _HEADING_RE.sub("", raw.strip())
        value = re.sub(r"[ \t\u3000]+", " ", value).strip()
        if not value or _NOISE_RE.match(value):
            continue
        visible_chars = len(re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", value))
        if visible_chars < MIN_CHARS:
            continue
        if not _is_meaningful(value):
            continue
        if len(value) > MAX_CHARS:
            value = value[:MAX_CHARS].rstrip()
        sentences.append(value)
    return sentences


def stable_uid(relative: str, sentence: str) -> str:
    digest = hashlib.sha256(f"{relative}\n{sentence}".encode("utf-8")).hexdigest()[:24]
    return f"book_{digest}"


def iter_books(root: Path):
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.suffix.lower() in (".txt", ".md"):
            yield path


def import_books(
    db: Session,
    input_dir: Path,
    *,
    apply: bool = False,
    limit: int | None = None,
    client: Callable[[str], str] | None = None,
) -> dict:
    if not input_dir.is_dir():
        return {"ok": False, "error": "input_not_found", "input": str(input_dir)}
    report = {
        "ok": True,
        "input": str(input_dir),
        "apply": apply,
        "files": 0,
        "sentences": 0,
        "llm_processed": 0,
        "would_insert": 0,
        "inserted": 0,
        "duplicates": 0,
        "skipped": 0,
        "errors": [],
        "samples": [],
    }
    seen_hashes: set[str] = set()
    remaining = None if limit is None else max(1, limit)

    for path in iter_books(input_dir):
        if remaining is not None and remaining <= 0:
            break
        report["files"] += 1
        relative = str(path.relative_to(input_dir)).replace("\\", "/")
        for sentence in split_sentences(read_book(path)):
            if remaining is not None and remaining <= 0:
                break
            report["sentences"] += 1
            digest = normalized_hash(sentence)
            if digest in seen_hashes or db.query(EssayQuote).filter(
                EssayQuote.normalized_hash == digest
            ).first():
                report["duplicates"] += 1
                continue
            seen_hashes.add(digest)
            uid = stable_uid(relative, sentence)
            if db.query(EssayQuote).filter(EssayQuote.quote_uid == uid).first():
                report["duplicates"] += 1
                continue
            try:
                enriched = enrich_quote(sentence, path.stem, client=client)
            except Exception as exc:
                report["errors"].append(f"{path.name}: {sentence[:30]}: {exc}")
                continue
            report["llm_processed"] += 1
            report["would_insert"] += 1
            if len(report["samples"]) < 5:
                report["samples"].append(
                    {
                        "source": relative,
                        "content": sentence,
                        "translation": enriched["translation"],
                        "explanation": enriched["explanation"],
                        "exam_points": enriched["exam_points"],
                    }
                )
            if apply:
                db.add(
                    EssayQuote(
                        quote_uid=uid,
                        content=sentence,
                        source=path.stem,
                        category=CATEGORY,
                        normalized_hash=digest,
                        translation=enriched["translation"],
                        explanation=enriched["explanation"],
                        exam_points=json.dumps(
                            enriched["exam_points"], ensure_ascii=False
                        ),
                        review_status="pending",
                        status=0,
                    )
                )
                report["inserted"] += 1
            if remaining is not None:
                remaining -= 1
    if apply and report["inserted"]:
        db.commit()
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="经典名著拆分入库")
    parser.add_argument("--input", default="data/classics", help="电子书目录（txt/md）")
    parser.add_argument("--apply", action="store_true", help="真正写入数据库")
    parser.add_argument("--limit", type=int, default=None, help="最多写入条数")
    args = parser.parse_args()
    db = SessionLocal()
    try:
        report = import_books(
            db,
            Path(args.input),
            apply=bool(args.apply),
            limit=args.limit,
        )
    finally:
        db.close()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
