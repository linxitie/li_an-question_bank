"""R2.3 新闻审核状态机测试。"""
from app.models.models import NewsArticle, NewsReview
from app.services.news_review_service import NewsReviewError, review_news


def _news(db, status="pending"):
    news = NewsArticle(
        title="新闻审核测试", url="https://example.com/n/1", source="mps",
        category="公安要闻", category_code="police_news", content="正文" * 20,
        status=0, review_status=status,
    )
    db.add(news)
    db.commit()
    db.refresh(news)
    return news


def test_review_publish_and_reject_requires_reason(db_session):
    news = _news(db_session)

    published, log = review_news(db_session, news_id=news.news_id, action="publish")
    assert published.review_status == "published"
    assert published.status == 1
    assert log.to_status == "published"
    assert db_session.query(NewsReview).count() == 1

    try:
        review_news(db_session, news_id=news.news_id, action="reject", reason="")
    except NewsReviewError:
        pass
    else:
        raise AssertionError("reject without reason should fail")
