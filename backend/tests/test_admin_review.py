"""管理端审核中心待审数量 API 测试。"""

from datetime import datetime

from app.models.models import EssayQuote, NewsArticle, RecruitmentInfo


def _seed(db):
    db.add_all(
        [
            NewsArticle(
                title="待审新闻",
                url="https://example.com/news/pending",
                source="test",
                content="正文" * 20,
                review_status="pending",
                status=0,
                create_time=datetime.now(),
            ),
            NewsArticle(
                title="已发布新闻",
                url="https://example.com/news/published",
                source="test",
                content="正文" * 20,
                review_status="published",
                status=1,
                create_time=datetime.now(),
            ),
            EssayQuote(
                content="待审金句",
                review_status="pending",
                status=0,
                create_time=datetime.now(),
            ),
            RecruitmentInfo(
                title="待审招考",
                parse_status="pending",
                status=1,
                create_time=datetime.now(),
            ),
        ]
    )
    db.commit()


def test_pending_count_admin(client, db_session, admin_headers):
    _seed(db_session)

    response = client.get("/api/admin/review/pending-count", headers=admin_headers)

    assert response.status_code == 200
    assert response.json() == {
        "news": 1,
        "quotes": 1,
        "jobs": 1,
        "total": 3,
        "today_new": 3,
    }


def test_pending_count_rejects_student(client, db_session, auth_headers):
    response = client.get("/api/admin/review/pending-count", headers=auth_headers)
    assert response.status_code == 403
