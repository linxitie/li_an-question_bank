"""新闻摘要队列 worker 测试。"""

from app.models.models import NewsArticle
from app.services.news_summary_queue import run_summary_queue


def _news(db, news_id: int, title: str = "测试新闻", status: str = "processing"):
    news = NewsArticle(
        news_id=news_id,
        title=title,
        url=f"https://example.com/{news_id}",
        source="test",
        content="这是一篇用于测试 AI 摘要队列的新闻正文。" * 5,
        summary=str(news_id),
        status=1,
        review_status="published",
        summary_status=status,
    )
    db.add(news)
    db.commit()
    db.refresh(news)
    return news


def test_summary_queue_completes_processing_news(db_session):
    news = _news(db_session, 701)

    def fake(_prompt):
        return (
            '{"summary":"测试摘要","exam_points":["考点一"],'
            '"official_phrases":[],"entities":[],"risk_flags":[],"confidence":0.9}'
        )

    report = run_summary_queue(db_session, limit=1, dry_run=False, client=fake)

    db_session.refresh(news)
    assert report["processed"] == 1
    assert news.summary_status == "completed"
    assert news.ai_summary == "测试摘要"
    assert news.review_status == "published"
    assert news.status == 1


def test_summary_queue_marks_failure(db_session):
    news = _news(db_session, 702)

    def broken(_prompt):
        raise RuntimeError("llm unavailable")

    report = run_summary_queue(db_session, limit=1, dry_run=False, client=broken)

    db_session.refresh(news)
    assert report["failed"] == 1
    assert news.summary_status == "failed"
    assert "llm unavailable" in (news.summary_error or "")


def test_summary_queue_dry_run_does_not_call_ai(db_session):
    news = _news(db_session, 703)

    report = run_summary_queue(db_session, limit=1, dry_run=True, client=lambda _p: "{}")

    db_session.refresh(news)
    assert report["total"] == 1
    assert report["processed"] == 0
    assert news.summary_status == "processing"
    assert news.ai_summary is None
