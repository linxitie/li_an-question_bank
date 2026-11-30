from app.models.models import PolicePost, RecruitmentInfo, UserProfile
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
        "registration_end": "2030-12-31",
    }
    values.update(overrides)
    return PolicePost(**values)


def _token(user):
    return create_access_token(
        data={"user_id": user.user_id, "user_no": user.user_no}
    )


def _full_profile(user):
    return UserProfile(
        user_id=user.user_id,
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


def test_radar_filters_deadlines_and_returns_explainable_scores(client, db_session, test_user):
    db_session.add(_full_profile(test_user))
    perfect = _post("派出所民警")
    major_mismatch = _post("法制支队民警", major_req="法学类(B0301)")
    gender_fail = _post("女子监所民警", sex_require="女")
    expired = _post("已截止岗位", registration_end="2020-01-01")
    no_deadline = _post("无截止时间岗位", registration_end=None)
    enterprise = _post("企业招聘岗位", category="国企招聘")
    db_session.add_all([perfect, major_mismatch, gender_fail, expired, no_deadline, enterprise])
    db_session.commit()

    response = client.get(
        "/api/recruitment/radar?page_size=10",
        headers={"Authorization": f"Bearer {_token(test_user)}"},
    )
    assert response.status_code == 200
    items = {item["job_name"]: item for item in response.json()["items"]}
    assert len(items) == 3
    assert "企业招聘岗位" not in items
    assert "已截止岗位" not in items
    assert "无截止时间岗位" not in items

    assert items["派出所民警"]["match_level"] == "green"
    assert items["派出所民警"]["match_score"] >= 90
    assert items["法制支队民警"]["match_level"] == "red"
    assert items["法制支队民警"]["match_score"] < 60
    assert items["女子监所民警"]["match_level"] == "red"

    for item in items.values():
        assert item["match_version"] == "2.0"
        assert item["match_reasons"], "每条岗位都应返回诊断原因"
        assert item["match_score"] != 60, "不应再出现写死的 60 分"
        for reason in item["match_reasons"]:
            assert "未写明" not in reason["message"]

    detail = client.get(
        f"/api/recruitment/jobs/{major_mismatch.post_id}/match",
        headers={"Authorization": f"Bearer {_token(test_user)}"},
    )
    assert detail.status_code == 200
    major = next(
        reason for reason in detail.json()["match"]["reasons"] if reason["field"] == "major"
    )
    assert major["result"] == "fail"
    assert major["required"] == "法学类(B0301)"
    assert major["actual"] == "公安学类/公安学"
    assert "0301" in major["message"] and "0306" in major["message"]
    assert "0301" in major["required_codes"]


def test_major_code_mapping_matches_category_and_specific_major(client, db_session, test_user):
    profile = _full_profile(test_user)
    profile.major_name = "法学"
    profile.major_category = ""
    db_session.add(profile)
    db_session.add(_post("法学类岗位", major_req="法学类(B0301)"))
    db_session.add(_post("具体专业岗位", major_req="法学(B030101)"))
    db_session.commit()

    response = client.get(
        "/api/recruitment/radar?page_size=10",
        headers={"Authorization": f"Bearer {_token(test_user)}"},
    )
    items = {item["job_name"]: item for item in response.json()["items"]}
    assert items["法学类岗位"]["match_level"] == "green"
    assert items["具体专业岗位"]["match_level"] == "green"
    for item in items.values():
        major = next(r for r in item["match_reasons"] if r["field"] == "major")
        assert major["result"] == "pass"
        assert "0301" in major["actual_codes"]


def test_risk_from_missing_profile_field_yields_yellow_not_60(client, db_session, test_user):
    profile = _full_profile(test_user)
    profile.physical_ok = None
    db_session.add(profile)
    db_session.add(_post("体能测评岗", physical_req="需通过体能测评"))
    db_session.commit()

    response = client.get(
        "/api/recruitment/radar",
        headers={"Authorization": f"Bearer {_token(test_user)}"},
    )
    item = response.json()["items"][0]
    assert item["match_level"] == "yellow"
    assert 45 <= item["match_score"] <= 89
    assert item["match_score"] != 60
    physical = next(r for r in item["match_reasons"] if r["field"] == "physical")
    assert physical["result"] == "risk"
    assert "体能自评" in physical["message"]


def test_expired_job_detail_is_viewable_and_marked_expired(client, db_session, test_user):
    """已截止岗位不进入可报名区，但仍可在已截止分区查看真实截止日期。"""
    db_session.add(_full_profile(test_user))
    expired = _post("过期岗位", registration_end="2020-01-01")
    db_session.add(expired)
    db_session.commit()
    for path in (f"/api/recruitment/jobs/{expired.post_id}", f"/api/recruitment/jobs/{expired.post_id}/match"):
        response = client.get(path, headers={"Authorization": f"Bearer {_token(test_user)}"})
        assert response.status_code == 200
        assert response.json()["deadline_status"] == "expired"


def test_announcement_body_deadline_fallback_shows_real_job(client, db_session, test_user):
    """岗位表截止时间为空时，允许用公告正文的明确截止日期放行。"""
    db_session.add(_full_profile(test_user))
    rec = RecruitmentInfo(
        title="未来公告",
        category="省考",
        organization="测试单位",
        url="https://example.gov.cn/notice.html",
        source_url="https://example.gov.cn/notice.html",
        status=1,
        parse_status="published",
        publish_date="2026-11-25",
        content="报名截止时间为2030年12月31日，逾期不予受理。",
    )
    db_session.add(rec)
    db_session.commit()
    post = _post("公告正文岗位", registration_end=None)
    post.recruitment_id = rec.recruitment_id
    db_session.add(post)
    db_session.commit()

    response = client.get(
        "/api/recruitment/radar?page_size=10",
        headers={"Authorization": f"Bearer {_token(test_user)}"},
    )
    items = {item["job_name"]: item for item in response.json()["items"]}
    assert "公告正文岗位" in items
    assert items["公告正文岗位"]["registration_end"] == "2030-12-31 23:59"
    assert items["公告正文岗位"]["deadline_source"] == "公告正文报名时段"

    detail = client.get(
        f"/api/recruitment/jobs/{post.post_id}",
        headers={"Authorization": f"Bearer {_token(test_user)}"},
    )
    assert detail.status_code == 200


def test_string_publish_date_with_structured_registration_does_not_crash(
    client, db_session, test_user
):
    """公告 publish_date 是字符串且结构化报名时间非空时，回退解析不得抛 AttributeError。"""
    db_session.add(_full_profile(test_user))
    rec = RecruitmentInfo(
        title="结构化时间公告",
        category="省考",
        organization="测试单位",
        url="https://example.gov.cn/notice_structured.html",
        status=1,
        parse_status="published",
        publish_date="2026-11-25",
        registration_start="2030年12月1日9:00",
        registration_end="2030年12月31日17:00",
        content="报名时间为2030年12月1日9:00至2030年12月31日17:00。",
    )
    db_session.add(rec)
    db_session.commit()
    post = _post("结构化时间岗位", registration_end=None)
    post.recruitment_id = rec.recruitment_id
    db_session.add(post)
    db_session.commit()

    response = client.get(
        "/api/recruitment/radar?page_size=10",
        headers={"Authorization": f"Bearer {_token(test_user)}"},
    )
    assert response.status_code == 200
    items = {item["job_name"]: item for item in response.json()["items"]}
    assert "结构化时间岗位" in items


def test_pending_radar_exposes_jobs_without_deadline(client, db_session, test_user):
    """无明确截止时间的真实岗位进入待核实分区，且详情可打开。"""
    db_session.add(_full_profile(test_user))
    unverified = _post("无截止时间岗位", registration_end=None)
    expired = _post("已截止岗位", registration_end="2020-01-01")
    db_session.add_all([unverified, expired])
    db_session.commit()

    auth = {"Authorization": f"Bearer {_token(test_user)}"}
    open_radar = client.get("/api/recruitment/radar?page_size=10", headers=auth)
    open_items = {item["job_name"] for item in open_radar.json()["items"]}
    assert "无截止时间岗位" not in open_items
    assert "已截止岗位" not in open_items

    pending = client.get("/api/recruitment/radar/pending?page_size=10", headers=auth)
    assert pending.status_code == 200
    data = pending.json()
    assert data["total"] == 1
    item = data["items"][0]
    assert item["job_name"] == "无截止时间岗位"
    assert item["deadline_status"] == "unverified"

    for path in (
        f"/api/recruitment/jobs/{unverified.post_id}",
        f"/api/recruitment/jobs/{unverified.post_id}/match",
    ):
        response = client.get(path, headers=auth)
        assert response.status_code == 200
        assert response.json()["deadline_status"] == "unverified"


def test_announcement_title_pseudo_post_is_excluded(client, db_session, test_user):
    """公告标题物化出的伪岗位没有岗位明细，不能冒充可报名岗位。"""
    db_session.add(_full_profile(test_user))
    rec = RecruitmentInfo(
        title="某公告标题",
        category="省考",
        organization="测试单位",
        url="https://example.gov.cn/announcement.html",
        status=1,
        parse_status="published",
        publish_date="2026-11-25",
        content="报名时间为2030年12月1日至2030年12月10日。",
    )
    db_session.add(rec)
    db_session.commit()
    pseudo = _post("某公告标题", registration_end=None, source="recruitment_info")
    pseudo.recruitment_id = rec.recruitment_id
    db_session.add(pseudo)
    db_session.commit()

    auth = {"Authorization": f"Bearer {_token(test_user)}"}
    for path in ("/api/recruitment/radar", "/api/recruitment/radar/pending"):
        data = client.get(path, headers=auth).json()
        assert all(item["post_id"] != pseudo.post_id for item in data["items"])
    assert client.get(f"/api/recruitment/jobs/{pseudo.post_id}", headers=auth).status_code == 404


def test_expired_radar_exposes_jobs_with_real_deadline(client, db_session, test_user):
    """已截止岗位进入独立分区并展示真实截止日期，不再伪装成待核实。"""
    db_session.add(_full_profile(test_user))
    db_session.add(_post("已截止岗位", registration_end="2020-01-01"))
    db_session.commit()
    auth = {"Authorization": f"Bearer {_token(test_user)}"}

    open_data = client.get("/api/recruitment/radar?page_size=10", headers=auth).json()
    assert all(item["job_name"] != "已截止岗位" for item in open_data["items"])

    expired_data = client.get("/api/recruitment/radar/expired?page_size=10", headers=auth).json()
    assert expired_data["total"] == 1
    item = expired_data["items"][0]
    assert item["job_name"] == "已截止岗位"
    assert item["deadline_status"] == "expired"
    assert item["registration_end"] == "2020-01-01 23:59"
