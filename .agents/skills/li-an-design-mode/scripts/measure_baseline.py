#!/usr/bin/env python3
"""复测砺安题库基线，输出 JSON（只读，不写文件）。

用法：
  python .agents/skills/li-an-design-mode/scripts/measure_baseline.py

输出用于模块设计包 §3 的“现状实测”，避免每次手工数一遍。
"""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parents[4]


def safe_read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def count_pages() -> dict:
    pages = sorted((ROOT / ".vtj/vue").glob("*.vue"))
    names = [p.stem for p in pages]
    return {
        "total": len(names),
        "pc": sum(1 for n in names if not n.startswith(("mobile_", "tablet_"))),
        "mobile": sum(1 for n in names if n.startswith("mobile_")),
        "tablet": sum(1 for n in names if n.startswith("tablet_")),
    }


def api_surface() -> dict:
    path = ROOT / "backend/data/refactor_baseline/api_surface.json"
    try:
        data = json.loads(safe_read(path) or "{}")
    except json.JSONDecodeError:
        return {"endpoints": 0, "prefixes": [], "error": "api_surface.json 无法解析"}
    endpoints = 0
    prefixes = set()
    for meta in data.values():
        if not isinstance(meta, dict):
            continue
        endpoints += int(meta.get("endpoint_count") or len(meta.get("endpoints") or []))
        if meta.get("prefix"):
            prefixes.add(meta["prefix"])
    return {"endpoints": endpoints, "prefixes": sorted(prefixes)}


def count_lines(path: Path) -> int:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            return sum(1 for _ in fh)
    except OSError:
        return 0


def dir_stats(rel: str) -> dict:
    base = ROOT / rel
    total = 0
    files = 0
    for root, _dirs, names in os.walk(base):
        for name in names:
            try:
                total += (Path(root) / name).stat().st_size
                files += 1
            except OSError:
                continue
    return {"files": files, "mb": round(total / 1048576, 1)}


def main() -> int:
    models = ROOT / "backend/app/models/models.py"
    gates_dir = ROOT / "backend/scripts/gates"
    gates = sorted(p.stem for p in gates_dir.glob("*.py") if p.stem != "__init__")
    skills = [p for p in (ROOT / ".agents/skills").iterdir() if (p / "SKILL.md").is_file()] if (ROOT / ".agents/skills").is_dir() else []
    prefix = safe_read(ROOT / "backend/app/main.py")
    router = safe_read(ROOT / "src/router/index.ts")

    db = ROOT / "backend/data/question_bank.db"
    wal = ROOT / "backend/data/question_bank.db-wal"
    db_mb = round((db.stat().st_size if db.exists() else 0) / 1048576, 1)
    wal_mb = round((wal.stat().st_size if wal.exists() else 0) / 1048576, 1)

    result = {
        "measured_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "root": str(ROOT),
        "pages": count_pages(),
        "router_vtj_imports": len(re.findall(r"\$vtj/vue/", router)),
        "include_router": len(re.findall(r"include_router", prefix)),
        "api_surface": api_surface(),
        "models": {
            "classes": len(re.findall(r"^class\s+\w+\(", safe_read(models), re.MULTILINE)),
            "lines": count_lines(models),
        },
        "api_v1_modules": len(list((ROOT / "backend/app/api/v1").rglob("*.py"))),
        "services": len(list((ROOT / "backend/app/services").glob("*.py"))),
        "tests": len(list((ROOT / "backend/tests").rglob("test_*.py"))),
        "gates": gates,
        "skills": len(skills),
        "sqlite": {"db_mb": db_mb, "wal_mb": wal_mb},
        "assets": {
            "corpus": dir_stats("题库"),
            "static": dir_stats("backend/app/static"),
        },
    }
    json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
