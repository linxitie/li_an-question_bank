"""阻断中间件（P5，2026-12-02）。

放在安全事件采集中间件**内层**：被拦截的请求仍然会被 sec_api_event 记成
403/429，规则因此能看到"封禁是否在持续命中"，而不是被封后静默消失。

跳过探针与静态资源：/health、/readyz、/static、/uploads 永不拦截 ——
否则一次误封会连运维健康检查一起打掉，无法恢复。
"""
from __future__ import annotations

import json

from starlette.responses import JSONResponse

_SKIP_PREFIXES = ("/health", "/readyz", "/static/", "/uploads/", "/docs",
                  "/redoc", "/openapi.json", "/metrics")


def _client_ip(scope) -> str:
    headers = dict(scope.get("headers") or [])
    forwarded = headers.get(b"x-forwarded-for")
    if forwarded:
        return forwarded.decode("latin-1").split(",")[0].strip()[:64]
    client = scope.get("client")
    return str(client[0])[:64] if client else "unknown"


def _user_id(scope):
    raw = dict(scope.get("headers") or {}).get(b"authorization")
    if not raw:
        return None
    try:
        scheme, _, token = raw.decode("latin-1").partition(" ")
        if scheme.lower() != "bearer" or not token:
            return None
        from .security import decode_token

        return decode_token(token).get("user_id")
    except Exception:  # noqa: BLE001 - 解不开就是匿名，交给后续认证层
        return None


class SecurityEnforceMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        if path.startswith(_SKIP_PREFIXES):
            return await self.app(scope, receive, send)
        try:
            from .sec_enforce import check_request

            verdict = check_request(_client_ip(scope), _user_id(scope), path)
        except Exception:  # noqa: BLE001 - 检查失败一律放行（可用性优先）
            verdict = None
        if not verdict:
            return await self.app(scope, receive, send)

        retry = max(1, int(verdict.get("retry_after") or 60))
        if verdict["kind"] == "rate_limit":
            status, code, message = 429, "SEC_RATE_LIMITED", "请求过于频繁，已被安全策略临时限流"
        elif verdict["kind"] == "force_logout":
            status, code, message = 401, "SEC_SESSION_REVOKED", "当前会话已被安全策略强制下线"
        else:
            status, code, message = 403, "SEC_BLOCKED", "请求来源已被安全策略临时限制"
        response = JSONResponse(
            status_code=status,
            content={"code": code, "message": message, "retry_after": retry},
            headers={"Retry-After": str(retry)},
        )
        await response(scope, receive, send)
        if verdict["kind"] != "rate_limit":
            try:
                from .sec_events import emit_audit

                emit_audit(action="sec.denied", method=scope.get("method", ""), path=path,
                           status=status, actor_id=None, actor_role=None,
                           ip=_client_ip(scope), user_agent=None,
                           detail=json.dumps({"kind": verdict["kind"]}, ensure_ascii=False))
            except Exception:  # noqa: BLE001
                pass
