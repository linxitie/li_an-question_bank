from app.models.models import EssayQuote
from scripts.content_hub.book_importer import import_books, split_sentences


def test_split_sentences_filters_short_and_noise():
    text = "# 标题\n\n学而时习之，不亦说乎？\n短句。\n\n三人行，必有我师焉。"
    assert split_sentences(text) == [
        "学而时习之，不亦说乎？",
        "三人行，必有我师焉。",
    ]


def test_import_books_creates_pending_classics(tmp_path, db_session):
    book = tmp_path / "论语.txt"
    book.write_text(
        "学而时习之，不亦说乎？\n三人行，必有我师焉。\n",
        encoding="utf-8",
    )

    def fake(_prompt):
        return (
            '{"translation":"学到知识后按时温习，不也是一件愉快的事吗？",'
            '"explanation":"强调学习与实践结合，体现勤学笃行的作风。",'
            '"exam_points":["学习作风","基层治理","法治建设"]}'
        )

    report = import_books(db_session, tmp_path, apply=True, client=fake)

    rows = db_session.query(EssayQuote).all()
    assert report["inserted"] == 2
    assert report["llm_processed"] == 2
    assert len(rows) == 2
    assert all(row.category == "经典名著" for row in rows)
    assert all(row.review_status == "pending" for row in rows)
    assert all(row.status == 0 for row in rows)
    assert all(row.source == "论语" for row in rows)
    assert all(row.translation for row in rows)
    assert all(row.explanation for row in rows)
    assert all(row.exam_points for row in rows)

    duplicate = import_books(db_session, tmp_path, apply=True, client=fake)
    assert duplicate["inserted"] == 0
    assert duplicate["duplicates"] == 2
