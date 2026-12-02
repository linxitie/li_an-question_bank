# -*- coding: utf-8 -*-
"""P5 阻断能力：策略判定、上限、撤销幂等、中间件拦截。

重点不是"能封人"，而是"封错了能立刻解、且封不出一大片"：
- 弱信号规则必须**不动作**（DET-012 新 IP 登录）；
- 所有动作必须有到期时间，且 24h 同主体次数有上限；
- revert 必须幂等（重复调用不报错，状态不变）；
- /health 永不拦截（否则误封后无法健康检查）。
"""
from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core import sec_enforce as E
from app.core.database import Base
from app.core.sec_enforce_middleware import SecurityEnforceMiddleware
from app.models.security_events import SecAction, SecAlert, SecAudit
from app.services import sec_policy as P


@pytest.fixture()
def engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'sec_action.db'}")
    Base.metadata.create_all(
        eng, tables=[SecAction.__table__, SecAlert.__table__, SecAudit.__table__]
    )
    with E._lock:
        E._blocked_ips.clear()
        E._revoked_users.clear()
        E._rate_rules.clear()
        E._rate_hits.clear()
    yield eng
    eng.dispose()


@pytest.fixture(autouse=True)
def limited_mode(monkeypatch):
    monkeypatch.setenv("SEC_ENFORCE_MODE", "limited")
    # 中间件的被拦截审计走全局采集队列；单测没有全局库表，关掉即可
    # （sec_enforce 自己的 _audit 直写传入的 engine，仍会被覆盖）。
    monkeypatch.setenv("SEC_EVENTS_ENABLED", "0")


def _block_spec(target="9.9.9.9", rule="DET-2026-001", duration=600):
    return {
        "action_type": "block_ip", "target_kind": "ip", "target_value": target,
        "rule_id": rule, "severity": "high", "duration_s": duration,
        "detail": {"hits": 40},
    }


# ------------------------------- 策略判定 -------------------------------

def test_decide_weak_signal_never_acts():
    alert = {"alert_id": 1, "rule_id": "DET-2026-012", "severity": "high",
             "dedup_key": "DET-2026-012:7", "detail": '{"hits": 1}'}
    assert P.decide(alert) is None


def test_decide_medium_severity_never_acts():
    alert = {"alert_id": 1, "rule_id": "DET-2026-001", "severity": "medium",
             "dedup_key": "DET-2026-001:1.1.1.1", "detail": '{"hits": 40}'}
    assert P.decide(alert) is None


def test_decide_system_subject_never_acts():
    alert = {"alert_id": 1, "rule_id": "DET-2026-009", "severity": "critical",
             "dedup_key": "DET-2026-009:system", "detail": "{}"}
    assert P.decide(alert) is None


def test_decide_login_flood_starts_with_rate_limit():
    alert = {"alert_id": 1, "rule_id": "DET-2026-001", "severity": "high",
             "dedup_key": "DET-2026-001:1.1.1.1", "detail": '{"hits": 40}'}
    spec = P.decide(alert)
    assert spec["action_type"] == "rate_limit"
    assert spec["scope"] == "/api/v1/auth/login"
    assert spec["limit"] == 30


def test_decide_login_flood_escalates_to_block():
    alert = {"alert_id": 1, "rule_id": "DET-2026-001", "severity": "high",
             "dedup_key": "DET-2026-001:1.1.1.1", "detail": '{"hits": 120}'}
    spec = P.decide(alert)
    assert spec["action_type"] == "block_ip"
    assert spec["duration_s"] == 900


def test_decide_probe_escalates_only_with_ratio_and_total():
    low = {"alert_id": 1, "rule_id": "DET-2026-007", "severity": "medium",
           "dedup_key": "DET-2026-007:2.2.2.2", "detail": '{"hits": 20, "total": 100}'}
    assert P.decide(low) is None  # medium 不是可动作严重度
    high = {"alert_id": 2, "rule_id": "DET-2026-007", "severity": "high",
            "dedup_key": "DET-2026-007:2.2.2.2", "detail": '{"hits": 40, "total": 60}'}
    assert P.decide(high)["action_type"] == "block_ip"


# ------------------------------- 执行器 -------------------------------

def test_apply_blocks_and_revert_is_idempotent(engine):
    out = E.apply_action(engine, _block_spec(), actor="test")
    assert out["status"] == "active"
    verdict = E.check_request("9.9.9.9", None, "/api/v1/questions")
    assert verdict and verdict["kind"] == "block_ip"

    assert E.revert_action(engine, out["action_id"], reason="oops")["changed"] is True
    assert E.check_request("9.9.9.9", None, "/api/v1/questions") is None
    again = E.revert_action(engine, out["action_id"], reason="oops again")
    assert again["changed"] is False and again["status"] == "reverted"


def test_duration_and_target_validation(engine):
    with pytest.raises(ValueError):
        E.apply_action(engine, _block_spec(duration=30), actor="test")
    with pytest.raises(ValueError):
        E.apply_action(engine, _block_spec(duration=7200), actor="test")
    bad = _block_spec()
    bad["target_value"] = "  "
    with pytest.raises(ValueError):
        E.apply_action(engine, bad, actor="test")


def test_off_mode_refuses_to_block(engine, monkeypatch):
    monkeypatch.setenv("SEC_ENFORCE_MODE", "off")
    with pytest.raises(ValueError):
        E.apply_action(engine, _block_spec(), actor="test")
    assert E.check_request("9.9.9.9", None, "/api/x") is None


def test_same_subject_action_cap(engine):
    for i in range(3):
        spec = _block_spec(rule=f"DET-TEST-{i}")
        E.apply_action(engine, spec, actor="test")
    with pytest.raises(ValueError):
        E.apply_action(engine, _block_spec(rule="DET-TEST-OVER"), actor="test")


def test_rate_limit_triggers_429_after_limit(engine):
    spec = {"action_type": "rate_limit", "target_kind": "ip", "target_value": "8.8.8.8",
            "rule_id": "DET-2026-001", "severity": "high", "duration_s": 600,
            "scope": "/api/v1/auth/login", "limit": 2, "window_s": 60}
    E.apply_action(engine, spec, actor="test")
    assert E.check_request("8.8.8.8", None, "/api/v1/auth/login") is None
    assert E.check_request("8.8.8.8", None, "/api/v1/auth/login") is None
    verdict = E.check_request("8.8.8.8", None, "/api/v1/auth/login")
    assert verdict and verdict["kind"] == "rate_limit"
    # 作用域外不受影响
    assert E.check_request("8.8.8.8", None, "/api/v1/news") is None


def test_expired_action_is_dropped(engine):
    spec = _block_spec(duration=60)
    out = E.apply_action(engine, spec, actor="test")
    with engine.begin() as conn:
        conn.execute(text("UPDATE sec_action SET expires_at = :t WHERE action_id = :aid"),
                     {"t": datetime(2020, 1, 1), "aid": out["action_id"]})
    E.load_active(engine, force=True)
    assert E.check_request("9.9.9.9", None, "/api/x") is None
    assert E.expire_due(engine) == 1


# ------------------------------- 中间件 -------------------------------

def _tiny_app() -> FastAPI:
    app = FastAPI()

    @app.get("/api/hello")
    def hello():
        return {"ok": True}

    @app.get("/health")
    def health():
        return {"status": "ok"}

    app.add_middleware(SecurityEnforceMiddleware)
    return app


def test_middleware_blocks_and_skips_health(engine):
    E.apply_action(engine, _block_spec(), actor="test")
    client = TestClient(_tiny_app())
    r = client.get("/api/hello", headers={"X-Forwarded-For": "9.9.9.9"})
    assert r.status_code == 403
    assert r.json()["code"] == "SEC_BLOCKED"
    assert r.headers["Retry-After"]
    # 健康检查永不拦截
    assert client.get("/health", headers={"X-Forwarded-For": "9.9.9.9"}).status_code == 200
    # 其他来源不受影响
    assert client.get("/api/hello", headers={"X-Forwarded-For": "7.7.7.7"}).status_code == 200


def test_force_logout_returns_401(engine):
    spec = {"action_type": "force_logout", "target_kind": "user", "target_value": "42",
            "rule_id": "manual", "severity": "high", "duration_s": 600}
    E.apply_action(engine, spec, actor="test")
    assert E.check_request("1.1.1.1", 42, "/api/x")["kind"] == "force_logout"


# ------------------------------- 策略→动作 -------------------------------

def _seed_alert(engine, dedup="DET-2026-001:1.1.1.1", hits=40):
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO sec_alert (rule_id, severity, title, detail, dedup_key, "
                 "status, hit_count, first_seen, last_seen) VALUES "
                 "('DET-2026-001', 'high', '撞库', :d, :k, 'open', 1, :t, :t)"),
            {"d": '{"hits": %d}' % hits, "k": dedup, "t": datetime.now()},
        )


def test_propose_dry_run_only_observes(engine, monkeypatch):
    monkeypatch.setenv("SEC_ENFORCE_MODE", "dry_run")
    _seed_alert(engine)
    result = P.propose_from_alerts(engine)
    assert result["observed"] == 1 and result["applied"] == 0
    assert E.check_request("1.1.1.1", None, "/api/x") is None
    with engine.connect() as conn:
        assert conn.execute(text("SELECT status FROM sec_action")).scalar() == "observed"


def test_propose_limited_applies_and_dedups(engine):
    _seed_alert(engine)
    first = P.propose_from_alerts(engine)
    assert first["applied"] == 1
    with engine.connect() as conn:
        row = conn.execute(text("SELECT action_type, target_value, status FROM sec_action")).first()
    assert tuple(row) == ("rate_limit", "1.1.1.1", "active")
    # 限流是"超过窗口次数才 429"，不是一上来就拦
    assert E.check_request("1.1.1.1", None, "/api/v1/auth/login") is None
    second = P.propose_from_alerts(engine)
    assert second["applied"] == 0  # 已有 live action，不重复生成
