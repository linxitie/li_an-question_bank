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


def test_review_stats_and_items(client, db_session, admin_headers, auth_headers):
    _seed(db_session)

    stats = client.get("/api/v1/admin/review/stats", headers=admin_headers)
    assert stats.status_code == 200
    data = stats.json()
    assert len(data["trend"]) == 7
    assert sum(day["added"] for day in data["trend"]) == 4
    assert data["pending_ratio"]["total"] == 3
    assert data["performance"]["remaining"] == 3
    assert data["performance"]["estimated_minutes"] == 6

    items = client.get(
        "/api/v1/admin/review/items?type=all&min_ai_score=0&limit=20",
        headers=admin_headers,
    )
    assert items.status_code == 200
    payload = items.json()
    assert payload["total"] == 3
    assert {item["type"] for item in payload["items"]} == {"news", "quote", "job"}

    student = client.get("/api/v1/admin/review/stats", headers=auth_headers)
    assert student.status_code == 403

