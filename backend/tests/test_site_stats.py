"""站点公开统计接口：计数口径与无登录访问。"""
import pytest

from app.api.v1.platform.site import reset_site_stats_cache
from app.models.models import ExamPaper, KnowledgePoint, NewsArticle, QuestionBank


@pytest.fixture(autouse=True)
def _clear_site_stats_cache():
    reset_site_stats_cache()
    yield
    reset_site_stats_cache()


def _add_question(db_session, subject_id, type_id, creator_id, *, status=1, audit_status=1):
    row = QuestionBank(
        subject_id=subject_id,
        type_id=type_id,
        question_content="测试题干",
        answer="A",
        creator_id=creator_id,
        status=status,
        audit_status=audit_status,
    )
    db_session.add(row)
    return row


def test_site_stats_counts_only_visible_content(
    client, db_session, test_user, test_subject, test_question_type
):
    # 可见 2 题、下架 1 题、未审核 1 题
    _add_question(db_session, test_subject.subject_id, test_question_type.type_id, test_user.user_id)
    _add_question(db_session, test_subject.subject_id, test_question_type.type_id, test_user.user_id)
    _add_question(
        db_session, test_subject.subject_id, test_question_type.type_id, test_user.user_id,
        status=0,
    )
    _add_question(
        db_session, test_subject.subject_id, test_question_type.type_id, test_user.user_id,
        audit_status=0,
    )

    # 知识点：2 个正常、1 个隐藏
    db_session.add_all([
        KnowledgePoint(point_name="考点A", subject_id=test_subject.subject_id, status=1),
        KnowledgePoint(point_name="考点B", subject_id=test_subject.subject_id, status=None),
        KnowledgePoint(point_name="考点C", subject_id=test_subject.subject_id, status=0),
    ])

    # 新闻：2 条已发布、1 条待审
    db_session.add_all([
        NewsArticle(title="新闻A", url="https://example.com/a", source="test", status=1, review_status="published"),
        NewsArticle(title="新闻B", url="https://example.com/b", source="test", status=1, review_status="published"),
        NewsArticle(title="新闻C", url="https://example.com/c", source="test", status=1, review_status="pending"),
    ])

    # 试卷：1 份已发布、1 份草稿
    db_session.add_all([
        ExamPaper(
            paper_name="已发布卷", paper_code="T-PUB-1", subject_id=test_subject.subject_id,
            composition_method="MANUAL", creator_id=test_user.user_id,
            duration=120, total_score=100, paper_type="PUBLISHED",
        ),
        ExamPaper(
            paper_name="草稿卷", paper_code="T-DRAFT-1", subject_id=test_subject.subject_id,
            composition_method="MANUAL", creator_id=test_user.user_id,
            duration=120, total_score=100, paper_type="DRAFT",
        ),
    ])
    db_session.commit()

    resp = client.get("/api/site/stats")
    assert resp.status_code == 200
    body = resp.json()
    assert body["counts"] == {
        "questions": 2,
        "knowledge_points": 2,
        "news": 2,
        "papers": 1,
    }
    assert isinstance(body["as_of"], str) and body["as_of"]


def test_site_stats_is_public(client):
    resp = client.get("/api/site/stats")
    assert resp.status_code == 200
    body = resp.json()
    assert set(body["counts"]) == {"questions", "knowledge_points", "news", "papers"}
    assert all(isinstance(v, int) for v in body["counts"].values())
