"""安全事件写入器（P3，2026-12-01）。

设计目标：**请求线程永不做 DB 写入，永不被采集逻辑拖慢或打死。**

为什么是这样而不是「在 endpoint 里 db.add + commit」：

1. 登录/接口事件是"旁路证据"，不是业务结果。写事件失败绝不能把一次正常登录
   变成 500（与 F2b 的用户行为事件相反 —— 那个是业务事实，必须同事务）。
2. SQLite 是单写者。若每个请求都开事务写事件，正常业务的写锁会被采集抢，
   高峰期表现为"偶发 database is locked"，这是最典型的"为了安全把系统拖慢"。
3. 因此改为 内存队列 → 后台守护线程 → 批量 executemany → 单事务。
   队列满时**丢新事件并计数**，绝不让采集反压业务请求（安全让位于可用性，
   丢掉的事件可用 nginx 日志补偿）。

开关与调参（都是环境变量，不写进配置文件，避免改了要改代码）：

    SEC_EVENTS_ENABLED=0        总开关（默认 1）
    SEC_EVENTS_QUEUE=4096       队列容量
    SEC_API_SLOW_MS=800         接口事件"慢请求"阈值（毫秒）

回滚：SEC_EVENTS_ENABLED=0 后重启，采集完全停止，表保留不影响任何业务。
"""
from __future__ import annotations

import atexit
import logging
import os
import queue
import threading
from datetime import datetime

logger = logging.getLogger(__name__)

# 表名与列顺序：与 models/security_events.py 一一对应。
# 用显式列清单而不是 ORM 对象，原因：批量 executemany 走 Core 最快，
# 且新增列时这里会立刻暴露（列名不存在 → 单行回退时报错并记录）。
_TABLE_COLUMNS = {
    "login": (
        "event_time", "username", "user_id", "result", "reason",
        "ip", "user_agent", "client_type",
    ),
    "api": (
        "event_time", "method", "path", "status", "latency_ms",
        "user_id", "ip", "client_type",
    ),
    "audit": (
        "event_time", "action", "actor_id", "actor_role",
        "method", "path", "status", "ip", "user_agent", "detail",
    ),
}

_TABLES = {
    "login": "sec_login_event",
    "api": "sec_api_event",
    "audit": "sec_audit",
}

_BATCH_SIZE = 200
_FLUSH_INTERVAL_S = 2.0

_queue: "queue.Queue" = queue.Queue(maxsize=int(os.environ.get("SEC_EVENTS_QUEUE", "4096") or 4096))
_thread: threading.Thread | None = None
_thread_lock = threading.Lock()
_stop = threading.Event()
_stats = {"queued": 0, "dropped": 0, "written": 0, "failed": 0, "batches": 0}
_stats_lock = threading.Lock()


def enabled() -> bool:
    flag = os.environ.get("SEC_EVENTS_ENABLED", "1").strip().lower()
    return flag not in ("0", "false", "no", "off")


def _bump(key: str, n: int = 1) -> None:
    with _stats_lock:
        _stats[key] = _stats.get(key, 0) + n


def _ensure_thread() -> None:
    """首个事件到来时再起线程：没流量就没有线程，启动零成本。"""
    global _thread
    if _thread is not None and _thread.is_alive():
        return
    with _thread_lock:
        if _thread is not None and _thread.is_alive():
            return
        _thread = threading.Thread(target=_loop, name="sec-events-writer", daemon=True)
        _thread.start()


def _insert_rows(rows: list[tuple[str, dict]]) -> None:
    """把一批事件写进库；整体失败时逐行重试，避免一条脏数据毁掉整批。"""
    from sqlalchemy import text

    from .database import engine

    grouped: dict[str, list[dict]] = {}
    for kind, fields in rows:
        grouped.setdefault(kind, []).append(fields)

    with engine.begin() as conn:
        for kind, items in grouped.items():
            cols = _TABLE_COLUMNS[kind]
            stmt = text(
                "INSERT INTO " + _TABLES[kind] + " (" + ", ".join(cols) + ") "
                "VALUES (" + ", ".join(":" + c for c in cols) + ")"
            )
            try:
                conn.execute(stmt, items)
                _bump("written", len(items))
            except Exception as exc:  # noqa: BLE001 - 批量失败逐行定位
                logger.warning("安全事件批量写入失败，转逐行重试: %s", exc)
                for item in items:
                    try:
                        conn.execute(stmt, item)
                        _bump("written", 1)
                    except Exception as row_exc:  # noqa: BLE001
                        _bump("failed", 1)
                        if _stats["failed"] % 100 == 1:
                            logger.warning("安全事件单行写入失败（已丢弃）: %s", row_exc)


def _flush(batch: list[tuple[str, dict]]) -> None:
    if not batch:
        return
    try:
        _insert_rows(batch)
        _bump("batches", 1)
    except Exception as exc:  # noqa: BLE001 - 采集失败不影响业务
        _bump("failed", len(batch))
        if _stats["failed"] % 200 == 1:
            logger.warning("安全事件落库失败（已丢弃 %d 条）: %s", len(batch), exc)


def _loop() -> None:
    batch: list[tuple[str, dict]] = []
    while True:
        try:
            item = _queue.get(timeout=_FLUSH_INTERVAL_S)
        except queue.Empty:
            if batch:
                _flush(batch)
                batch = []
            if _stop.is_set():
                break
            continue
        if item is None:  # 关闭哨兵
            _flush(batch)
            break
        batch.append(item)
        if len(batch) >= _BATCH_SIZE:
            _flush(batch)
            batch = []


def _emit(kind: str, fields: dict) -> bool:
    if not enabled():
        return False
    fields.setdefault("event_time", datetime.now())
    _ensure_thread()
    try:
        _queue.put_nowait((kind, fields))
        _bump("queued")
        return True
    except queue.Full:
        _bump("dropped")
        if _stats["dropped"] % 500 == 1:
            logger.warning("安全事件队列已满，丢弃新事件（累计 %d）", _stats["dropped"])
        return False


def emit_login(
    username: str | None = None,
    user_id: int | None = None,
    result: str = "unknown",
    reason: str | None = None,
    ip: str | None = None,
    user_agent: str | None = None,
    client_type: str | None = None,
) -> bool:
    """记录一次登录尝试。username 可能是"不存在的账号"，这是撞库的首要证据。"""
    return _emit("login", {
        "username": (username or None) and str(username)[:100],
        "user_id": user_id,
        "result": result,
        "reason": (reason or None) and str(reason)[:200],
        "ip": (ip or None) and str(ip)[:64],
        "user_agent": (user_agent or None) and str(user_agent)[:300],
        "client_type": (client_type or None) and str(client_type)[:16],
    })


def emit_api(
    method: str,
    path: str,
    status: int,
    latency_ms: int,
    user_id: int | None = None,
    ip: str | None = None,
    client_type: str | None = None,
) -> bool:
    """记录一次接口访问（仅采样命中的那部分）。"""
    return _emit("api", {
        "method": method[:10],
        "path": path[:300],
        "status": int(status),
        "latency_ms": int(latency_ms),
        "user_id": user_id,
        "ip": (ip or None) and str(ip)[:64],
        "client_type": (client_type or None) and str(client_type)[:16],
    })


def emit_audit(
    action: str,
    method: str,
    path: str,
    status: int,
    actor_id: int | None = None,
    actor_role: str | None = None,
    ip: str | None = None,
    user_agent: str | None = None,
    detail: str | None = None,
) -> bool:
    """记录一次安全审计事件（拒绝类 / 管理端写）。"""
    return _emit("audit", {
        "action": action[:48],
        "actor_id": actor_id,
        "actor_role": (actor_role or None) and str(actor_role)[:32],
        "method": method[:10],
        "path": path[:300],
        "status": int(status),
        "ip": (ip or None) and str(ip)[:64],
        "user_agent": (user_agent or None) and str(user_agent)[:300],
        "detail": (detail or None) and str(detail)[:1000],
    })


def flush(timeout_s: float = 5.0) -> bool:
    """等待队列排空（测试与 CLI 用）。业务代码不需要调用。"""
    import time as _time

    deadline = _time.monotonic() + timeout_s
    while _time.monotonic() < deadline:
        if _queue.empty():
            _time.sleep(0.05)
            if _queue.empty():
                return True
        _time.sleep(0.05)
    return False


def stats() -> dict:
    with _stats_lock:
        return dict(_stats, thread_alive=bool(_thread and _thread.is_alive()),
                    queue_size=_queue.qsize(), enabled=enabled())


def shutdown() -> None:
    """进程退出前尽量把队列写完（最多等 3 秒）。"""
    if _thread is None:
        return
    _stop.set()
    try:
        _queue.put_nowait(None)
    except queue.Full:
        pass
    _thread.join(timeout=3.0)


atexit.register(shutdown)
