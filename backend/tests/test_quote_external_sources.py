from app.services.quote_external_sources import EXTERNAL_QUOTE_SOURCES


def test_authoritative_comment_sources_are_configured():
    by_code = {source.code: source for source in EXTERNAL_QUOTE_SOURCES}
    assert by_code["people_opinion"].name == "人民网评"
    assert by_code["people_opinion"].allowed_host == "opinion.people.com.cn"
    assert by_code["xinhua_comment"].name == "新华网评"
    assert by_code["xinhua_comment"].allowed_host == "www.news.cn"
    assert by_code["qstheory"].name == "求是网"
