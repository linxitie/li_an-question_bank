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


def cmd_sec_scan(args: argparse.Namespace) -> int:
    """跑原生安全扫描器（离线，不依赖 semgrep/gitleaks）。--persist 才写 sec_alert。"""
    from .services.sec_scanner import run

    engine = _engine()
    result = run(engine, mode=args.mode)
    if args.persist:
        from .services.security_rules import persist

        result["alerts_written"] = persist(engine, result)
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 2 if result.get("errors") else 0


def cmd_sec_alerts(args: argparse.Namespace) -> int:
    """列出/确认告警（终端里也能看到，不依赖前端页面）。"""
    from sqlalchemy import text

    engine = _engine()
    if args.ack:
        with engine.begin() as conn:
            row = conn.execute(
                text("UPDATE sec_alert SET status = 'acked' WHERE alert_id = :aid "
                     "AND status != 'acked' RETURNING alert_id, status"),
                {"aid": args.ack},
            ).mappings().first()
        print(json.dumps({"acked": dict(row) if row else None}, ensure_ascii=False))
        return 0 if row else 1

    sql = "SELECT alert_id, rule_id, severity, status, hit_count, first_seen, last_seen, title " \
          "FROM sec_alert"
    params: dict = {"lim": args.limit}
    if args.status:
        sql += " WHERE status = :status"
        params["status"] = args.status
    sql += " ORDER BY (status = 'open') DESC, last_seen DESC LIMIT :lim"
    with engine.connect() as conn:
        rows = conn.execute(text(sql), params).mappings().all()
    print(json.dumps({"count": len(rows), "alerts": [dict(r) for r in rows]},
                     ensure_ascii=False, indent=2, default=str))
    return 0


def cmd_sec_enforce_status(_args: argparse.Namespace) -> int:
    """查看阻断执行器：模式、内存态、活跃动作、熔断计数（只读）。"""
    from sqlalchemy import text

    from .core import sec_enforce
    from .core.database import engine

    sec_enforce.load_active(engine, force=True)
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT status, COUNT(*) AS n FROM sec_action GROUP BY status")
        ).mappings().all()
        recent = conn.execute(
            text("SELECT action_type, target_value, rule_id, status, issued_by, "
                 "issued_at, expires_at FROM sec_action WHERE status IN ('active','pending') "
                 "ORDER BY action_id DESC LIMIT 20")
        ).mappings().all()
    print(json.dumps({
        "runtime": sec_enforce.stats(),
        "by_status": {r["status"]: r["n"] for r in rows},
        "recent_auto_blocks_10min": sec_enforce.recent_auto_blocks(engine),
        "open_actions": [dict(r) for r in recent],
    }, ensure_ascii=False, indent=2, default=str))
    return 0


def cmd_sec_actions(args: argparse.Namespace) -> int:
    """列出/生成/批准/撤销阻断动作。"""
    from sqlalchemy import text

    from .core import sec_enforce
    from .core.database import engine

    if args.action == "list":
        sql = ("SELECT action_id, action_type, target_value, rule_id, severity, status, "
               "mode_source, issued_by, issued_at, expires_at, reverted_at FROM sec_action")
        params: dict = {"lim": args.limit}
        if args.status:
            sql += " WHERE status = :status"
            params["status"] = args.status
        sql += " ORDER BY action_id DESC LIMIT :lim"
        with engine.connect() as conn:
            rows = conn.execute(text(sql), params).mappings().all()
        print(json.dumps({"count": len(rows), "actions": [dict(r) for r in rows]},
                         ensure_ascii=False, indent=2, default=str))
        return 0

    if args.action == "propose":
        from .services.sec_policy import propose_from_alerts

        print(json.dumps(propose_from_alerts(engine), ensure_ascii=False, indent=2, default=str))
        return 0

    if args.action == "approve":
        try:
            out = sec_enforce.approve_action(engine, args.id, actor="cli")
        except ValueError as exc:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False))
            return 1
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    if args.action == "revert":
        try:
            out = sec_enforce.revert_action(engine, args.id, reason=args.reason or "cli revert",
                                            actor="cli", token=args.token)
        except ValueError as exc:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False))
            return 1
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    if args.action == "block":
        spec = {
            "action_type": "block_ip", "target_kind": "ip", "target_value": args.target,
            "rule_id": "manual", "severity": "high",
            "duration_s": max(60, min(int(args.minutes) * 60, 60 * 60)),
            "detail": {"reason": args.reason or "manual block", "by": "cli"},
        }
        try:
            out = sec_enforce.apply_action(engine, spec, actor="cli", status="active")
        except ValueError as exc:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False))
            return 1
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    print(json.dumps({"error": f"未知操作: {args.action}"}, ensure_ascii=False))
    return 1


def cmd_review_backfill(args: argparse.Namespace) -> int:
    """按 review_rules 重算复核原因。默认只读，--apply 才写库。

    为什么需要：存量 115 行只有 need_review=1，没有原因；教师无法判断
    该修什么。此命令把历史布尔升级为可解释原因，并输出分布供先看后写。
    """
    from collections import Counter

    from .core.database import SessionLocal
    from .models.models import QuestionBank, QuestionGroup
    from .services import review_rules

    db = SessionLocal()
    try:
        query = db.query(QuestionBank)
        if not args.all:
            # 默认只回填「已被标待复核」的存量行（115 行），避免给全库 4000+
            # 题一次性写入 warn（多数是历史无解析），把教师淹没。
            query = query.filter(QuestionBank.need_review == 1)
        if args.limit:
            query = query.limit(args.limit)
        rows = query.all()
        group_ids = {q.group_id for q in rows if q.group_id}
        groups = {}
        if group_ids:
            groups = {
                g.id: g for g in db.query(QuestionGroup).filter(
                    QuestionGroup.id.in_(group_ids)).all()
            }
        codes: Counter = Counter()
        levels: Counter = Counter()
        would_flag = would_clear = 0
        flagged_before = sum(1 for q in rows if int(q.need_review or 0) == 1)
        for q in rows:
            result = review_rules.evaluate(q, group=groups.get(q.group_id))
            for r in result["reasons"]:
                codes[r["code"]] += 1
            levels[result["level"]] += 1
            if result["need_review"]:
                would_flag += 1
            elif int(q.need_review or 0) == 1:
                would_clear += 1
            if args.apply:
                review_rules.apply_to_question(q, group=groups.get(q.group_id))
        if args.apply:
            db.commit()
        print(json.dumps({
            "scanned": len(rows),
            "flagged_before": flagged_before,
            "would_flag": would_flag,
            "would_clear": would_clear,
            "levels": dict(levels),
            "reasons": dict(codes.most_common()),
            "applied": bool(args.apply),
        }, ensure_ascii=False, indent=2))
        return 0
    finally:
        db.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="app.cli", description="砺安题库运维命令")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("fts-check", help="检查新闻 FTS 行数是否漂移").set_defaults(func=cmd_fts_check)
    sub.add_parser("fts-rebuild", help="全量重建新闻 FTS").set_defaults(func=cmd_fts_rebuild)
    sub.add_parser("schema-status", help="查看 schema_version 台账").set_defaults(func=cmd_schema_status)
    review_backfill = sub.add_parser("review-backfill", help="重算待复核原因（默认只读）")
    review_backfill.add_argument("--apply", action="store_true", help="写库（默认只读）")
    review_backfill.add_argument("--all", action="store_true",
                                 help="全库重算（含 review_status 为空的行，会产生较多 warn）")
    review_backfill.add_argument("--limit", type=int, default=0, help="最多处理多少题（0=全部）")
    review_backfill.set_defaults(func=cmd_review_backfill)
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

    sec_scan = sub.add_parser("sec-scan", help="原生安全扫描器（离线，8 条规则）")
    sec_scan.add_argument("--mode", choices=["light", "all"], default="all",
                          help="light=运行时三项；all=全量八项（默认）")
    sec_scan.add_argument("--persist", action="store_true", help="把命中写入 sec_alert")
    sec_scan.set_defaults(func=cmd_sec_scan)

    sec_alerts = sub.add_parser("sec-alerts", help="列出/确认安全告警")
    sec_alerts.add_argument("--status", choices=["open", "acked", "ignored"], default=None)
    sec_alerts.add_argument("--limit", type=int, default=20)
    sec_alerts.add_argument("--ack", type=int, default=0, help="把指定 alert_id 标为已确认")
    sec_alerts.set_defaults(func=cmd_sec_alerts)

    sec_enforce = sub.add_parser("sec-enforce", help="查看阻断执行器状态（只读）")
    sec_enforce.set_defaults(func=cmd_sec_enforce_status)

    sec_actions = sub.add_parser("sec-actions", help="列出/生成/批准/撤销阻断动作")
    sec_actions.add_argument("action",
                             choices=["list", "propose", "approve", "revert", "block"])
    sec_actions.add_argument("--id", type=int, default=0, help="动作ID（approve/revert）")
    sec_actions.add_argument("--target", default="", help="IP（block）")
    sec_actions.add_argument("--minutes", type=int, default=15, help="封禁分钟数（block）")
    sec_actions.add_argument("--reason", default="", help="撤销/封禁原因")
    sec_actions.add_argument("--token", default=None, help="capability token（revert）")
    sec_actions.add_argument("--status", choices=["pending", "active", "observed",
                                                   "reverted", "expired"], default=None)
    sec_actions.add_argument("--limit", type=int, default=20)
    sec_actions.set_defaults(func=cmd_sec_actions)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    sys.exit(main())
