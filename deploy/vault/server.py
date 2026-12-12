# -*- coding: utf-8 -*-
"""vault-sync 控制面：只在内网 app 网络暴露 8090。

后端管理页通过它触发同步/审批/回滚；定时循环由容器 CMD 负责。
"""
from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .manifest import load_sources
from .registry import load_registry
from .sync import approve_staging, rollback, status, sync_all, sync_source

HOST = os.getenv("VAULT_SYNC_HOST", "0.0.0.0")
PORT = int(os.getenv("VAULT_SYNC_PORT", "8090"))
VAULT_ROOT = Path(os.getenv("VAULT_ROOT", "/vaults"))
SOURCES = Path(os.getenv("VAULT_SOURCES", "/app/deploy/vault-sources.yaml"))
REGISTRY_PATH = Path(os.getenv("VAULT_REGISTRY", "/app/deploy/vault/modules.yaml"))
CONTROL_TOKEN = os.getenv("VAULT_SYNC_CONTROL_TOKEN", "")
# 与后端配置键同名：成员仓库可能放 GitHub，也可能放 Gitee；不能写死 github.com。
ALLOWED_HOSTS = tuple(
    host.strip()
    for host in os.getenv("VAULT_SYNC_ALLOWED_HOSTS", "github.com").split(",")
    if host.strip()
) or ("github.com",)
LOCK = threading.Lock()


def _registry():
    return load_registry(REGISTRY_PATH)


class Handler(BaseHTTPRequestHandler):
    server_version = "liankao-vault-sync/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:  # 只留一行摘要，避免 token 泄漏
        print(f"[vault-sync] {self.address_string()} {fmt % args}", flush=True)

    def _send(self, code: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        if not CONTROL_TOKEN:
            return True
        return self.headers.get("X-Vault-Token", "") == CONTROL_TOKEN

    def _body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        if length > 1_000_000:
            raise ValueError("请求体过大")
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            return self._send(200, {"ok": True})
        if self.path == "/status":
            try:
                with LOCK:
                    registry = _registry()
                    rows = [status(module, VAULT_ROOT) for module in registry.modules]
                return self._send(200, {"items": rows})
            except Exception as exc:  # noqa: BLE001
                return self._send(500, {"error": str(exc)})
        return self._send(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if not self._authorized():
            return self._send(403, {"error": "forbidden"})
        try:
            body = self._body()
        except (ValueError, json.JSONDecodeError) as exc:
            return self._send(400, {"error": str(exc)})
        try:
            with LOCK:
                if self.path == "/sync":
                    result = self._sync(body)
                elif self.path == "/rollback":
                    module = str(body.get("module") or "")
                    result = rollback(module, VAULT_ROOT, sha=str(body.get("sha") or ""))
                elif self.path == "/approve":
                    module = str(body.get("module") or "")
                    result = approve_staging(
                        module=module,
                        sha=str(body.get("sha") or ""),
                        vault_root=VAULT_ROOT,
                        registry=_registry(),
                        operator=str(body.get("operator") or "admin"),
                    )
                else:
                    return self._send(404, {"error": "not found"})
            return self._send(200, result)
        except Exception as exc:  # noqa: BLE001
            return self._send(400, {"error": str(exc)})

    def _sync(self, body: dict[str, Any]) -> dict[str, Any]:
        module = str(body.get("module") or "")
        registry = _registry()
        if not module:
            rows = sync_all(
                vault_root=VAULT_ROOT,
                sources_file=SOURCES,
                registry=registry,
                allowed_hosts=ALLOWED_HOSTS,
            )
            return {"items": rows}
        sources = load_sources(SOURCES, registry, allowed_hosts=ALLOWED_HOSTS)
        for source in sources:
            if source["module"] == module:
                return sync_source(source, vault_root=VAULT_ROOT, registry=registry)
        raise RuntimeError(f"未配置模块：{module}")


def _periodic_sync() -> None:
    interval = max(60, int(os.getenv("VAULT_SYNC_INTERVAL_SECONDS", "900")))
    while True:
        threading.Event().wait(interval)
        try:
            with LOCK:
                rows = sync_all(
                    vault_root=VAULT_ROOT,
                    sources_file=SOURCES,
                    registry=_registry(),
                    allowed_hosts=ALLOWED_HOSTS,
                )
            print(f"[vault-sync] periodic sync: {json.dumps(rows, ensure_ascii=False)[:500]}", flush=True)
        except Exception as exc:  # noqa: BLE001
            print(f"[vault-sync] periodic sync failed: {exc}", flush=True)


def main() -> None:
    VAULT_ROOT.mkdir(parents=True, exist_ok=True)
    threading.Thread(target=_periodic_sync, name="periodic-sync", daemon=True).start()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"[vault-sync] listening {HOST}:{PORT} root={VAULT_ROOT}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
