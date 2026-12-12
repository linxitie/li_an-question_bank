#!/usr/bin/env python3
"""P4 编排联调探针：只读检查核心链路，不修改业务数据。

设计意图：
- 故障注入脚本需要一把“尺子”，在停容器、断网、重启后判断系统是否仍可用；
- 只用标准库，ECS 上无需额外安装依赖；
- 登录密码只从命令行/环境变量读取，绝不写进证据文件或日志；
- 所有检查都带超时，避免故障场景把门禁挂死。

退出码：0=核心检查通过；1=核心检查失败；2=参数或环境错误。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple


class ProbeError(RuntimeError):
    """探针自身配置错误。"""


class Probe:
    def __init__(self, base_url: str, timeout: float = 15.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def request(
        self,
        method: str,
        path: str,
        token: Optional[str] = None,
        json_body: Optional[Dict[str, Any]] = None,
        form_body: Optional[Dict[str, str]] = None,
        extra_headers: Optional[Dict[str, str]] = None,
    ) -> Tuple[Optional[int], Dict[str, str], str]:
        url = self.base_url + path
        headers: Dict[str, str] = {"Accept": "application/json, text/plain, */*"}
        data: Optional[bytes] = None
        if json_body is not None:
            data = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif form_body is not None:
            data = urllib.parse.urlencode(form_body).encode("utf-8")
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        if token:
            headers["Authorization"] = "Bearer " + token
        if extra_headers:
            headers.update(extra_headers)

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = resp.read(64 * 1024).decode("utf-8", "replace")
                return resp.status, dict(resp.headers), body
        except urllib.error.HTTPError as exc:
            body = exc.read(64 * 1024).decode("utf-8", "replace")
            return exc.code, dict(exc.headers or {}), body
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return None, {}, str(exc)

    def login(self, username: str, password: str) -> Tuple[Optional[str], Dict[str, Any]]:
        status, _headers, body = self.request(
            "POST",
            "/api/auth/login",
            form_body={"username": username, "password": password, "client_type": "web"},
        )
        detail: Dict[str, Any] = {"status": status}
        if status != 200:
            detail["error"] = _short(body)
            return None, detail
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            detail["error"] = "登录响应不是 JSON"
            return None, detail
        token = payload.get("access_token") or payload.get("token")
        if not token:
            detail["error"] = "登录响应缺少 access_token"
            return None, detail
        detail["user_type"] = payload.get("user_type") or payload.get("role")
        return str(token), detail

    def get_json(self, path: str, token: Optional[str] = None) -> Tuple[Optional[int], Dict[str, Any]]:
        status, _headers, body = self.request("GET", path, token=token)
        try:
            payload = json.loads(body) if body else {}
        except json.JSONDecodeError:
            payload = {"_raw": _short(body)}
        return status, payload

    def post_json(
        self, path: str, token: Optional[str], payload: Dict[str, Any]
    ) -> Tuple[Optional[int], Dict[str, Any]]:
        status, _headers, body = self.request("POST", path, token=token, json_body=payload)
        try:
            parsed = json.loads(body) if body else {}
        except json.JSONDecodeError:
            parsed = {"_raw": _short(body)}
        return status, parsed

    def get_bytes(self, path: str) -> Tuple[Optional[int], Dict[str, str], int]:
        status, headers, body = self.request("GET", path)
        # request() 按文本解码会破坏字节数；这里只用于状态与类型判断，大小按 UTF-8 近似不值当，
        # 故单独发一次原始请求。
        if status is None:
            return None, headers, 0
        req = urllib.request.Request(self.base_url + path, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read(8 * 1024 * 1024)
                return resp.status, dict(resp.headers), len(raw)
        except (urllib.error.URLError, TimeoutError, OSError):
            return status, headers, len(body.encode("utf-8", "replace"))


def _short(value: Any, limit: int = 240) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text.replace("\n", " ")[:limit]


def _result(
    name: str,
    ok: bool,
    required: bool,
    status: Optional[int] = None,
    detail: Optional[str] = None,
    **extra: Any,
) -> Dict[str, Any]:
    row: Dict[str, Any] = {"name": name, "ok": ok, "required": required}
    if status is not None:
        row["status"] = status
    if detail:
        row["detail"] = _short(detail)
    row.update(extra)
    return row


def run(args: argparse.Namespace) -> Dict[str, Any]:
    probe = Probe(args.base_url, timeout=args.timeout)

    checks: List[Dict[str, Any]] = []
    student_token: Optional[str] = None
    admin_token: Optional[str] = None

    status, payload = probe.get_json("/health")
    health_ok = status == 200 and (payload.get("status") in (None, "ok", "healthy"))
    checks.append(_result("health", health_ok, True, status, payload if not health_ok else None))

    if args.username and args.password:
        student_token, detail = probe.login(args.username, args.password)
        checks.append(
            _result(
                "login_student",
                student_token is not None,
                True,
                detail.get("status"),
                detail.get("error"),
                user_type=detail.get("user_type"),
            )
        )
    else:
        checks.append(
            _result("login_student", False, False, detail="未提供 --username/--password")
        )

    if args.admin_username and args.admin_password:
        admin_token, detail = probe.login(args.admin_username, args.admin_password)
        checks.append(
            _result(
                "login_admin",
                admin_token is not None,
                True,
                detail.get("status"),
                detail.get("error"),
                user_type=detail.get("user_type"),
            )
        )
    else:
        checks.append(
            _result("login_admin", False, False, detail="未提供管理员账号，跳过")
        )

    # 核心只读链路：题库列表、考试列表、练习统计。
    status, payload = probe.get_json("/api/questions/?page=1&page_size=2", student_token)
    total = payload.get("total") if isinstance(payload, dict) else None
    checks.append(
        _result(
            "questions",
            status == 200 and isinstance(total, int) and total > 0,
            True,
            status,
            None if status == 200 else payload,
            total=total,
        )
    )

    status, payload = probe.get_json("/api/exams/list", student_token)
    checks.append(
        _result("exams", status == 200, True, status, None if status == 200 else payload)
    )

    status, payload = probe.get_json("/api/practice/stats-card", student_token)
    checks.append(
        _result(
            "practice", status == 200, True, status, None if status == 200 else payload
        )
    )

    # P3B 管理端：vault-sync 停掉时这里仍应可用（读本地状态文件）。
    if admin_token:
        status, payload = probe.get_json("/api/admin/vault/modules", admin_token)
        modules = payload.get("items") if isinstance(payload, dict) else None
        if not isinstance(modules, list) and isinstance(payload, dict):
            modules = payload.get("modules")
        checks.append(
            _result(
                "admin_vault",
                status == 200 and isinstance(modules, list),
                args.require_admin_vault,
                status,
                None if status == 200 else payload,
                module_count=len(modules) if isinstance(modules, list) else None,
            )
        )
        if args.expect_vault_sync != "any":
            status, payload = probe.post_json(
                "/api/admin/vault/daily/sync", admin_token, {}
            )
            if args.expect_vault_sync == "down":
                sync_ok = status in (502, 503, 504)
            else:
                sync_ok = status in (200, 202)
            checks.append(
                _result(
                    "vault_sync_trigger",
                    sync_ok,
                    True,
                    status,
                    None if sync_ok else payload,
                    expected=args.expect_vault_sync,
                )
            )
    else:
        checks.append(
            _result("admin_vault", False, False, detail="无管理员 token，跳过")
        )

    # Parser 降级：/mineru-health 不鉴权，停 parser 后应返回 available=false，而不是 5xx。
    # 必须 force=true：默认缓存 10 分钟，停 sidecar 后会读到旧结果。
    status, payload = probe.get_json("/api/questions/import/mineru-health?force=true")
    available = payload.get("available") if isinstance(payload, dict) else None
    mineru_ok = status == 200
    if args.expect_mineru == "available":
        mineru_ok = mineru_ok and available is True
    elif args.expect_mineru == "unavailable":
        mineru_ok = mineru_ok and available is False
    checks.append(
        _result(
            "mineru_health",
            mineru_ok,
            args.expect_mineru != "any",
            status,
            None if mineru_ok else payload,
            available=available,
            expected=args.expect_mineru,
        )
    )

    # LLM 不可用不算故障：只要接口返回结构化响应，不把核心链路拖垮即可。
    if student_token and args.check_llm:
        status, payload = probe.post_json(
            "/api/llm/chat", student_token, {"message": "P4 健康探针", "persist": False}
        )
        llm_ok = status in (200, 502, 503, 504)
        checks.append(
            _result(
                "llm",
                llm_ok,
                False,
                status,
                payload.get("detail") or payload.get("code") if isinstance(payload, dict) else None,
                fallback=payload.get("fallback") if isinstance(payload, dict) else None,
            )
        )

    if args.image_url:
        status, headers, size = probe.get_bytes(args.image_url)
        ctype = headers.get("Content-Type", "")
        checks.append(
            _result(
                "image",
                status == 200 and size > 0 and ctype.startswith("image/"),
                False,
                status,
                None if status == 200 else ctype,
                bytes=size,
                content_type=ctype,
            )
        )

    required_failures = [row for row in checks if row["required"] and not row["ok"]]
    return {
        "schema": "liankao-fault-probe-v1",
        "base_url": args.base_url,
        "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "ok": not required_failures,
        "required_failures": [row["name"] for row in required_failures],
        "checks": checks,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="P4 容器编排只读故障探针")
    parser.add_argument("--base-url", default=os.environ.get("FAULT_BASE_URL", "http://127.0.0.1:8080"))
    parser.add_argument("--username", default=os.environ.get("FAULT_USERNAME", ""))
    parser.add_argument("--password", default=os.environ.get("FAULT_PASSWORD", ""))
    parser.add_argument("--admin-username", default=os.environ.get("FAULT_ADMIN_USERNAME", ""))
    parser.add_argument("--admin-password", default=os.environ.get("FAULT_ADMIN_PASSWORD", ""))
    parser.add_argument("--image-url", default=os.environ.get("FAULT_IMAGE_URL", ""))
    parser.add_argument("--timeout", type=float, default=15.0)
    parser.add_argument(
        "--expect-mineru",
        choices=["available", "unavailable", "any"],
        default="available",
        help="期望 MinerU 状态；停 parser 后用 unavailable",
    )
    parser.add_argument("--check-llm", action="store_true", help="额外检查 LLM 降级响应")
    parser.add_argument(
        "--require-admin-vault",
        action="store_true",
        help="把 /api/admin/vault/modules 作为必需项（P3B 已部署时使用）",
    )
    parser.add_argument(
        "--expect-vault-sync",
        choices=["up", "down", "any"],
        default="any",
        help="检查手动同步接口：down 时要求 502/503/504",
    )
    parser.add_argument("--out", default="", help="把 JSON 结果写入文件")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.base_url.startswith(("http://", "https://")):
        raise ProbeError("--base-url 必须是 http(s) URL")
    result = run(args)
    text = json.dumps(result, ensure_ascii=False, indent=2)
    print(text)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ProbeError as exc:
        print(f"[probe] {exc}", file=sys.stderr)
        sys.exit(2)
