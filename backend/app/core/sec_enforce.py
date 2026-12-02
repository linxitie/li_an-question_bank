"""可逆阻断执行器（P5，2026-12-02）。

职责：把 sec_alert 升级为**可撤销的应用层动作**。四条边界先写死，防止
"安全功能自己变成新的攻击面"：

1. **只作用于本进程的应用层 HTTP**：不写系统防火墙、不外联、不执行系统命令。
   效果等价于"这台 Web 服务暂时不理会某个来源"，进程重启即回到 DB 里的状态
   （active 行会在启动时重新装载）。
2. **默认关闭**：SEC_ENFORCE_MODE=off（默认）。off 时中间件纯透传、策略不生成
   任何动作 —— 上线阻断必须显式改环境变量并重启，属于单独授权事项。
3. **全部动作有硬上限**：封禁 ≤ 60 分钟、活跃动作 ≤ 200、同主体 24h 内 ≤ 3 次。
   上限在 apply_action 里强制，策略层绕不过去。
4. **可撤销且留痕**：revert 幂等，执行/撤销/过期都写 sec_action + sec_audit。

模式（由环境变量决定，运行期不可热改）：
    off       不生成动作、中间件不拦截（默认）
    dry_run   策略照常判定，但动作只落库为 observed，永不执行 —— 用来观察
              "如果开启会封谁"
    manual    只生成 pending，必须人工 approve 才生效
    limited   高危规则自动执行**短期**限流/封禁；force_logout 永远要人工
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import threading
import time
from collections import deque
from datetime import datetime, timedelta

from sqlalchemy import text

logger = logging.getLogger(__name__)

MODES = ("off", "dry_run", "manual", "limited")
DEFAULT_MODE = "off"

# ---- 硬上限（策略层不可覆盖） ----
MAX_ACTIVE_ACTIONS = 200
MAX_BAN_SECONDS = 3600
MAX_ACTIONS_PER_SUBJECT_24H = 3
MAX_BATCH_ACTIONS = 50

# ---- 运行期内存态（唯一目的：让每个请求的检查是 O(1) dict 查询） ----
_lock = threading.RLock()
_blocked_ips: dict[str, float] = {}      # ip -> 到期 epoch
_revoked_users: dict[str, float] = {}    # user_id(str) -> 到期 epoch
_rate_rules: list[dict] = []             # [{key, limit, window_s, scope, retry}]
_rate_hits: dict[str, deque] = {}
_loaded_at = 0.0
_last_load_error: str | None = None


def current_mode() -> str:
    mode = (os.environ.get("SEC_ENFORCE_MODE", DEFAULT_MODE) or DEFAULT_MODE).strip().lower()
    return mode if mode in MODES else DEFAULT_MODE


def _now() -> datetime:
    return datetime.now()


def _dt(value):
    """SQLite 读回来可能是 str（text() 查询），统一转 datetime。"""
    if value is None or isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value).replace("Z", ""))
    except ValueError:
        return None


def _epoch(value) -> float:
    dt = _dt(value)
    return dt.timestamp() if dt else 0.0


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()[:32]


def new_token() -> tuple[str, str]:
    token = secrets.token_urlsafe(24)
    return token, hash_token(token)


def _audit(engine, action: str, detail: dict, status: int = 0, actor_id=None) -> None:
    """阻断动作的审计：直接写 sec_audit（不经队列，动作量很小且必须可追溯）。"""
    try:
        with engine.begin() as conn:
            conn.execute(
                text("INSERT INTO sec_audit (event_time, action, actor_id, actor_role, "
                     "method, path, status, ip, user_agent, detail) VALUES "
                     "(:t, :a, :uid, 'security', 'SEC', 'sec_action', :s, NULL, NULL, :d)"),
                {"t": _now(), "a": action, "uid": actor_id, "s": status,
                 "d": json.dumps(detail, ensure_ascii=False, default=str)[:1000]},
            )
    except Exception as exc:  # noqa: BLE001 - 审计失败不阻断动作主流程，但必须留日志
        logger.warning("安全动作审计写入失败: %s", exc)


def load_active(engine, *, force: bool = False) -> dict:
    """从 DB 重载生效中的动作到内存。默认 30 秒节流，force=True 立即重载。

    为什么要重载：CLI/API 可能在**另一个进程**里 approve/revert，运行中的
    Web 进程只能靠周期重载看到变化。60 秒的调度节拍已经够用，这里再加一层
    30 秒节流防止频繁调用。
    """
    global _loaded_at, _last_load_error, _rate_rules
    now = time.time()
    with _lock:
        if not force and now - _loaded_at < 30 and _last_load_error is None:
            return stats()
    blocked: dict[str, float] = {}
    revoked: dict[str, float] = {}
    rate_rules: list[dict] = []
    error = None
    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text("SELECT action_id, action_type, target_kind, target_value, scope, "
                     "limit_n, window_s, expires_at, status FROM sec_action "
                     "WHERE status = 'active'")
            ).mappings().all()
        for row in rows:
            exp = _epoch(row.get("expires_at"))
            if exp and exp <= now:
                continue
            if row["action_type"] == "block_ip":
                blocked[str(row["target_value"])] = exp
            elif row["action_type"] == "force_logout":
                revoked[str(row["target_value"])] = exp
            elif row["action_type"] == "rate_limit":
                rate_rules.append({
                    "action_id": row["action_id"],
                    "key": str(row["target_value"]),
                    "kind": row["target_kind"],
                    "limit": int(row.get("limit_n") or 120),
                    "window_s": int(row.get("window_s") or 60),
                    "scope": str(row.get("scope") or "/api"),
                    "retry": int(row.get("window_s") or 60),
                })
    except Exception as exc:  # noqa: BLE001 - 表还没建/库忙时退化为"不拦截"
        error = str(exc)
        logger.warning("安全动作装载失败（本次不拦截）: %s", exc)
    with _lock:
        _blocked_ips.clear()
        _blocked_ips.update(blocked)
        _revoked_users.clear()
        _revoked_users.update(revoked)
        _rate_rules = rate_rules
        _rate_hits.clear()
        _loaded_at = now
        _last_load_error = error
    return stats()


def stats() -> dict:
    now = time.time()
    with _lock:
        return {
            "mode": current_mode(),
            "blocked_ips": sum(1 for exp in _blocked_ips.values() if exp > now),
            "revoked_users": sum(1 for exp in _revoked_users.values() if exp > now),
            "rate_rules": len(_rate_rules),
            "loaded_at": _loaded_at,
            "load_error": _last_load_error,
        }


def _prune_locked(now: float) -> None:
    for mapping in (_blocked_ips, _revoked_users):
        for key in [k for k, exp in mapping.items() if exp and exp <= now]:
            mapping.pop(key, None)
    for key in [k for k, dq in _rate_hits.items() if not dq]:
        _rate_hits.pop(key, None)


def _rate_allow(key: str, limit: int, window_s: int) -> tuple[bool, int]:
    """滑动窗口限流。只对已存在 rate_limit 动作的 key 调用，队列长度 ≤ limit。"""
    now = time.time()
    with _lock:
        dq = _rate_hits.setdefault(key, deque())
        while dq and dq[0] < now - window_s:
            dq.popleft()
        if len(dq) >= limit:
            return False, max(1, int(window_s - (now - dq[0])))
        dq.append(now)
        return True, 0


def check_request(ip: str | None, user_id, path: str) -> dict | None:
    """请求前置检查。返回 {kind, retry_after, action_id} 或 None。

    这是每次请求唯一新增的开销：off 模式或内存表为空时是一次空判断。
    """
    if current_mode() == "off":
        return None
    now = time.time()
    ip = (ip or "").strip()
    uid = str(user_id) if user_id is not None else None
    with _lock:
        expired = any(exp and exp <= now for exp in _blocked_ips.values()) or any(
            exp and exp <= now for exp in _revoked_users.values()
        )
        if expired:
            _prune_locked(now)
        if ip and ip in _blocked_ips:
            return {"kind": "block_ip", "retry_after": int(_blocked_ips[ip] - now)}
        if uid and uid in _revoked_users:
            return {"kind": "force_logout", "retry_after": int(_revoked_users[uid] - now)}
        rules = list(_rate_rules)
    for rule in rules:
        if rule["kind"] == "ip" and rule["key"] != ip:
            continue
        if rule["kind"] == "user" and rule["key"] != uid:
            continue
        if not path.startswith(rule["scope"]):
            continue
        allowed, retry = _rate_allow(f"{rule['action_id']}:{rule['key']}", rule["limit"], rule["window_s"])
        if not allowed:
            return {"kind": "rate_limit", "retry_after": retry, "action_id": rule["action_id"]}
    return None


def _validate(spec: dict) -> None:
    if spec.get("action_type") not in ("block_ip", "rate_limit", "force_logout"):
        raise ValueError(f"不支持的动作类型: {spec.get('action_type')}")
    if spec.get("action_type") == "block_ip" and spec.get("target_kind") != "ip":
        raise ValueError("block_ip 只能针对 ip")
    if spec.get("action_type") == "force_logout" and spec.get("target_kind") != "user":
        raise ValueError("force_logout 只能针对 user")
    duration = int(spec.get("duration_s") or 0)
    if duration < 60 or duration > MAX_BAN_SECONDS:
        raise ValueError(f"动作时长必须在 60..{MAX_BAN_SECONDS} 秒之间")
    if not str(spec.get("target_value") or "").strip():
        raise ValueError("target_value 不能为空")


def _active_count(conn) -> int:
    return int(conn.execute(
        text("SELECT COUNT(*) FROM sec_action WHERE status = 'active'")
    ).scalar() or 0)


def _subject_recent(conn, target_value: str, since: datetime) -> int:
    return int(conn.execute(
        text("SELECT COUNT(*) FROM sec_action WHERE target_value = :v "
             "AND issued_at >= :since AND status IN ('active', 'pending', 'reverted', 'expired')"),
        {"v": str(target_value), "since": since},
    ).scalar() or 0)


def apply_action(engine, spec: dict, *, actor: str = "cli", status: str = "active") -> dict:
    """写入并（status=active 时）立即生效。返回动作行 + 一次性 capability token。

    幂等：同类型 + 同主体 + 同规则 已有 active/pending 行时，不新建，
    只把到期时间向后延（取 max），并返回已有行。
    """
    mode = current_mode()
    if mode == "off":
        raise ValueError("SEC_ENFORCE_MODE=off，拒绝执行阻断动作")
    _validate(spec)
    now = _now()
    expires = now + timedelta(seconds=int(spec["duration_s"]))
    token, token_hash = new_token()
    with engine.begin() as conn:
        existing = conn.execute(
            text("SELECT action_id, expires_at, status FROM sec_action "
                 "WHERE action_type = :t AND target_value = :v AND rule_id = :r "
                 "AND status IN ('active', 'pending') ORDER BY action_id DESC LIMIT 1"),
            {"t": spec["action_type"], "v": str(spec["target_value"]),
             "r": spec.get("rule_id") or "manual"},
        ).mappings().first()
        if existing:
            new_exp = max(_dt(existing["expires_at"]) or now, expires)
            conn.execute(
                text("UPDATE sec_action SET expires_at = :exp, capability_hash = :h "
                     "WHERE action_id = :aid"),
                {"exp": new_exp, "h": token_hash, "aid": existing["action_id"]},
            )
            action_id, created = int(existing["action_id"]), False
        else:
            active = _active_count(conn)
            if status == "active" and active >= MAX_ACTIVE_ACTIONS:
                raise ValueError(f"活跃动作已达上限 {MAX_ACTIVE_ACTIONS}，拒绝新增")
            if _subject_recent(conn, str(spec["target_value"]), now - timedelta(hours=24)) >= MAX_ACTIONS_PER_SUBJECT_24H:
                raise ValueError("同一主体 24 小时内动作次数已达上限")
            row = conn.execute(
                text("INSERT INTO sec_action (action_type, target_kind, target_value, "
                     "rule_id, alert_id, severity, status, mode_source, scope, limit_n, "
                     "window_s, capability_hash, issued_by, issued_at, expires_at, detail) "
                     "VALUES (:t, :k, :v, :r, :aid, :sev, :st, :src, :scope, :lim, :win, "
                     ":h, :by, :now, :exp, :detail) RETURNING action_id"),
                {"t": spec["action_type"], "k": spec["target_kind"], "v": str(spec["target_value"]),
                 "r": spec.get("rule_id"), "aid": spec.get("alert_id"), "sev": spec.get("severity"),
                 "st": status, "src": spec.get("mode_source") or "manual",
                 "scope": spec.get("scope") or "/api", "lim": spec.get("limit"),
                 "win": spec.get("window_s"), "h": token_hash,
                 "by": actor, "now": now, "exp": expires,
                 "detail": json.dumps(spec.get("detail") or {}, ensure_ascii=False, default=str)[:2000]},
            ).mappings().first()
            action_id, created = int(row["action_id"]), True
    if status == "active":
        load_active(engine, force=True)
    _audit(engine, "sec.action.applied", {
        "action_id": action_id, "type": spec["action_type"],
        "target": spec["target_value"], "rule_id": spec.get("rule_id"),
        "source": spec.get("mode_source") or "manual", "created": created,
    }, status=200)
    return {"action_id": action_id, "created": created, "status": status,
            "expires_at": expires.isoformat(sep=" "), "capability": token}


def approve_action(engine, action_id: int, *, actor: str = "admin") -> dict:
    """人工批准一个 pending 动作（manual 模式的主路径）。"""
    if current_mode() == "off":
        raise ValueError("SEC_ENFORCE_MODE=off，拒绝批准阻断动作")
    now = _now()
    with engine.begin() as conn:
        row = conn.execute(
            text("UPDATE sec_action SET status = 'active', issued_by = :by "
                 "WHERE action_id = :aid AND status = 'pending' RETURNING *"),
            {"aid": action_id, "by": actor},
        ).mappings().first()
        if row and _dt(row["expires_at"]) and _dt(row["expires_at"]) <= now:
            conn.execute(text("UPDATE sec_action SET status = 'expired' WHERE action_id = :aid"),
                         {"aid": action_id})
            row = None
    if not row:
        raise ValueError("动作不存在或不是 pending 状态")
    load_active(engine, force=True)
    _audit(engine, "sec.action.approved", {"action_id": action_id}, status=200)
    return {"action_id": action_id, "status": "active"}


def revert_action(engine, action_id: int, *, reason: str = "", actor: str = "admin",
                  token: str | None = None) -> dict:
    """撤销（幂等）。已经撤销/过期的返回原状态，不报错。"""
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT action_id, status, capability_hash FROM sec_action WHERE action_id = :aid"),
            {"aid": action_id},
        ).mappings().first()
    if not row:
        raise ValueError(f"动作 {action_id} 不存在")
    if token and row["capability_hash"] and hash_token(token) != row["capability_hash"]:
        raise ValueError("capability token 不匹配")
    if row["status"] in ("reverted", "expired"):
        return {"action_id": action_id, "status": row["status"], "changed": False}
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE sec_action SET status = 'reverted', reverted_at = :t, "
                 "revert_reason = :r WHERE action_id = :aid AND status IN ('active', 'pending')"),
            {"aid": action_id, "t": _now(), "r": (reason or "manual")[:300]},
        )
    load_active(engine, force=True)
    _audit(engine, "sec.action.reverted", {"action_id": action_id, "reason": reason}, status=200)
    return {"action_id": action_id, "status": "reverted", "changed": True}


def expire_due(engine) -> int:
    """把到期动作标为 expired 并刷新内存。由调度节拍调用。"""
    now = _now()
    with engine.begin() as conn:
        rows = conn.execute(
            text("SELECT action_id, expires_at FROM sec_action WHERE status = 'active'")
        ).mappings().all()
        due = [int(r["action_id"]) for r in rows
               if _dt(r["expires_at"]) is not None and _dt(r["expires_at"]) <= now]
        for aid in due:
            conn.execute(text("UPDATE sec_action SET status = 'expired' WHERE action_id = :aid"),
                         {"aid": aid})
    if due:
        load_active(engine, force=True)
        _audit(engine, "sec.action.expired", {"action_ids": due}, status=200)
    return len(due)


def recent_auto_blocks(engine, *, minutes: int = 10) -> int:
    """熔断用：最近 N 分钟内自动封禁的**不同主体**数量。"""
    since = _now() - timedelta(minutes=minutes)
    with engine.connect() as conn:
        return int(conn.execute(
            text("SELECT COUNT(DISTINCT target_value) FROM sec_action "
                 "WHERE mode_source = 'auto' AND action_type = 'block_ip' AND issued_at >= :since"),
            {"since": since},
        ).scalar() or 0)
