"""每日新闻2.0 Step5：个人金句、相关题目、热门专题。"""

import json

from app.models.models import NewsArticle


def _news(db, nid: int, title: str, points: str = "[]"):
    news = NewsArticle(
        news_id=nid,
        title=title,
        url=f"https://example.com/news/step5-{nid}",
        source="mps",
        category="公安要闻",
        business_category="公安要闻",
        region="广东",
        region_level="province",
        summary="摘要",
        ai_summary="AI 摘要",
        ai_exam_points=points,
        ai_entities=json.dumps([{"type": "policy", "name": "打击电信网络诈骗"}], ensure_ascii=False),
        content="正文" * 30,
        status=1,
        review_status="published",
    )
    db.add(news)
    db.commit()
    db.refresh(news)
    return news


def test_personal_quote_clip_and_markdown(client, db_session, auth_headers):
    news = _news(db_session, 5001, "广东公安部署反诈工作")

    response = client.post(
        f"/api/news/{news.news_id}/quote-clips",
        headers=auth_headers,
        json={"quote_text": "坚持打防并举，守护群众钱袋子", "note": "申论可用"},
    )
    assert response.status_code == 200
    clip_id = response.json()["clip_id"]

    listing = client.get("/api/news/quote-clips", headers=auth_headers)
    assert listing.status_code == 200
    assert listing.json()["items"][0]["quote_text"].startswith("坚持打防并举")

    markdown = client.get(f"/api/news/quote-clips/{clip_id}/markdown", headers=auth_headers)
    assert markdown.status_code == 200
    assert "坚持打防并举" in markdown.text
    assert "text/markdown" in markdown.headers["content-type"]


def test_related_questions_never_fabricates(client, db_session):
    news = _news(db_session, 5002, "没有考点的新闻", points="[]")
    response = client.get(f"/api/news/{news.news_id}/related-questions")
    assert response.status_code == 200
    assert response.json() == {"total": 0, "items": []}


def test_topics_aggregate_real_entities(client, db_session):
    _news(db_session, 5003, "新闻一")
    _news(db_session, 5004, "新闻二")
    response = client.get("/api/news/topics")
    assert response.status_code == 200
    topics = response.json()["topics"]
    assert any(item["name"] == "打击电信网络诈骗" for item in topics)
