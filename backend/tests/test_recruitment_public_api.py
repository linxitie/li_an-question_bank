from app.models.models import RecruitmentInfo


def _row(title: str, url: str, *, parse_status: str = "published", source_url: str | None = None):
    return RecruitmentInfo(
        title=title,
        category="国考省考",
        organization="测试单位",
        url=url,
        source_url=source_url if source_url is not None else url,
        parse_status=parse_status,
        status=1,
        publish_date="2026-11-25",
    )


def test_recruitment_public_api_keeps_approved_dead_links_for_fallback(client, db_session):
    valid = _row("有效官方公告", "https://example.gov.cn/a.html")
    dead = _row("历史聚合站死链", "https://www.rszk.net/a.html")
    unapproved = _row("未审核公告", "https://example.gov.cn/b.html", parse_status="parsed")
    db_session.add_all([valid, dead, unapproved])
    db_session.commit()

    response = client.get("/api/recruitment?limit=20")
    assert response.status_code == 200
    items = [
        item
        for rows in response.json()["items"].values()
        for item in rows
    ]
    assert {item["title"] for item in items} == {"有效官方公告", "历史聚合站死链"}
    assert response.json()["meta"]["source"] == "database"
    dead_item = next(item for item in items if item["title"] == "历史聚合站死链")
    assert dead_item["source_url"] == ""
    assert dead_item["link_valid"] is False
    assert dead_item["source_name"] == "测试单位"

    assert client.get(f"/api/recruitment/{valid.recruitment_id}").status_code == 200
    dead_detail = client.get(f"/api/recruitment/{dead.recruitment_id}")
    assert dead_detail.status_code == 200
    assert dead_detail.json()["source_url"] == ""
    assert dead_detail.json()["link_valid"] is False
