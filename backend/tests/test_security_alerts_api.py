# -*- coding: utf-8 -*-
"""P4 安全告警 API：列表 / 确认 / 状态，以及权限边界。"""
from datetime import datetime

from app.core.security import create_access_token
from app.models.security_events import SecAlert


def _headers(user):
    token = create_access_token(data={"user_id": user.user_id, "user_no": user.user_no})
    return {"Authorization": f"Bearer {token}"}


def _seed(db_session, n=2, status="open"):
    for i in range(n):
        db_session.add(SecAlert(
            rule_id=f"DET-TEST-{i}", severity="high", title=f"测试告警{i}",
            detail='{"k": 1}', dedup_key=f"DET-TEST-{i}:subject", status=status,
            hit_count=i + 1, first_seen=datetime.now(), last_seen=datetime.now(),
        ))
    db_session.commit()


def test_admin_can_list_and_ack(client, db_session, test_admin):
    _seed(db_session, 2)
    r = client.get("/api/v1/security/alerts", headers=_headers(test_admin))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["count"] == 2
    assert all(a["status"] == "open" for a in body["alerts"])

    alert_id = body["alerts"][0]["alert_id"]
    r = client.post(f"/api/v1/security/alerts/{alert_id}/ack", headers=_headers(test_admin))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "acked"

    # 二次确认应 404（已不是 open）
    r = client.post(f"/api/v1/security/alerts/{alert_id}/ack", headers=_headers(test_admin))
    assert r.status_code == 404

    r = client.get("/api/v1/security/alerts?status=acked", headers=_headers(test_admin))
    assert r.json()["count"] == 1


def test_severity_filter_and_status_endpoint(client, db_session, test_admin):
    _seed(db_session, 1)
    db_session.add(SecAlert(
        rule_id="DET-TEST-LOW", severity="low", title="低危", detail="{}",
        dedup_key="DET-TEST-LOW:x", status="open", hit_count=1,
        first_seen=datetime.now(), last_seen=datetime.now(),
    ))
    db_session.commit()
    r = client.get("/api/v1/security/alerts?severity=low", headers=_headers(test_admin))
    assert r.json()["count"] == 1

    r = client.get("/api/v1/security/status", headers=_headers(test_admin))
    assert r.status_code == 200, r.text
    body = r.json()
    assert "collector" in body and "rows" in body and "rules" in body
    assert body["rows"]["sec_alert"] == 2


def test_non_admin_forbidden_and_anonymous_rejected(client, db_session, test_user):
    _seed(db_session, 1)
    r = client.get("/api/v1/security/alerts")
    assert r.status_code == 401
    r = client.get("/api/v1/security/alerts", headers=_headers(test_user))
    assert r.status_code == 403, r.text
