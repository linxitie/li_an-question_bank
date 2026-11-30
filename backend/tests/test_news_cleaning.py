"""新闻清洗回归：HTML 标签和图片占位符。"""

from app.services.news_collector import _clean_title, parse_article


def test_title_strips_br_and_entities():
    assert _clean_title("王小洪在广东调研<br/>认真学习贯彻全会精神") == (
        "王小洪在广东调研 认真学习贯彻全会精神"
    )
    assert _clean_title("标题<br>第二行 &amp; 说明") == "标题 第二行 & 说明"


def test_parse_article_converts_images_to_markdown():
    html = """
    <html><head>
      <meta property="og:title" content="测试新闻<br/>副标题" />
    </head><body>
      <div class="article-content">
        <p>这是一段足够长的新闻正文，用于验证清洗逻辑，不能包含 HTML 标签。</p>
        <p>第二段正文继续说明问题，并确保正文长度超过阈值。</p>
        <img src="/images/photo.jpg" alt="现场图片" />
      </div>
    </body></html>
    """
    article = parse_article(html, "https://example.com/news/1")
    assert "<br" not in article.title.lower()
    assert "[[IMG:" not in article.content
    assert "![现场图片](https://example.com/images/photo.jpg)" in article.content
    assert article.images == ["https://example.com/images/photo.jpg"]
