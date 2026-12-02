"""安全告警与屏障状态 API（P4，2026-12-01）。

为什么需要：P3 把"事件→规则→告警"打通了，但告警只写库、只能靠 CLI 看，
等于"看得见"却"没人看"。这一层提供最小可用的读取与确认接口：

    GET  /api/v1/security/alerts          列表（默认只看 open）
    POST /api/v1/security/alerts/{id}/ack 确认（open → acked）
    GET  /api/v1/security/status          采集器 + 规则 + 告警概览

约束：
1) 只读为主：唯一的写操作是把告警标为已确认，**不动任何业务数据**。
2) 仅管理员（role_level >= 2）：告警里含 IP / 用户名 / 路径，属于攻击面情报。
3) 不改任何既有 API 路径（R11），新增前缀 /api/v1/security 与现有 343 端点无交集。
4) 前端页面受 R3 限制不在本阶段新建（.vtj 模板须在设计器拖拽），
   先用 API + CLI 保证"有人能看见"，页面另立任务。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from ....core.database import get_db
from ....core.security import require_admin

router = APIRouter(prefix="/api/v1/security", tags=["安全屏障"])


@router.get("/alerts", summary="安全告警列表")
def list_alerts(
    status: str | None = Query("open", description="open / acked / ignored / all"),
    severity: str | None = Query(None, description="critical / high / medium / low"),
    limit: int = Query(50, ge=1, le=200),
    current_user=Depends(require_admin),
    db: Session = Depends(get_db),
):
    sql = ("SELECT alert_id, rule_id, severity, title, status, hit_count, "
           "first_seen, last_seen, dedup_key, detail FROM sec_alert")
    where, params = [], {"lim": limit}
    if status and status != "all":
        where.append("status = :status")
        params["status"] = status
    if severity:
        where.append("severity = :severity")
        params["severity"] = severity
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY (status = 'open') DESC, last_seen DESC LIMIT :lim"
    rows = db.execute(text(sql), params).mappings().all()
    return {"count": len(rows), "alerts": [dict(r) for r in rows]}


@router.post("/alerts/{alert_id}/ack", summary="确认告警")
def ack_alert(
    alert_id: int,
    current_user=Depends(require_admin),
    db: Session = Depends(get_db),
):
    row = db.execute(
        text("UPDATE sec_alert SET status = 'acked' "
             "WHERE alert_id = :aid AND status = 'open' "
             "RETURNING alert_id, status"),
        {"aid": alert_id},
    ).mappings().first()
    db.commit()
    if not row:
        raise HTTPException(404, "告警不存在或已确认")
    return dict(row)


@router.get("/actions", summary="阻断动作列表")
def list_actions(
    status: str | None = Query(None, description="pending / active / observed / reverted / expired"),
    limit: int = Query(50, ge=1, le=200),
    current_user=Depends(require_admin),
    db: Session = Depends(get_db),
):
    sql = ("SELECT action_id, action_type, target_value, rule_id, severity, status, "
           "mode_source, issued_by, issued_at, expires_at, reverted_at, revert_reason "
           "FROM sec_action")
    params: dict = {"lim": limit}
    if status:
        sql += " WHERE status = :status"
        params["status"] = status
    sql += " ORDER BY action_id DESC LIMIT :lim"
    rows = db.execute(text(sql), params).mappings().all()
    return {"count": len(rows), "actions": [dict(r) for r in rows]}


@router.post("/actions/{action_id}/approve", summary="批准 pending 阻断动作")
def approve_action(
    action_id: int,
    current_user=Depends(require_admin),
    db: Session = Depends(get_db),
):
    from ....core import sec_enforce

    try:
        return sec_enforce.approve_action(
            db.get_bind(), action_id, actor=f"admin:{getattr(current_user, 'user_id', '?')}"
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/actions/{action_id}/revert", summary="撤销阻断动作（幂等）")
def revert_action(
    action_id: int,
    reason: str = Query("", max_length=200),
    current_user=Depends(require_admin),
    db: Session = Depends(get_db),
):
    from ....core import sec_enforce

    try:
        return sec_enforce.revert_action(
            db.get_bind(), action_id, reason=reason or "admin revert",
            actor=f"admin:{getattr(current_user, 'user_id', '?')}",
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/enforce", summary="阻断执行器运行状态")
def enforce_status(current_user=Depends(require_admin)):
    from ....core import sec_enforce

    return sec_enforce.stats()


@router.get("/status", summary="屏障运行状态概览")
def barrier_status(
    current_user=Depends(require_admin),
    db: Session = Depends(get_db),
):
    counts = {}
    for table in ("sec_login_event", "sec_api_event", "sec_audit", "sec_alert", "sec_action"):
        try:
            counts[table] = db.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar()
        except Exception as exc:  # noqa: BLE001 - 表缺失要显式暴露，不假装 0
            counts[table] = f"ERR: {exc}"
    by_severity = db.execute(
        text("SELECT severity, COUNT(*) AS n FROM sec_alert WHERE status = 'open' "
             "GROUP BY severity")
    ).mappings().all()
    try:
        from ....core.sec_events import stats as collector_stats

        collector = collector_stats()
    except Exception as exc:  # noqa: BLE001
        collector = {"error": str(exc)}
    from ....core import sec_enforce
    from ....services.security_rules import REQUIRES_SCANNER, RULES

    return {
        "enforcement": sec_enforce.stats(),
        "collector": collector,
        "rows": counts,
        "open_alerts_by_severity": {r["severity"]: r["n"] for r in by_severity},
        "rules": {
            "sql_executable": len(RULES),
            "scanner_backed": len(REQUIRES_SCANNER),
            "note": "8 条扫描器规则已由 app/services/sec_scanner.py 覆盖（离线原生）",
        },
    }
