# -*- coding: utf-8 -*-
"""P6 加固：可信 IP、并发限流精确性、登录精准闸门、重载不丢计数。"""
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import create_engine

from app.core import client_ip, sec_enforce as E
from app.core.database import Base
from app.models.security_events import SecAction, SecAlert, SecAudit


@pytest.fixture(autouse=True)
def clean_state(monkeypatch):
    monkeypatch.setenv("SEC_ENFORCE_MODE", "limited")
    monkeypatch.delenv("SEC_ENFORCE_ALLOW_IPS", raising=False)
    client_ip.reset_cache()
    E._allowed_cached.cache_clear()
    with E._lock:
        E._blocked_ips.clear()
        E._revoked_users.clear()
        E._rate_rules.clear()
        E._rate_hits.clear()
        E._login_failures.clear()
        E._login_pruned_at = 0.0
        E._next_prune = 0.0
    yield
    with E._lock:
        E._blocked_ips.clear()
        E._revoked_users.clear()
        E._rate_rules.clear()
        E._rate_hits.clear()
        E._login_failures.clear()


@pytest.fixture()
def engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'p6.db'}")
    Base.metadata.create_all(eng, tables=[SecAction.__table__, SecAlert.__table__, SecAudit.__table__])
    yield eng
    eng.dispose()


# ------------------------------ 可信 IP ------------------------------

def test_xff_from_untrusted_peer_is_ignored():
    # 公网直连：请求头可任意伪造，必须用 TCP 对端
    assert client_ip.resolve_client_ip("203.0.113.9", "1.2.3.4") == "203.0.113.9"


def test_xff_from_trusted_proxy_is_honored():
    assert client_ip.resolve_client_ip("127.0.0.1", "198.51.100.7, 127.0.0.1") == "198.51.100.7"


def test_xff_chain_skips_trusted_hops(monkeypatch):
    monkeypatch.setenv("SEC_TRUSTED_PROXIES", "127.0.0.1,10.0.0.0/8")
    client_ip.reset_cache()
    # 右侧 10.1.2.3 是内网代理，真正客户端是 6.6.6.6
    assert client_ip.resolve_client_ip("127.0.0.1", "6.6.6.6, 10.1.2.3") == "6.6.6.6"


def test_garbage_peer_is_unknown():
    assert client_ip.resolve_client_ip("testclient", None) == "unknown"
    assert client_ip.resolve_client_ip(None, "1.2.3.4") == "unknown"


def test_untrusted_xff_cannot_frame_third_party():
    # 攻击者把 XFF 填成受害者 IP，对端不可信 -> 仍然只认攻击者真实地址
    assert client_ip.resolve_client_ip("203.0.113.9", "8.8.8.8") == "203.0.113.9"


# ------------------------------ 并发限流 ------------------------------

def test_rate_limit_is_exact_under_concurrency():
    E._rate_rules = [{"action_id": 1, "key": "5.5.5.5", "kind": "ip",
                      "limit": 30, "window_s": 60, "scope": "/api", "retry": 60}]
    with ThreadPoolExecutor(max_workers=32) as pool:
        results = list(pool.map(
            lambda _: E.check_request("5.5.5.5", None, "/api/x"), range(200)))
    assert sum(1 for r in results if r is None) == 30
    limited = [r for r in results if r is not None]
    assert len(limited) == 170
    assert all(r["kind"] == "rate_limit" for r in limited)


def test_expired_block_never_applies_before_prune():
    with E._lock:
        E._blocked_ips["9.9.9.9"] = time.time() - 1
        E._next_prune = time.time() + 3600   # 故意不清理
    assert E.check_request("9.9.9.9", None, "/api/x") is None


def test_load_active_keeps_rate_counters(engine):
    out = E.apply_action(engine, {
        "action_type": "rate_limit", "target_kind": "ip", "target_value": "7.7.7.7",
        "rule_id": "DET-TEST", "severity": "high", "duration_s": 600,
        "scope": "/api", "limit": 3, "window_s": 60,
    }, actor="test")
    assert out["status"] == "active"
    assert E.check_request("7.7.7.7", None, "/api/a") is None
    assert E.check_request("7.7.7.7", None, "/api/a") is None
    # 模拟 60 秒节拍的 force 重载：计数不得清零
    E.load_active(engine, force=True)
    assert E.check_request("7.7.7.7", None, "/api/a") is None
    verdict = E.check_request("7.7.7.7", None, "/api/a")
    assert verdict and verdict["kind"] == "rate_limit"


# ------------------------------ 登录闸门 ------------------------------

def test_login_pair_guard_blocks_only_same_ip_and_account():
    for _ in range(E.LOGIN_PAIR_LIMIT):
        assert E.begin_login("1.2.3.4", "bob") == 0
    assert E.begin_login("1.2.3.4", "bob") == E.LOGIN_LOCK_S
    # 换 IP / 换账号都不受影响（精准，不误伤 NAT）
    assert E.begin_login("1.2.3.5", "bob") == 0
    assert E.begin_login("1.2.3.4", "alice") == 0
    E.clear_login_failures("1.2.3.4", "bob")
    assert E.begin_login("1.2.3.4", "bob") == 0


def test_login_pair_guard_is_exact_under_concurrency():
    # 30 个并发尝试，同一 (IP, 账号) 必须恰好放行 10 个 —— 这是 P5「先查后加」做不到的
    with ThreadPoolExecutor(max_workers=30) as pool:
        results = list(pool.map(
            lambda _: E.begin_login("4.4.4.4", "bob"), range(30)))
    assert results.count(0) == E.LOGIN_PAIR_LIMIT
    assert results.count(E.LOGIN_LOCK_S) == 30 - E.LOGIN_PAIR_LIMIT


def test_login_ip_guard_catches_distributed_usernames():
    for i in range(E.LOGIN_IP_LIMIT):
        E.record_login_failure("2.2.2.2", f"user{i}")
    assert E.login_retry_after("2.2.2.2", "anyone") == E.LOGIN_LOCK_S
    assert E.login_retry_after("2.2.2.3", "anyone") == 0


def test_login_guard_disabled_in_off_mode(monkeypatch):
    monkeypatch.setenv("SEC_ENFORCE_MODE", "off")
    for _ in range(50):
        assert E.begin_login("3.3.3.3", "bob") == 0
    assert E.login_retry_after("3.3.3.3", "bob") == 0


def test_allowlist_exempts_known_egress(monkeypatch):
    monkeypatch.setenv("SEC_ENFORCE_ALLOW_IPS", "10.10.0.0/16")
    E._allowed_cached.cache_clear()
    for _ in range(50):
        assert E.begin_login("10.10.1.2", "bob") == 0
    assert E.login_retry_after("10.10.1.2", "bob") == 0
    with E._lock:
        E._blocked_ips["10.10.1.2"] = time.time() + 600
    assert E.check_request("10.10.1.2", None, "/api/x") is None


def test_login_throttled_error_forwards_retry_after_header():
    # 生产实测发现裸 HTTPException 的 headers 会被全局处理器丢弃；
    # 这里锁住「429 必须带 Retry-After」这一契约。
    from app.core.exceptions import LoginThrottledError
    exc = LoginThrottledError(300)
    assert exc.status_code == 429
    assert exc.code == "LOGIN_THROTTLED"
    assert exc.details["retry_after"] == 300
    assert exc.headers["Retry-After"] == "300"

def test_jwt_lookup_only_when_needed():
    assert E.needs_user_lookup() is False
    E._rate_rules = [{"action_id": 2, "key": "7", "kind": "user",
                      "limit": 10, "window_s": 60, "scope": "/api", "retry": 60}]
    assert E.needs_user_lookup() is True
