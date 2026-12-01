"""运维 CLI（P1，2026-12-01）。

为什么需要：启动期不再承担「迁移 + 校验 + 修复」的全部工作，这些动作改由
显式命令执行，启动只做「读版本 → 该跑才跑」。

用法（必须在 backend/ 目录下执行，SQLITE_PATH 相对 cwd 解析）：

    python -m app.cli fts-check       # 只读：新闻行数 vs 两张 FTS 行数，漂移退出码 1
    python -m app.cli fts-rebuild     # 显式全量重建两张 FTS（会写库）
    python -m app.cli schema-status   # 列出 schema_version 台账
    python -m app.cli migrate         # 强制重跑存量库列迁移（等价 SCHEMA_FORCE_MIGRATE=1）

回滚：NEWS_FTS_REBUILD=1 会让下次启动重建 FTS，等价于 fts-rebuild。
"""
from __future__ import annotations

import argparse
import json
import os
import sys


def _engine():
    from .core.database import engine

    return engine


def cmd_fts_check(_args: argparse.Namespace) -> int:
    from .core.news_schema import fts_health

    report = fts_health(_engine())
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("ok") else 1


def cmd_fts_rebuild(_args: argparse.Namespace) -> int:
    from .core.news_schema import fts_health, rebuild_news_fts

    engine = _engine()
    report = rebuild_news_fts(engine)
    print(json.dumps({"rebuilt": report, "after": fts_health(engine)}, ensure_ascii=False, indent=2))
    return 0


def cmd_schema_status(_args: argparse.Namespace) -> int:
    from .core.schema_version import ensure_table, list_versions

    engine = _engine()
    ensure_table(engine)
    print(json.dumps(list_versions(engine), ensure_ascii=False, indent=2))
    return 0


def cmd_migrate(args: argparse.Namespace) -> int:
    if not args.keep_going:
        os.environ["SCHEMA_FORCE_MIGRATE"] = "1"
    from .core.database import SessionLocal
    from .core.legacy_migrations import run_legacy_column_migrations
    from .core.schema_version import (
        callable_signature,
        ensure_table,
        mark_applied,
        should_run,
    )

    engine = _engine()
    ensure_table(engine)
    sig = callable_signature(run_legacy_column_migrations)
    print(f"signature={sig} force={should_run(engine, 'legacy_column_migrations', sig)}")
    run_legacy_column_migrations(engine, SessionLocal)
    mark_applied(engine, "legacy_column_migrations", sig, note="cli migrate")
    print("legacy_column_migrations: applied")
    return 0


def cmd_sec_rules(args: argparse.Namespace) -> int:
    """影子评估检测规则。默认只打印，--persist 才写 sec_alert（会写库）。"""
    from .services.security_rules import evaluate, persist

    engine = _engine()
    result = evaluate(engine, days=args.days)
    if args.persist:
        result["alerts_written"] = persist(engine, result)
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    # 有规则执行报错时返回 2，便于脚本/门禁区分"没命中"与"没跑成"
    return 2 if result.get("errors") else 0


def cmd_sec_events_stats(_args: argparse.Namespace) -> int:
    """查看采集器运行时状态 + 三张事件表行数（只读）。"""
    from sqlalchemy import text

    from .core.sec_events import stats

    engine = _engine()
    counts = {}
    with engine.connect() as conn:
        for table in ("sec_login_event", "sec_api_event", "sec_audit", "sec_alert"):
            try:
                counts[table] = conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar()
            except Exception as exc:  # noqa: BLE001
                counts[table] = f"ERR: {exc}"
    print(json.dumps({"collector": stats(), "rows": counts}, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="app.cli", description="砺安题库运维命令")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("fts-check", help="检查新闻 FTS 行数是否漂移").set_defaults(func=cmd_fts_check)
    sub.add_parser("fts-rebuild", help="全量重建新闻 FTS").set_defaults(func=cmd_fts_rebuild)
    sub.add_parser("schema-status", help="查看 schema_version 台账").set_defaults(func=cmd_schema_status)
    migrate = sub.add_parser("migrate", help="强制重跑存量库列迁移")
    migrate.add_argument(
        "--keep-going",
        action="store_true",
        help="不设置 SCHEMA_FORCE_MIGRATE，仅按签名比对（默认强制）",
    )
    migrate.set_defaults(func=cmd_migrate)

    sec_rules = sub.add_parser("sec-rules", help="影子评估检测规则（只读，可 --persist）")
    sec_rules.add_argument("--days", type=float, default=1.0, help="回溯窗口（天）")
    sec_rules.add_argument("--persist", action="store_true", help="把命中写入 sec_alert")
    sec_rules.set_defaults(func=cmd_sec_rules)

    sub.add_parser("sec-events-stats", help="查看安全事件采集状态与行数").set_defaults(
        func=cmd_sec_events_stats
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    sys.exit(main())
