"""客户端 IP 解析（P6，2026-12-03）。

为什么必须单独一层：
P5 之前 `_client_ip()` 无条件相信 `X-Forwarded-For` 的第一段。这带来两个真实问题：

1. **封禁可被绕过**：攻击者每次换一个 XFF 值，block_ip 就永远打不中真实来源；
2. **可以栽赃**：攻击者把 XFF 填成任意第三方 IP，平台就会去封那个无辜 IP。

正确做法是只信任"自己部署的反向代理"：只有当 TCP 对端在
`SEC_TRUSTED_PROXIES`（默认本机 127.0.0.1 / ::1）内时，才从 XFF 链里
从右往左跳过可信代理，取第一个不可信地址作为客户端；否则一律用 TCP 对端地址，
请求头里的 XFF 直接忽略。

生产形态对应关系：
- 裸进程直接暴露 8000（当前）：对端是公网地址 -> 不可信 -> 用真实对端，XFF 无效；
- 本机 nginx 反代：对端 127.0.0.1 -> 可信 -> 取 XFF 中的真实客户端；
- Docker/K8s：把网桥网段加入 `SEC_TRUSTED_PROXIES`（如 `172.16.0.0/12`），
  否则所有请求都会显示为网桥 IP。
"""
from __future__ import annotations

import ipaddress
import os
from functools import lru_cache

DEFAULT_TRUSTED = "127.0.0.1,::1"


def parse_networks(raw: str) -> tuple:
    """把逗号分隔的 IP/CIDR 解析成 network 元组；非法项忽略（配置错误不应打挂服务）。"""
    nets = []
    for part in (raw or "").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            nets.append(ipaddress.ip_network(part, strict=False))
        except ValueError:
            continue
    return tuple(nets)


@lru_cache(maxsize=8)
def _trusted_cached(raw: str) -> tuple:
    return parse_networks(raw)


def trusted_networks() -> tuple:
    raw = (os.environ.get("SEC_TRUSTED_PROXIES", DEFAULT_TRUSTED) or "").strip()
    return _trusted_cached(raw)


def reset_cache() -> None:
    """测试用：环境变量改动后清缓存。"""
    _trusted_cached.cache_clear()


def _norm(raw: str | None) -> str | None:
    """规范化单个地址；容忍 `ip:port`、`[v6]:port`、空白与非法值。"""
    if not raw:
        return None
    value = raw.strip().strip('"')
    if not value:
        return None
    if value.startswith("["):                       # [::1]:1234
        end = value.find("]")
        if end > 0:
            value = value[1:end]
    elif value.count(":") == 1:                     # 1.2.3.4:5678
        host, _, port = value.partition(":")
        if port.isdigit():
            value = host
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return None


def _is_trusted(ip: str, nets: tuple) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(addr in net for net in nets)


def resolve_client_ip(peer: str | None, xff: str | None) -> str:
    """返回可信的客户端 IP。无法判定时返回 `unknown`（调用方不得据此封禁）。"""
    peer_ip = _norm(peer)
    nets = trusted_networks()
    if not peer_ip or not _is_trusted(peer_ip, nets):
        return (peer_ip or "unknown")[:64]
    chain = [p for p in (xff or "").split(",") if p.strip()]
    for candidate in reversed(chain):
        addr = _norm(candidate)
        if addr and not _is_trusted(addr, nets):
            return addr[:64]
    # 整条链都是可信代理（或没有 XFF）：退化为最左端有效地址
    for candidate in chain:
        addr = _norm(candidate)
        if addr:
            return addr[:64]
    return peer_ip[:64]


def from_scope(scope) -> str:
    """ASGI scope 版本（两个安全中间件共用，避免各写一份）。"""
    headers = dict(scope.get("headers") or [])
    xff = headers.get(b"x-forwarded-for")
    client = scope.get("client")
    peer = str(client[0]) if client else None
    return resolve_client_ip(peer, xff.decode("latin-1") if xff else None)
