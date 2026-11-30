"""登录响应模型回归：nullable 用户字段归一 + refresh_token 可缺省。"""
from types import SimpleNamespace

from app.schemas.schemas import LoginResponse, UserResponse


def _user(**overrides):
    data = {
        "user_id": 1,
        "user_no": "u1",
        "username": "测试用户",
        "email": None,
        "phone": "13800000000",
        "avatar": None,
        "gender": "未知",
        "user_type": "student",
        "department": None,
        "class_name": None,
        "school": "中国人民警察大学",
        "title": None,
        "specialty": None,
        "role_level": 0,
        "status": 1,
        "total_coins": 0,
        "register_time": None,
    }
    data.update(overrides)
    return SimpleNamespace(**data)


def test_user_response_normalizes_nullable_columns():
    payload = UserResponse.model_validate(
        _user(gender=None, school=None, role_level=None, status=None, total_coins=None)
    )

    assert payload.gender == "未知"
    assert payload.school == ""
    assert payload.role_level == 1
    assert payload.status == 1
    assert payload.total_coins == 0


def test_user_response_keeps_non_null_values():
    payload = UserResponse.model_validate(
        _user(role_level=3, status=0, total_coins=25, school="警大")
    )

    assert payload.role_level == 3
    assert payload.status == 0
    assert payload.total_coins == 25
    assert payload.school == "警大"


def test_login_response_allows_missing_refresh_token():
    response = LoginResponse(
        access_token="access-token",
        refresh_token=None,
        user=UserResponse.model_validate(_user()),
    )

    assert response.refresh_token is None
    assert response.user.user_no == "u1"
    assert "refresh_token" not in LoginResponse.model_json_schema().get("required", [])
