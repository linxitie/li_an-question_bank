#!/usr/bin/env python3
"""P5 API 契约检查：核心端点必须存在，可选对运行中实例做只读探测。

设计意图：
- 全量 343 端点里很多会写数据，不能拿生产库当测试库；
- 这里锁定“缺了就说明系统不可用”的核心契约，其余端点由
  backend/tests/test_api_surface.py 做静态基线守卫；
- 只用标准库，容器内外都能跑。

退出码：0=通过；1=契约缺失/探测失败；2=参数或导入错误。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

def _find_backend() -> Path:
    """兼容“从仓库跑”和“用 stdin 注入容器跑”两种方式。"""
    override = os.environ.get("API_CONTRACT_BACKEND")
    if override:
        return Path(override)
    here = Path(__file__).resolve()
    repo_root = here.parents[2] if len(here.parents) > 2 else Path("/")
    candidates = [repo_root / "backend", Path("/app")]
    for candidate in candidates:
        if (candidate / "main.py").exists():
            return candidate
    return repo_root / "backend"


ROOT = Path(__file__).resolve().parents[2] if len(Path(__file__).resolve().parents) > 2 else Path("/")
BACKEND = _find_backend()

# 这组端点是“最小可用系统”的契约：少了任何一个，登录、题库、考试或管理台就会断。
CRITICAL: List[Tuple[str, str]] = [
    ("GET", "/health"),
    ("POST", "/api/auth/login"),
    ("GET", "/api/questions/"),
    ("GET", "/api/exams/list"),
    ("POST", "/api/exams/start"),
    ("POST", "/api/exams/{exam_id}/submit"),
    ("GET", "/api/admin/dashboard"),
    ("GET", "/api/teacher/dashboard"),
    ("GET", "/api/badge-packs/"),
    ("GET", "/api/admin/vault/modules"),
]

PARAM_RE = re.compile(r"\{[^}]+\}")


def normalize(path: str) -> str:
    """把 FastAPI 的 {param} 与路径尾斜杠归一，避免框架版本差异造成假失败。"""
    path = PARAM_RE.sub("{param}", path)
    if path != "/" and path.endswith("/"):
        path = path[:-1]
    return path


def collect_routes() -> List[Tuple[str, str]]:
    sys.path.insert(0, str(BACKEND))
    from app.main import app  # type: ignore

    # 新版 FastAPI 的 include_router 是惰性的（app.routes 里是 _IncludedRouter），
    # 直接遍历 app.routes 会漏掉全部业务路由；OpenAPI 才能拿到展开后的真实路径。
    schema = app.openapi()
    rows: List[Tuple[str, str]] = []
    for path, operations in schema.get("paths", {}).items():
        for method in operations:
            if method.upper() in {"HEAD", "OPTIONS"}:
                continue
            rows.append((method.upper(), normalize(path)))
    return rows


def static_check() -> Dict[str, Any]:
    routes = collect_routes()
    available = set(routes)
    missing = [
        {"method": method, "path": path}
        for method, path in CRITICAL
        if (method, normalize(path)) not in available
    ]
    return {
        "schema": "liankao-api-contract-v1",
        "mode": "static",
        "route_count": len(routes),
        "critical_count": len(CRITICAL),
        "missing": missing,
        "ok": not missing,
    }


def http_json(
    base_url: str,
    method: str,
    path: str,
    token: Optional[str] = None,
    form: Optional[Dict[str, str]] = None,
) -> Tuple[Optional[int], Any]:
    data = None
    headers = {"Accept": "application/json"}
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(base_url.rstrip("/") + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = resp.read().decode("utf-8", "replace")
            return resp.status, _parse(body)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        return exc.code, _parse(body)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return None, {"error": str(exc)}


def _parse(body: str) -> Any:
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return {"_raw": body[:200]}


def live_check(base_url: str, username: str, password: str) -> Dict[str, Any]:
    checks: List[Dict[str, Any]] = []

    def add(name: str, ok: bool, status: Optional[int], detail: Any = None) -> None:
        checks.append({"name": name, "ok": ok, "status": status, "detail": detail})

    status, payload = http_json(base_url, "GET", "/health")
    add("health", status == 200, status, None if status == 200 else payload)

    status, payload = http_json(base_url, "GET", "/api/questions/?page=1&page_size=1")
    total = payload.get("total") if isinstance(payload, dict) else None
    add("questions_public", status == 200 and isinstance(total, int), status, {"total": total})

    token = None
    if username and password:
        status, payload = http_json(
            base_url,
            "POST",
            "/api/auth/login",
            form={"username": username, "password": password, "client_type": "web"},
        )
        token = payload.get("access_token") or payload.get("token") if isinstance(payload, dict) else None
        add("login", status == 200 and bool(token), status, None if token else payload)

    if token:
        for name, path in (
            ("exams", "/api/exams/list"),
            ("practice", "/api/practice/stats-card"),
        ):
            status, payload = http_json(base_url, "GET", path, token=token)
            add(name, status == 200, status, None if status == 200 else payload)

    failed = [row["name"] for row in checks if not row["ok"]]
    return {
        "schema": "liankao-api-contract-v1",
        "mode": "live",
        "base_url": base_url,
        "checks": checks,
        "failed": failed,
        "ok": not failed,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="P5 核心 API 契约检查")
    parser.add_argument("--base-url", default=os.environ.get("SMOKE_BASE_URL", ""))
    parser.add_argument("--username", default=os.environ.get("SMOKE_USERNAME", ""))
    parser.add_argument("--password", default=os.environ.get("SMOKE_PASSWORD", ""))
    parser.add_argument("--out", default="")
    args = parser.parse_args()

    try:
        result = (
            live_check(args.base_url, args.username, args.password)
            if args.base_url
            else static_check()
        )
    except Exception as exc:  # 导入失败也要给出可读原因，而不是堆栈刷屏
        print(f"[api-contract] 检查失败: {exc}", file=sys.stderr)
        return 2

    text = json.dumps(result, ensure_ascii=False, indent=2)
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
