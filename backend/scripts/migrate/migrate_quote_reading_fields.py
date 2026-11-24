#!/usr/bin/env python3
"""为 essay_quote 增加古籍加工字段（幂等，默认 dry-run）。"""

from __future__ import annotations

import argparse

from sqlalchemy import inspect, text

from app.core.database import engine

COLUMNS = {
    "translation": "TEXT",
    "explanation": "TEXT",
    "exam_points": "TEXT",
}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    existing = {col["name"] for col in inspect(engine).get_columns("essay_quote")}
    missing = {name: ddl for name, ddl in COLUMNS.items() if name not in existing}
    print({"apply": args.apply, "missing": list(missing)})
    if args.apply and missing:
        with engine.begin() as conn:
            for name, ddl in missing.items():
                conn.execute(text(f"ALTER TABLE essay_quote ADD COLUMN {name} {ddl}"))
        print({"added": list(missing)})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
