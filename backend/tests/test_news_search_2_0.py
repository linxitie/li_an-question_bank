"""每日新闻2.0组合搜索 API 回归测试。"""

from app.models.models import NewsArticle


def _seed(db):
    news = NewsArticle(
        title="广东公安部署打击电信网络诈骗",
        url="https://example.com/news/search-1",
        source="mps",
        category="公安要闻",
        business_category="公安要闻",
        region="广东",
        region_level="province",
        summary="广东公安部署反诈工作。",
        ai_summary="广东公安部署打击电信网络诈骗专项行动。",
        ai_exam_points='["打击电信网络诈骗", "基层治理"]',
        content="广东省公安厅部署打击治理电信网络诈骗工作。" * 5,
        status=1,
        review_status="published",
    )
    db.add(news)
    db.commit()
    db.refresh(news)
    return news


def test_search_matches_ai_summary_and_exam_points(client, db_session):
    news = _seed(db_session)

    response = client.get("/api/news/search", params={"keyword": "电信网络诈骗"})
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    item = body["items"][0]
    assert item["id"] == news.news_id
    assert "ai_summary" in item["match_fields"]
    assert item["business_category"] == "公安要闻"
    assert item["region"] == "广东"


def test_search_combines_business_and_region(client, db_session):
    _seed(db_session)

    response = client.get(
        "/api/news/search",
        params={"keyword": "反诈", "business_category": "公安要闻", "region": "广东"},
    )
    assert response.status_code == 200
    assert response.json()["total"] == 1

    empty = client.get(
        "/api/news/search",
        params={"keyword": "反诈", "business_category": "政策文件"},
    )
    assert empty.status_code == 200
    assert empty.json()["total"] == 0


def test_search_matches_source(client, db_session):
    _seed(db_session)
    response = client.get("/api/news/search", params={"keyword": "mps"})
    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert "source" in response.json()["items"][0]["match_fields"]
