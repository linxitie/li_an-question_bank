# -*- coding: utf-8 -*-
"""复核原因与人工结论的单元测试（v1.1 T1）。

覆盖三件最容易回归的事：
1. 原因必须能结构化成稳定 code，而不是只存中文；
2. blocker 不能被批量「确认已处理」洗白；
3. 人工确认后再体检，不因无关原因被翻回 pending。
"""
import json

from app.models.models import QuestionBank
from app.services import content_gaps, review_rules


def _q(**kw):
    base = dict(
        subject_id=1,
        type_id=1,
        question_content="下列哪项正确？",
        options=json.dumps([
            {"key": "A", "value": "甲"}, {"key": "B", "value": "乙"},
            {"key": "C", "value": "丙"}, {"key": "D", "value": "丁"},
        ], ensure_ascii=False),
        answer="A",
        answer_analysis="解析" * 10,
        creator_id=1,
    )
    base.update(kw)
    return QuestionBank(**base)


def test_complete_question_has_no_reason():
    result = review_rules.evaluate(_q())
    assert result["need_review"] is False
    assert result["level"] == "none"


def test_placeholder_answer_and_analysis_levels():
    result = review_rules.evaluate(_q(answer="待补充", answer_analysis=""))
    codes = {r["code"] for r in result["reasons"]}
    assert {"ANSWER_PLACEHOLDER", "ANALYSIS_MISSING"} <= codes
    assert result["level"] == "blocker"


def test_empty_answer_is_missing_not_placeholder():
    result = review_rules.evaluate(_q(answer=""))
    codes = {r["code"] for r in result["reasons"]}
    assert "ANSWER_MISSING" in codes
    assert "ANSWER_PLACEHOLDER" not in codes


def test_serialize_and_legacy_label_roundtrip():
    result = review_rules.evaluate(_q(answer=""))
    raw = review_rules.serialize(result["reasons"])
    back = review_rules.deserialize(raw)
    assert {r["code"] for r in back} == {r["code"] for r in result["reasons"]}
    legacy = review_rules.deserialize(["答案缺失", "解析缺失"])
    assert {r["code"] for r in legacy} == {"ANSWER_MISSING", "ANALYSIS_MISSING"}
    # 单个字符串不能被按字符拆解（旧前端/直接调用可能传字符串）
    assert review_rules.labels_to_codes("答案缺失") == ["ANSWER_MISSING"]


def test_apply_keeps_confirmed_status_when_clean():
    q = _q(need_review=0, review_status="confirmed")
    review_rules.apply_to_question(q)
    assert q.need_review == 0
    assert q.review_status == "confirmed"


def test_apply_returns_to_pending_when_new_gap():
    q = _q(need_review=0, review_status="confirmed", answer="")
    review_rules.apply_to_question(q)
    assert q.need_review == 1
    assert q.review_status == "pending"


def test_content_gaps_need_review_kind():
    q = _q(need_review=1, review_status="pending", answer="")
    q.review_reasons = review_rules.serialize(review_rules.evaluate(q)["reasons"])
    q.review_level = "blocker"
    res = content_gaps.check_question(q)
    assert "need_review" in res["kinds"]
    assert res["review_reasons"]


def test_batch_confirm_rejects_blocker(db_session):
    q = _q(answer="", need_review=1, review_status="pending")
    db_session.add(q)
    db_session.commit()
    out = content_gaps.apply_review_action(db_session, [q.question_id], "confirm", user_id=1)
    assert out["updated"] == []
    assert out["blockers"][0]["question_id"] == q.question_id
    db_session.refresh(q)
    assert q.need_review == 1
    assert q.review_status == "pending"


def test_batch_misjudge_accepts_blocker(db_session):
    q = _q(answer="", need_review=1, review_status="pending")
    db_session.add(q)
    db_session.commit()
    out = content_gaps.apply_review_action(db_session, [q.question_id], "misjudge", user_id=2, note="误报")
    assert out["updated"] == [q.question_id]
    db_session.refresh(q)
    assert q.need_review == 0
    assert q.review_status == "misjudged"
    assert q.review_note == "误报"

def test_batch_recheck_recomputes_and_logs(db_session):
    from app.models.models import SysOperationLog

    q = _q(answer="", need_review=1, review_status="pending")
    db_session.add(q)
    db_session.commit()
    out = content_gaps.apply_review_action(db_session, [q.question_id], "recheck", user_id=3)
    assert out["updated"] == [q.question_id]
    db_session.refresh(q)
    assert q.need_review == 1
    assert q.review_status == "pending"
    codes = {x.get("code") for x in review_rules.deserialize(q.review_reasons)}
    assert "ANSWER_MISSING" in codes
    log = db_session.query(SysOperationLog).filter(
        SysOperationLog.operation_type == "question.review.recheck"
    ).one()
    assert log.user_id == 3


def test_review_api_rejects_blocker(client, db_session, teacher_headers):
    q = _q(answer="", need_review=1, review_status="pending")
    db_session.add(q)
    db_session.commit()
    res = client.post(
        "/api/content-gaps/review/batch",
        json={"ids": [q.question_id], "action": "confirm"},
        headers=teacher_headers,
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["updated"] == []
    assert body["blockers"][0]["question_id"] == q.question_id


def test_review_api_accepts_warn(client, db_session, teacher_headers):
    q = _q(answer_analysis="", need_review=1, review_status="pending")
    q.review_reasons = review_rules.serialize(review_rules.evaluate(q)["reasons"])
    q.review_level = "warn"
    db_session.add(q)
    db_session.commit()
    res = client.post(
        "/api/content-gaps/review/batch",
        json={"ids": [q.question_id], "action": "confirm"},
        headers=teacher_headers,
    )
    assert res.status_code == 200, res.text
    assert res.json()["updated"] == [q.question_id]
    db_session.refresh(q)
    assert q.review_status == "confirmed"

