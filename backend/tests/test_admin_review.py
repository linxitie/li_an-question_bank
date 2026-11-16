"""管理端审核中心待审数量 API 测试。"""

from datetime import datetime

from app.models.models import EssayQuote, NewsArticle, RecruitmentInfo
from app.core.config import settings
from app.services.news_obsidian_sync import sync_news_review as sync_obsidian_news_review
from app.services.obsidian_review_sync import sync_news_review, sync_quote_review
from app.services.recruitment_obsidian_export import export_jobs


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


def test_obsidian_review_sync_moves_cards(tmp_path):
    news_vault = tmp_path / "news"
    pending = news_vault / "01-待审核" / "2026-11-16"
    pending.mkdir(parents=True)
    card = pending / "news_000001.md"
    card.write_text("---\nnews_id: 1\nstatus: pending\n---\n\n# 标题\n", encoding="utf-8")

    target = sync_news_review(1, "published", vault=news_vault)

    assert target is not None
    assert target == news_vault / "02-已发布" / "2026-11-16" / "news_000001.md"
    assert target.exists()
    assert "status: published" in target.read_text(encoding="utf-8")

    quote_vault = tmp_path / "quote"
    quote_pending = quote_vault / "01-待审核"
    quote_pending.mkdir(parents=True)
    quote_card = quote_pending / "q_000002.md"
    quote_card.write_text("---\nuid: q_000002\nstatus: pending\n---\n", encoding="utf-8")
    quote_target = sync_quote_review(2, "rejected", vault=quote_vault)
    assert quote_target is not None
    assert quote_target.parent.name == "03-已拒绝"


def test_obsidian_writeback_is_disabled_by_default(tmp_path, db_session, monkeypatch):
    monkeypatch.setattr(settings, "OBSIDIAN_REVIEW_WRITEBACK_ENABLED", False)
    news = NewsArticle(
        title="只读新闻",
        url="https://example.com/readonly",
        source="test",
        content="正文" * 20,
        review_status="pending",
        status=0,
        create_time=datetime.now(),
    )
    db_session.add(news)
    db_session.commit()
    db_session.refresh(news)

    vault = tmp_path / "news"
    pending = vault / "01-待审核"
    pending.mkdir(parents=True)
    card = pending / f"news_{news.news_id:06d}.md"
    card.write_text(
        "---\n"
        f"news_id: {news.news_id}\n"
        "status: pending\n"
        "---\n\n"
        "- [x] 通过\n",
        encoding="utf-8",
    )

    report = sync_obsidian_news_review(db_session, vault)

    assert report["ok"] is False
    assert report["error"] == "obsidian_read_only"
    db_session.refresh(news)
    assert news.review_status == "pending"


def test_export_jobs_and_review_api(client, db_session, admin_headers, tmp_path):
    job = RecruitmentInfo(
        title="测试招考公告",
        organization="测试单位",
        content="招考正文" * 20,
        parse_status="pending",
        status=1,
        create_time=datetime.now(),
    )
    db_session.add(job)
    db_session.commit()
    db_session.refresh(job)

    vault = tmp_path / "job-vault"
    vault.mkdir()
    report = export_jobs(db_session, vault)
    assert report["written"] == 1
    card = vault / "01-待审核" / f"job_{job.recruitment_id:06d}.md"
    assert card.exists()

    response = client.post(
        f"/api/admin/jobs/{job.recruitment_id}/review",
        headers=admin_headers,
        json={"action": "reject", "reason": "测试拒绝"},
    )
    assert response.status_code == 200
    assert response.json()["parse_status"] == "rejected"



