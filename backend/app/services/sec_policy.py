"""告警 → 阻断动作的策略层（P5，2026-12-02；P6 精准化）。

设计原则（与 v4.0 §7.6 的可逆执行骨架对齐）：

1. **只有"高置信 + 可定位主体"的规则才准转动作**。DET-012（新 IP/深夜登录）
   是弱信号，误封代价高（出差、手机切网），策略层明确不动作，只留告警。
2. **精度优先于力度**：
   - 登录撞库不再由"告警 → IP 全局限流"处理（校园 NAT 一限就是一片），
     改由 `auth.py` 调 `sec_enforce.login_retry_after` 做 **(IP, 账号) 精准闸门**，
     策略层对 DET-001 明确不动作；
   - DET-007（403/404 探测）不再默认限流，必须同时满足
     总量/占比/命中数三重门槛才直接短期封 IP；
   - DET-003 只限"该账号"的题目接口，不动 IP。
3. **熔断优先于自动化**：10 分钟内自动封了 ≥5 个不同 IP，说明更可能是
   代理池/NAT 或规则失准，此时停止自动封禁、转人工 —— 宁可漏拦，不可误伤一片。
4. **同一主体 24h 内最多 3 次**：策略层先查，apply_action 再兜底强制。
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta

from sqlalchemy import text

from ..core import sec_enforce

logger = logging.getLogger(__name__)

AUTO_BLOCK_BREAKER = 5          # 10 分钟内自动封禁不同 IP 上限
BREAKER_MINUTES = 10

# 默认只接受 high/critical；个别规则（越权探测）告警级别是 medium，
# 但用下方的三重门槛保证"够格才动作"，而不是放宽全局严重度。
DEFAULT_SEVERITIES = ("critical", "high")
SEVERITY_BY_RULE: dict[str, tuple[str, ...]] = {
    "DET-2026-007": ("medium", "critical", "high"),
}

# 规则 → 动作模板。None 表示"明确不动作"（弱信号或已由更精准的机制处理）。
POLICY: dict[str, dict | None] = {
    # 撞库：由 auth.py 的 (IP, 账号) 失败计数闸门处理，见 sec_enforce.login_retry_after。
    # 这里不再生成 IP 级动作，避免校园共享出口被一刀切。
    "DET-2026-001": None,
    # 单账号批量拉题：只限该账号的题目接口，不动 IP（可能是共享出口）。
    "DET-2026-003": {
        "action_type": "rate_limit", "target_kind": "user",
        "scope": "/api/questions", "limit": 120, "window_s": 60,
        "duration_s": 1800,
    },
    # 403/404 越权探测：必须同时达到 总量 ≥200、占比 ≥0.8、命中 ≥150，
    # 才直接封 IP 30 分钟。达不到就只留告警（宁可漏拦，不可误伤）。
    "DET-2026-007": {
        "action_type": "block_ip", "target_kind": "ip",
        "duration_s": 1800,
        "require": {"total": 200, "ratio": 0.8, "hits": 150},
    },
    # 弱信号 / 无主体 / 系统级：明确不动作。
    "DET-2026-012": None,
    "DET-2026-011": None,
    "DET-2026-009": None,
    "DET-2026-008": None,
}


def _parse_detail(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        return json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}


def _subject(alert: dict) -> str:
    key = str(alert.get("dedup_key") or "")
    if ":" in key:
        return key.split(":", 1)[1]
    return ""


def decide(alert: dict) -> dict | None:
    """把一条告警翻译成动作 spec；不动作返回 None。纯函数，便于单测。"""
    rule_id = alert.get("rule_id")
    template = POLICY.get(rule_id)
    if not template:
        return None
    allowed = SEVERITY_BY_RULE.get(rule_id, DEFAULT_SEVERITIES)
    if str(alert.get("severity") or "").lower() not in allowed:
        return None
    subject = _subject(alert).strip()
    if not subject or subject == "system" or subject == "unknown":
        return None
    detail = _parse_detail(alert.get("detail"))
    hits = int(detail.get("hits") or 0)
    total = int(detail.get("total") or 0)
    ratio = (hits / total) if total else 0.0

    # 三重门槛：任何一项不达标就不生成动作（避免"30 次 404 就封整台 NAT"）。
    require = template.get("require") or {}
    if require:
        if hits < int(require.get("hits", 0)):
            return None
        if total < int(require.get("total", 0)):
            return None
        if ratio < float(require.get("ratio", 0.0)):
            return None

    spec = {
        "action_type": template["action_type"],
        "target_kind": template["target_kind"],
        "target_value": subject,
        "rule_id": rule_id,
        "alert_id": alert.get("alert_id"),
        "severity": alert.get("severity"),
        "duration_s": template["duration_s"],
        "scope": template.get("scope"),
        "limit": template.get("limit"),
        "window_s": template.get("window_s"),
        "detail": {"hits": hits, "total": total, "ratio": round(ratio, 3),
                   "window_min": detail.get("window_min")},
    }
    return spec


def _has_live_action(conn, spec: dict) -> bool:
    row = conn.execute(
        text("SELECT 1 FROM sec_action WHERE action_type = :t AND target_value = :v "
             "AND rule_id = :r AND status IN ('active', 'pending') LIMIT 1"),
        {"t": spec["action_type"], "v": str(spec["target_value"]),
         "r": spec["rule_id"]},
    ).first()
    return row is not None


def _pause_alert(engine, *, blocked: int) -> None:
    """熔断触发时留一条告警，人为可查"为什么突然不自动封了"。"""
    key = "SEC-BREAKER:auto_block"
    now = datetime.now()
    with engine.begin() as conn:
        existing = conn.execute(
            text("SELECT alert_id FROM sec_alert WHERE dedup_key = :k AND status = 'open' "
                 "ORDER BY alert_id DESC LIMIT 1"), {"k": key},
        ).first()
        if existing:
            conn.execute(
                text("UPDATE sec_alert SET hit_count = hit_count + 1, last_seen = :t "
                     "WHERE alert_id = :aid"), {"t": now, "aid": existing[0]},
            )
        else:
            conn.execute(
                text("INSERT INTO sec_alert (rule_id, severity, title, detail, dedup_key, "
                     "status, hit_count, first_seen, last_seen) VALUES "
                     "('SEC-BREAKER', 'high', :title, :detail, :k, 'open', 1, :t, :t)"),
                {"title": f"自动封禁熔断：{BREAKER_MINUTES} 分钟内已自动封 {blocked} 个 IP，已转人工",
                 "detail": json.dumps({"blocked_ips": blocked, "window_min": BREAKER_MINUTES},
                                      ensure_ascii=False),
                 "k": key, "t": now},
            )


def propose_from_alerts(engine, *, limit: int = 100) -> dict:
    """扫描未处理的高危告警 → 生成/执行动作。由调度节拍每 60 秒调用一次。

    返回统计而不抛异常：策略失败绝不能让调度线程崩掉。
    """
    mode = sec_enforce.current_mode()
    result = {"mode": mode, "scanned": 0, "proposed": 0, "applied": 0,
              "observed": 0, "pending": 0, "skipped": 0, "paused": False, "errors": []}
    if mode == "off":
        return result

    since = datetime.now() - timedelta(hours=24)
    breaker = sec_enforce.recent_auto_blocks(engine, minutes=BREAKER_MINUTES)
    if mode == "limited" and breaker >= AUTO_BLOCK_BREAKER:
        result["paused"] = True
        _pause_alert(engine, blocked=breaker)
        logger.warning("自动封禁熔断：%s 分钟内已封 %s 个 IP，转人工", BREAKER_MINUTES, breaker)
        return result

    with engine.connect() as conn:
        alerts = conn.execute(
            text("SELECT alert_id, rule_id, severity, detail, dedup_key FROM sec_alert "
                 "WHERE status = 'open' AND last_seen >= :since AND severity IN ('critical','high') "
                 "ORDER BY last_seen DESC LIMIT :lim"),
            {"since": since, "lim": limit},
        ).mappings().all()
    result["scanned"] = len(alerts)

    for alert in alerts:
        alert = dict(alert)
        try:
            spec = decide(alert)
            if not spec:
                result["skipped"] += 1
                continue
            with engine.connect() as conn:
                if _has_live_action(conn, spec):
                    result["skipped"] += 1
                    continue
            # dry_run：只落 observed，永不执行，用来回答"开启后会封谁"。
            if mode == "dry_run":
                spec["mode_source"] = "dry_run"
                sec_enforce.apply_action(engine, spec, actor="scheduler", status="observed")
                result["observed"] += 1
                result["proposed"] += 1
                continue
            auto = (mode == "limited" and spec["action_type"] in ("rate_limit", "block_ip"))
            if auto:
                if result["applied"] >= 50:      # 单批上限，防止一次误判批量封禁
                    result["skipped"] += 1
                    continue
                spec["mode_source"] = "auto"
                sec_enforce.apply_action(engine, spec, actor="scheduler", status="active")
                result["applied"] += 1
            else:
                spec["mode_source"] = "manual"
                sec_enforce.apply_action(engine, spec, actor="scheduler", status="pending")
                result["pending"] += 1
            result["proposed"] += 1
        except ValueError as exc:
            result["skipped"] += 1
            logger.info("安全动作被上限拒绝: %s", exc)
        except Exception as exc:  # noqa: BLE001 - 单条失败不影响其余
            result["errors"].append({"alert_id": alert.get("alert_id"), "error": str(exc)})
            logger.warning("安全动作生成失败: %s", exc)
    return result
