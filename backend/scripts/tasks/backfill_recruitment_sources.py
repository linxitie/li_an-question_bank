#!/usr/bin/env python3
"""回填招考记录的来源字段。

只补 source_key/source_name/organization 空值，不改分类、审核状态或正文。
默认 dry-run；--apply 才写数据库。
"""

from __future__ import annotations

import argparse
from collections import Counter
from urllib.parse import urlparse

from app.core.database import SessionLocal
from app.models.models import RecruitmentInfo
from app.services.recruitment_sources import SOURCES

RSZK_HOSTS = {"rszk.net", "www.rszk.net"}
SOURCE_BY_HOST = {source.host: source for source in SOURCES}


def resolve_source(url: str, source_key: str | None, source_name: str | None) -> tuple[str, str]:
    host = urlparse(url or "").netloc.lower()
    if source_key and source_name:
        return source_key, source_name
    if host in RSZK_HOSTS:
        return "rszk", "人事考试网"
    source = SOURCE_BY_HOST.get(host)
    if source:
        return source.code, source.name
    return source_key or (host or ""), source_name or (host or "")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    db = SessionLocal()
    changed = 0
    errors = 0
    hosts: Counter[str] = Counter()
    try:
        for rec in db.query(RecruitmentInfo).order_by(RecruitmentInfo.recruitment_id).all():
            source_key, source_name = resolve_source(rec.url or "", rec.source_key, rec.source_name)
            organization = rec.organization or source_name
            updates = {}
            if rec.source_key != source_key:
                updates["source_key"] = source_key
            if rec.source_name != source_name:
                updates["source_name"] = source_name
            if rec.organization != organization:
                updates["organization"] = organization
            if not updates:
                continue
            changed += 1
            hosts[urlparse(rec.url or "").netloc] += 1
            print(f"[{'FIX' if args.apply else 'DRY-RUN'}] {rec.recruitment_id} {updates}")
            if args.apply:
                for key, value in updates.items():
                    setattr(rec, key, value)
        if args.apply:
            db.commit()
    except Exception:
        db.rollback()
        errors += 1
        raise
    finally:
        db.close()
    print({"apply": args.apply, "changed": changed, "errors": errors, "hosts": dict(hosts)})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
