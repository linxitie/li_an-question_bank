"""告警 → 阻断动作的策略层（P5，2026-12-02）。

设计原则（与 v4.0 §7.6 的可逆执行骨架对齐）：

1. **只有"高置信 + 可定位主体"的规则才准转动作**。DET-012（新 IP/深夜登录）
   是弱信号，误封代价高（出差、手机切网），策略层明确不动作，只留告警。
2. **动作幅度与证据强度挂钩**：先限流、再短期封禁；超过阈值才升级。
   任何情况下 force_logout 都要人工批准。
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
ELIGIBLE_SEVERITIES = ("critical", "high")

# 规则 → 动作模板。None 表示"明确不动作"（弱信号或无法定位主体）。
POLICY: dict[str, dict | None] = {
    # 撞库：先限流登录接口；≥120 次才短期封 IP。登录是最容易被 NAT 共享的入口，
    # 直接封 IP 会误伤整栋楼，因此阈值设得比告警阈值高 4 倍。
    "DET-2026-001": {
        "action_type": "rate_limit", "target_kind": "ip",
        "scope": "/api/v1/auth/login", "limit": 30, "window_s": 60,
        "duration_s": 900,
        "escalate": {"hits": 120, "action_type": "block_ip", "duration_s": 900},
    },
    # 单账号批量拉题：只限该账号的题目接口，不动 IP（可能是共享出口）。
    "DET-2026-003": {
        "action_type": "rate_limit", "target_kind": "user",
        "scope": "/api/v1/questions", "limit": 300, "window_s": 600,
        "duration_s": 1800,
    },
    # 403/404 越权探测：默认限流；占比与总量都高才封禁 30 分钟。
    "DET-2026-007": {
        "action_type": "rate_limit", "target_kind": "ip",
        "scope": "/api", "limit": 60, "window_s": 60,
        "duration_s": 900,
        "escalate": {"ratio": 0.6, "total": 60, "action_type": "block_ip", "duration_s": 1800},
    },
    # 弱信号 / 无主体 / 系统级：明确不动作。
    "DET-2026-012": None,
    "DET-2026-011": None,
    "DET-2026-009": None,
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
    if str(alert.get("severity") or "").lower() not in ELIGIBLE_SEVERITIES:
        return None
    subject = _subject(alert).strip()
    if not subject or subject == "system" or subject == "unknown":
        return None
    detail = _parse_detail(alert.get("detail"))
    hits = int(detail.get("hits") or 0)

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
        "detail": {"hits": hits, "window_min": detail.get("window_min")},
    }
    esc = template.get("escalate")
    if esc:
        escalate = False
        if "hits" in esc and hits >= int(esc["hits"]):
            escalate = True
        if "ratio" in esc:
            total = int(detail.get("total") or 0)
            ratio = (hits / total) if total else 0.0
            escalate = escalate or (total >= int(esc["total"]) and ratio >= float(esc["ratio"]))
        if escalate:
            spec.update({"action_type": esc["action_type"], "duration_s": esc["duration_s"],
                         "scope": "/api", "limit": None, "window_s": None})
            spec["detail"]["escalated"] = True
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
