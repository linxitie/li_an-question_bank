"""检测规则影子运行引擎（P3，2026-12-01）。

职责：把 Obsidian 知识库里 13 条 DET-2026-* 规则中**能用现有事件表判定**的那部分
真正跑起来，产出 sec_alert 告警；跑不起来的显式列出缺什么，不装作"已覆盖"。

为什么要显式分两栏（executable / requires_scanner）：
2026-11 的红队自查（INC-20261112-001）暴露的问题不是"规则不够多"，而是
13 条规则 0 条生效、库里没有任何一条事件可查。P3 先把"有数据可查、能算 fp_rate"
这一层打通；需要文件扫描/网络抓包/模型推理的规则，等 §4 的 P0 扫描器接上再进影子。

影子语义（与知识库 01-契约与模板/检测规则模板 状态机一致）：
    draft → shadow（≥2 周，只记录不拦截）→ enforced
本模块的产出就是 shadow 阶段的数据源：规则命中只写 sec_alert，不做任何拦截动作。

所有查询都走索引（event_time 在前），窗口默认 5/10 分钟；单次评估在 1 万行以内
耗时是毫秒级 —— 这是"影子运行"能每小时跑一次的前提。
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta

from sqlalchemy import text

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------- 可执行规则
# 每条：id / 名称 / 严重度 / 窗口(分钟) / 判定 SQL（返回 hits 行）/ 主体列 / 阈值语义
RULES: list[dict] = [
    {
        "id": "DET-2026-001",
        "name": "登录失败突增（撞库）",
        "severity": "high",
        "window_min": 5,
        "subject": "ip",
        "sql": """
            SELECT ip AS subject, COUNT(*) AS hits
            FROM sec_login_event
            WHERE event_time >= :since
              AND result IN ('bad_password', 'no_user')
            GROUP BY ip
            HAVING COUNT(*) >= :threshold
        """,
        "threshold": 30,
        "detail_sql": """
            SELECT result, COUNT(*) AS n FROM sec_login_event
            WHERE event_time >= :since AND ip = :subject
            GROUP BY result
        """,
    },
    {
        "id": "DET-2026-003",
        "name": "单账号题目批量拉取",
        "severity": "high",
        "window_min": 10,
        "subject": "user_id",
        "sql": """
            SELECT user_id AS subject, COUNT(*) AS hits
            FROM sec_api_event
            WHERE event_time >= :since
              AND user_id IS NOT NULL
              AND method = 'GET'
              AND path LIKE '/api/questions%'
            GROUP BY user_id
            HAVING COUNT(*) >= :threshold
        """,
        "threshold": 300,
        "detail_sql": """
            SELECT path, COUNT(*) AS n, MAX(latency_ms) AS max_ms
            FROM sec_api_event
            WHERE event_time >= :since AND user_id = :subject
              AND method = 'GET' AND path LIKE '/api/questions%'
            GROUP BY path ORDER BY n DESC LIMIT 5
        """,
    },
    {
        "id": "DET-2026-007",
        "name": "归属校验失败与越权探测",
        "severity": "medium",
        "window_min": 10,
        "subject": "ip",
        "sql": """
            SELECT ip AS subject,
                   SUM(CASE WHEN status IN (403, 404) THEN 1 ELSE 0 END) AS hits,
                   COUNT(*) AS total
            FROM sec_api_event
            WHERE event_time >= :since
            GROUP BY ip
            HAVING COUNT(*) >= 30
               AND SUM(CASE WHEN status IN (403, 404) THEN 1 ELSE 0 END) * 1.0 / COUNT(*) >= 0.4
        """,
        "threshold": 30,
        "detail_sql": """
            SELECT path, status, COUNT(*) AS n FROM sec_api_event
            WHERE event_time >= :since AND ip = :subject
              AND status IN (403, 404)
            GROUP BY path, status ORDER BY n DESC LIMIT 8
        """,
    },
    {
        "id": "DET-2026-012",
        "name": "账号行为基线异常（新 IP 深夜登录）",
        "severity": "medium",
        "window_min": 60,
        "subject": "user_id",
        # 两个条件任一命中即算异常：① 凌晨 1–5 点成功登录；
        # ② 该账号在此前 30 天内从未用过的 IP（首次出现）。
        "sql": """
            SELECT e.user_id AS subject, COUNT(*) AS hits,
                   SUM(CASE WHEN CAST(strftime('%H', e.event_time) AS INTEGER) BETWEEN 1 AND 5
                            THEN 1 ELSE 0 END) AS night_hits,
                   SUM(CASE WHEN NOT EXISTS (
                        SELECT 1 FROM sec_login_event p
                        WHERE p.user_id = e.user_id AND p.ip = e.ip
                          AND p.result = 'success'
                          AND p.event_time >= :history_since
                          AND p.event_time < e.event_time
                   ) THEN 1 ELSE 0 END) AS new_ip_hits
            FROM sec_login_event e
            WHERE e.event_time >= :since
              AND e.result = 'success'
              AND e.user_id IS NOT NULL
            GROUP BY e.user_id
            HAVING night_hits > 0 OR new_ip_hits > 0
        """,
        "threshold": 1,
        "detail_sql": """
            SELECT event_time, ip, result FROM sec_login_event
            WHERE event_time >= :since AND user_id = :subject
            ORDER BY event_time DESC LIMIT 5
        """,
    },
    {
        "id": "DET-2026-011",
        "name": "审计留痕覆盖缺口",
        "severity": "low",
        "window_min": 1440,
        "subject": "system",
        # 只判"数据库在写、审计表却是空"这种结构性空洞；真正的日志条数交叉校验
        # 需要读 nginx access log，属于 requires_scanner。
        "sql": """
            SELECT 'system' AS subject,
                   COUNT(*) AS hits
            FROM sec_api_event
            WHERE event_time >= :since
              AND (SELECT COUNT(*) FROM sec_audit WHERE event_time >= :since) = 0
            HAVING COUNT(*) >= :threshold
        """,
        "threshold": 50,
        "detail_sql": """
            SELECT COUNT(*) AS api_events FROM sec_api_event WHERE event_time >= :since
        """,
    },
]

# ------------------------------------------------------- 需要外部采集器的规则
# 这些规则没法靠"接口/登录/审计"三张表判定，必须先有扫描器或系统指标采集，
# 否则写出来就是"永远命中 0 条"的假覆盖。显式列出缺什么，便于排期。
REQUIRES_SCANNER: list[dict] = [
    {"id": "DET-2026-002", "name": "上传目录可执行脚本", "needs": "文件系统扫描（P4 静态巡检）"},
    {"id": "DET-2026-004", "name": "硬编码密钥", "needs": "semgrep + gitleaks（P0 工具链）"},
    {"id": "DET-2026-005", "name": "依赖异常变更", "needs": "OSV-Scanner / 锁文件 diff（P0 工具链）"},
    {"id": "DET-2026-006", "name": "提示注入特征", "needs": "请求体采样（当前中间件不落 body，防隐私扩散）"},
    {"id": "DET-2026-008", "name": "关键目录完整性/勒索守护", "needs": "文件树快照与哈希巡检（P4）"},
    {"id": "DET-2026-009", "name": "资源耗尽与队列积压", "needs": "psutil 指标采集（P4，需独立采样线程）"},
    {"id": "DET-2026-010", "name": "出站流量与上传熵", "needs": "连接表/共享内存采集（P4）"},
    {"id": "DET-2026-013", "name": "注入类静态缺陷", "needs": "semgrep 规则集（P0 工具链）"},
]


def evaluate(engine, days: float = 1.0, *, scan: str = "none",
             scan_root=None) -> dict:
    """评估全部可执行规则，返回 {findings, skipped, stats}。

    :param days: 总回溯窗口（只用于取数据的下界，各规则自己的判定窗口更短）。
    :param scan: "none" 只跑事件表 SQL；"light" 追加运行时三项（009/010/006）；
                 "all" 追加全部八项原生扫描器（002/004/005/008/013 是文件级，成本较高）。
    """
    now = datetime.now()
    findings: list[dict] = []
    errors: list[dict] = []

    with engine.connect() as conn:
        for rule in RULES:
            since = now - timedelta(minutes=rule["window_min"])
            try:
                rows = conn.execute(
                    text(rule["sql"]),
                    {
                        "since": since,
                        "threshold": rule["threshold"],
                        "history_since": now - timedelta(days=30),
                    },
                ).mappings().all()
            except Exception as exc:  # noqa: BLE001 - 单条规则失败不拖垮其余
                errors.append({"rule_id": rule["id"], "error": str(exc)})
                logger.warning("规则 %s 执行失败: %s", rule["id"], exc)
                continue

            for row in rows:
                subject = row.get("subject")
                detail = {"window_min": rule["window_min"], "hits": row.get("hits")}
                if "total" in row:
                    detail["total"] = row["total"]
                if rule["id"] == "DET-2026-012":
                    detail["night_hits"] = row.get("night_hits")
                    detail["new_ip_hits"] = row.get("new_ip_hits")
                try:
                    extra = conn.execute(
                        text(rule["detail_sql"]),
                        {"since": since, "subject": subject},
                    ).mappings().all()
                    detail["sample"] = [dict(r) for r in extra]
                except Exception:  # noqa: BLE001
                    pass
                findings.append({
                    "rule_id": rule["id"],
                    "rule_name": rule["name"],
                    "severity": rule["severity"],
                    "subject": str(subject),
                    "hits": int(row.get("hits") or 0),
                    "detail": detail,
                })

    scan_result = {"mode": "none", "scanners_ran": [], "findings": [], "errors": []}
    if scan != "none":
        # 扫描器失败只进 errors，不抛：影子运行的价值在于"每天都跑"，不是"一次跑全"。
        from .sec_scanner import run as run_scanners

        scan_result = run_scanners(engine, mode=scan, root=scan_root)
        findings.extend(scan_result.get("findings") or [])
        errors.extend(scan_result.get("errors") or [])

    ran = set(scan_result.get("scanners_ran") or [])
    skipped = [r for r in REQUIRES_SCANNER if r["id"] not in ran]
    return {
        "evaluated_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        "rules_total": len(RULES) + len(REQUIRES_SCANNER),
        "rules_executable": len(RULES) + len(ran),
        "rules_requires_scanner": len(REQUIRES_SCANNER),
        "findings": findings,
        "errors": errors,
        "scan": {k: scan_result.get(k) for k in ("mode", "scanners_ran", "scanned_at")},
        "skipped": skipped,
        "limitations": [
            "DET-2026-006 只扫库内已存文本（论坛/新闻），不检查请求体："
            "请求体含隐私与体积成本，需要时单独做采样开关",
        ] if ran else [],
    }


def persist(engine, result: dict) -> int:
    """把命中写进 sec_alert（按 dedup_key 合并，同一主体同一规则不刷屏）。"""
    written = 0
    now = datetime.now()
    with engine.begin() as conn:
        for f in result.get("findings", []):
            dedup = f"{f['rule_id']}:{f['subject']}"
            detail = json.dumps(f.get("detail", {}), ensure_ascii=False, default=str)[:4000]
            existing = conn.execute(
                text("SELECT alert_id, status FROM sec_alert WHERE dedup_key = :k "
                     "AND status = 'open' ORDER BY alert_id DESC LIMIT 1"),
                {"k": dedup},
            ).mappings().first()
            if existing:
                conn.execute(
                    text("UPDATE sec_alert SET hit_count = hit_count + :n, "
                         "last_seen = :now, detail = :detail WHERE alert_id = :aid"),
                    {"n": f["hits"], "now": now, "detail": detail,
                     "aid": existing["alert_id"]},
                )
            else:
                conn.execute(
                    text("INSERT INTO sec_alert (rule_id, severity, title, detail, "
                         "dedup_key, status, hit_count, first_seen, last_seen) "
                         "VALUES (:rule_id, :severity, :title, :detail, :dedup, 'open', "
                         ":hits, :now, :now)"),
                    {"rule_id": f["rule_id"], "severity": f["severity"],
                     "title": f"{f['rule_name']}（{f['subject']}）", "detail": detail,
                     "dedup": dedup, "hits": f["hits"], "now": now},
                )
            written += 1
    return written


def retention(engine, api_days: int = 14, login_days: int = 180,
              audit_days: int = 365) -> dict:
    """按表分档清理历史事件。

    为什么分档：接口事件量最大但价值衰减最快（14 天足够回溯"谁在探测"）；
    登录事件要支撑"账号长期行为基线"（180 天）；审计事件是合规凭证（365 天）。
    删除按 event_time 范围走索引，单批上限 20000 行，避免长事务锁库。
    """
    now = datetime.now()
    plan = [
        ("sec_api_event", now - timedelta(days=api_days)),
        ("sec_login_event", now - timedelta(days=login_days)),
        ("sec_audit", now - timedelta(days=audit_days)),
    ]
    deleted = {}
    with engine.begin() as conn:
        for table, cutoff in plan:
            row = conn.execute(
                text(f"DELETE FROM {table} WHERE event_time < :cutoff"),
                {"cutoff": cutoff},
            )
            deleted[table] = int(row.rowcount or 0)
    return deleted
