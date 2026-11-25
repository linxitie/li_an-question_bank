from app.models.models import PolicePost, UserProfile
from app.core.security import create_access_token


def _post(name: str, **overrides):
    values = {
        "job_name": name,
        "employer": "某市公安局",
        "province": "广东省",
        "city": "广州市",
        "category": "省考",
        "parse_status": "parsed",
        "status": 1,
        "education_req": "本科及以上",
        "major_req": "公安学类",
        "political_req": "中共党员",
        "fresh_grad_req": "应届毕业生",
        "sex_require": "男",
        "age_req": "30周岁以下",
        "physical_req": "无",
        "plan_count": 2,
    }
    values.update(overrides)
    return PolicePost(**values)


def test_radar_returns_three_match_levels(client, db_session, test_user):
    profile = UserProfile(
        user_id=test_user.user_id,
        degree="本科",
        major_name="公安学",
        major_category="公安学类",
        fresh_grad=1,
        age=24,
        political_status="中共党员",
        gender="男",
        grassroots_years=0,
        physical_ok=1,
    )
    db_session.add(profile)
    perfect = _post("派出所民警")
    risk = _post("法制支队民警", major_req="法学类")
    fail = _post("女子监所民警", sex_require="女")
    enterprise = _post("企业招聘岗位", category="国企招聘")
    db_session.add_all([perfect, risk, fail, enterprise])
    db_session.commit()

    token = create_access_token(
        data={"user_id": test_user.user_id, "user_no": test_user.user_no}
    )
    response = client.get(
        "/api/recruitment/radar?page_size=10",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    items = {item["job_name"]: item for item in response.json()["items"]}
    assert "企业招聘岗位" not in items
    assert len(items) == 3
    assert items["派出所民警"]["match_level"] == "green"
    assert items["派出所民警"]["match_score"] >= 90
    assert items["法制支队民警"]["match_level"] == "yellow"
    assert 60 <= items["法制支队民警"]["match_score"] <= 89
    assert items["女子监所民警"]["match_level"] == "red"
    assert items["女子监所民警"]["match_score"] < 60

    detail = client.get(
        f"/api/recruitment/jobs/{risk.post_id}/match",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert detail.status_code == 200
    assert detail.json()["match"]["level"] == "yellow"
    major = next(
        reason
        for reason in detail.json()["match"]["reasons"]
        if reason["field"] == "major"
    )
    assert major["result"] == "risk"
    assert major["required"] == "法学类"
    assert major["actual"] == "公安学类/公安学"
    assert "专业" in major["message"]
