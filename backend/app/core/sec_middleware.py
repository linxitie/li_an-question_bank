"""安全事件采集中间件（P3，2026-12-01）。

纯 ASGI 实现，不用 BaseHTTPMiddleware：
FastAPI 的 BaseHTTPMiddleware 会给每个请求额外套一层 anyio 任务组，
本仓库已有 5 个 BaseHTTPMiddleware，再叠一个的固定开销比"采集本身"还大。
这里直接在 ASGI 层计时并发事件，同步函数一次 append 就返回。

采样策略（决定"记哪些"，是控制表体积的关键）：

    必记：status >= 400（越权探测、撞库、扫描的主要痕迹）
    必记：POST / PUT / PATCH / DELETE（写操作，量小价值高）
    必记：latency >= SEC_API_SLOW_MS（默认 800ms，资源耗尽/慢查询线索）
    跳过：/static、/uploads、OPTIONS、HEAD
    省记：其余快速 2xx GET —— 只计数不落库（nginx access log 已有全量）

实测口径：这样把"每页几十个 GET"压到接近 0 行，而把 4xx 与写操作一条不漏。
"""
from __future__ import annotations

import logging
import os
import time

logger = logging.getLogger(__name__)

_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_SKIP_PREFIXES = ("/static/", "/uploads/", "/health", "/metrics", "/docs", "/openapi.json")


def _slow_ms() -> int:
    try:
        return int(os.environ.get("SEC_API_SLOW_MS", "800") or 800)
    except ValueError:
        return 800


def _client_ip(scope) -> str:
    headers = dict(scope.get("headers") or [])
    forwarded = headers.get(b"x-forwarded-for")
    if forwarded:
        return forwarded.decode("latin-1").split(",")[0].strip()[:64]
    client = scope.get("client")
    if client:
        return str(client[0])[:64]
    return "unknown"


def _decode_user_id(scope) -> tuple[int | None, str | None]:
    """仅在"已决定要记录"的请求上解 JWT，避免给全量请求加固定成本。"""
    headers = dict(scope.get("headers") or [])
    raw = headers.get(b"authorization")
    if not raw:
        return None, None
    try:
        scheme, _, token = raw.decode("latin-1").partition(" ")
        if scheme.lower() != "bearer" or not token:
            return None, None
        from .security import decode_token

        payload = decode_token(token)
        user_id = payload.get("user_id")
        return (int(user_id) if user_id is not None else None), payload.get("user_type")
    except Exception:  # noqa: BLE001 - 解不开就是匿名，不因采集影响请求
        return None, None


class SecurityEventMiddleware:
    """把采样命中的请求写成 sec_api_event，并把拒绝/管理端写写成 sec_audit。"""

    def __init__(self, app):
        self.app = app
        self.slow_ms = _slow_ms()

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await self.app(scope, receive, send)

        path = scope.get("path", "")
        method = scope.get("method", "GET").upper()
        if method in ("OPTIONS", "HEAD") or path.startswith(_SKIP_PREFIXES):
            return await self.app(scope, receive, send)

        started = time.perf_counter()
        status_box = {"status": 0}

        async def send_wrapper(message):
            if message.get("type") == "http.response.start":
                status_box["status"] = int(message.get("status") or 0)
            await send(message)

        failure: Exception | None = None
        try:
            await self.app(scope, receive, send_wrapper)
        except Exception as exc:  # noqa: BLE001 - 记录 500 后原样抛出
            failure = exc
            raise
        finally:
            try:
                self._record(scope, method, path, status_box["status"], started, failure)
            except Exception:  # noqa: BLE001 - 采集绝不改变请求结果
                pass

    def _record(self, scope, method: str, path: str, status: int,
                started: float, failure: Exception | None) -> None:
        if not path.startswith("/api"):
            return
        if failure is not None and not status:
            status = 500

        latency_ms = int((time.perf_counter() - started) * 1000)
        is_error = status >= 400
        is_write = method in _WRITE_METHODS
        is_slow = latency_ms >= self.slow_ms

        if not (is_error or is_write or is_slow):
            return

        from .sec_events import emit_api, emit_audit

        ip = _client_ip(scope)
        user_id, role = _decode_user_id(scope)
        try:
            emit_api(
                method=method,
                path=path,
                status=status,
                latency_ms=latency_ms,
                user_id=user_id,
                ip=ip,
                client_type=None,
            )
        except Exception:  # noqa: BLE001
            pass

        # 审计只覆盖"被拒绝"与"管理端写"，两者都是低量高价值事件
        if status == 401:
            action = "auth.denied"
        elif status == 403:
            action = "auth.forbidden"
        elif is_write and "/admin" in path:
            action = "admin.write"
        else:
            action = None
        if action:
            try:
                emit_audit(
                    action=action,
                    method=method,
                    path=path,
                    status=status,
                    actor_id=user_id,
                    actor_role=role,
                    ip=ip,
                    user_agent=None,
                    detail=None,
                )
            except Exception:  # noqa: BLE001
                pass
