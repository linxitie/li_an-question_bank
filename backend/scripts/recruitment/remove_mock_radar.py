#!/usr/bin/env python3
"""清理警考雷达的 Mock 岗位数据（默认 dry-run）。"""

from __future__ import annotations

import argparse

from app.core.database import SessionLocal
from app.models.models import PolicePost

MOCK_SOURCE = "mock_radar_2.0"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    db = SessionLocal()
    try:
        rows = db.query(PolicePost).filter(PolicePost.source == MOCK_SOURCE).all()
        print({"apply": args.apply, "mock_rows": len(rows), "ids": [row.post_id for row in rows]})
        if args.apply and rows:
            for row in rows:
                db.delete(row)
            db.commit()
            print({"deleted": len(rows)})
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
