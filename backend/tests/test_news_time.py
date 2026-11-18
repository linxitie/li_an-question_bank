"""新闻发布时间解析与未来时间防线测试。"""

from datetime import datetime

from app.services.news_collector import parse_article
from app.services.news_time import safe_publish_datetime


def test_meta_publish_time_wins_over_body_validity():
    html = """
    <html><head>
      <meta property="article:published_time" content="2026-11-13T09:00:00+08:00" />
      <title>福建省公安厅关于延长规定的通知</title>
    </head><body>
      <div class="article-content">
        <p>福建省公安厅发布通知，规定有效期延长至2036年11月8日。</p>
        <p>这是正文中的有效期，不是新闻发布时间，不能作为发布时间。</p>
      </div>
    </body></html>
    """
    article = parse_article(html, "http://example.com/202611/t20261113_1.htm")
    assert article.published_at is not None
    assert article.published_at.date().isoformat() == "2026-11-13"


def test_body_future_date_is_not_used_without_metadata():
    html = """
    <html><head><title>没有发布时间的新闻</title></head><body>
      <div class="article-content">
        <p>本规定有效期至2036年11月8日。</p>
        <p>正文里出现未来年份不能当作发布时间。</p>
      </div>
    </body></html>
    """
    article = parse_article(html, "http://example.com/202611/t20261113_1.htm")
    assert article.published_at.date().isoformat() == "2026-11-13"
    assert article.published_at.year < 2036


def test_future_publish_time_falls_back_to_now():
    now = datetime(2026, 11, 18, 12, 0, 0)
    result = safe_publish_datetime(datetime(2036, 11, 8), now=now, label="test")
    assert result == now
