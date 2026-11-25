"""招考职位与用户资格卡的规则匹配引擎。"""

from __future__ import annotations

import re
from typing import Any

from ..models.models import PolicePost, UserProfile

_DEGREE_RANK = {"大专": 1, "本科": 2, "硕士": 3, "博士": 4}
_LABELS = {
    "profile": "资格卡",
    "education": "学历",
    "major": "专业",
    "political": "政治面貌",
    "fresh_grad": "应届身份",
    "gender": "性别",
    "grassroots": "基层经历",
    "age": "年龄",
    "physical": "体能/体检",
    "data_quality": "岗位条件",
}


def _value(value: Any) -> str:
    return str(value or "").strip()


def _has_requirement(value: Any) -> bool:
    text = _value(value)
    return bool(text and text not in {"不限", "无", "无要求", "不限专业", "不限学历"})


def _reason(
    field: str,
    result: str,
    message: str,
    *,
    required: Any = "",
    actual: Any = "",
) -> dict[str, str]:
    return {
        "field": field,
        "label": _LABELS.get(field, field),
        "result": result,
        "required": _value(required),
        "actual": _value(actual),
        "message": message,
    }


def _match_education(profile: UserProfile, post: PolicePost) -> dict[str, str]:
    req = _value(post.education_req or post.education)
    degree = _value(profile.degree)
    if not _has_requirement(req):
        return _reason("education", "pass", "学历不限", required="不限", actual=degree)
    if not degree:
        return _reason("education", "risk", "资格卡未填写学历，请补充", required=req)
    required_rank = 0
    for name, rank in _DEGREE_RANK.items():
        if name in req:
            required_rank = max(required_rank, rank)
    if "研究生" in req:
        required_rank = max(required_rank, 3)
    current_rank = _DEGREE_RANK.get(degree, 0)
    if required_rank and current_rank < required_rank:
        return _reason(
            "education",
            "fail",
            f"岗位要求{req}，你的学历为{degree}",
            required=req,
            actual=degree,
        )
    if "仅" in req and current_rank > required_rank:
        return _reason(
            "education",
            "risk",
            f"岗位写“{req}”，你的学历可能超出限制，请核实",
            required=req,
            actual=degree,
        )
    return _reason(
        "education", "pass", f"{degree}满足{req}", required=req, actual=degree
    )


def _match_major(profile: UserProfile, post: PolicePost) -> dict[str, str]:
    req = _value(post.major_req or post.profession)
    major = _value(profile.major_name)
    category = _value(profile.major_category)
    actual = f"{category}/{major}" if category and major else (major or category)
    if not _has_requirement(req):
        return _reason("major", "pass", "专业不限", required="不限", actual=actual)
    if not major:
        return _reason("major", "risk", "资格卡未填写专业，请补充", required=req)
    if major in req or (category and category in req):
        return _reason(
            "major", "pass", f"{major}命中岗位专业要求", required=req, actual=actual
        )
    return _reason(
        "major",
        "risk",
        f"岗位要求{req}，你的专业为{major}；如为相近专业，请查阅专业目录并联系招录单位确认",
        required=req,
        actual=actual,
    )


def _match_political(profile: UserProfile, post: PolicePost) -> dict[str, str]:
    req = _value(post.political_req)
    status = _value(profile.political_status)
    if not _has_requirement(req):
        return _reason("political", "pass", "政治面貌不限", required="不限", actual=status)
    if not status:
        return _reason("political", "risk", "资格卡未填写政治面貌，请补充", required=req)
    if "党员" in req:
        if status in {"党员", "中共党员", "中共预备党员", "预备党员"}:
            return _reason(
                "political", "pass", f"{status}满足党员要求", required=req, actual=status
            )
        return _reason(
            "political",
            "fail",
            "岗位要求党员，你的政治面貌不符合",
            required=req,
            actual=status,
        )
    if "团员" in req:
        if status in {"团员", "党员", "中共预备党员", "预备党员"}:
            return _reason(
                "political", "pass", f"{status}满足团员要求", required=req, actual=status
            )
        return _reason(
            "political",
            "fail",
            "岗位要求团员，你的政治面貌不符合",
            required=req,
            actual=status,
        )
    return _reason(
        "political",
        "risk",
        f"岗位政治面貌要求“{req}”，请核实",
        required=req,
        actual=status,
    )


def _match_fresh(profile: UserProfile, post: PolicePost) -> dict[str, str]:
    req = _value(post.fresh_grad_req)
    fresh = profile.fresh_grad
    actual = "" if fresh is None else ("应届" if fresh == 1 else "往届")
    if not _has_requirement(req):
        return _reason("fresh_grad", "pass", "应届身份不限", required="不限", actual=actual)
    if fresh is None:
        return _reason("fresh_grad", "risk", "资格卡未填写应届身份，请补充", required=req)
    if "应届" in req and fresh != 1:
        return _reason(
            "fresh_grad",
            "fail",
            "岗位要求应届生，你当前不是应届生",
            required=req,
            actual=actual,
        )
    if "往届" in req and fresh == 1:
        return _reason(
            "fresh_grad",
            "fail",
            "岗位要求往届生，你当前是应届生",
            required=req,
            actual=actual,
        )
    return _reason(
        "fresh_grad", "pass", f"应届身份满足“{req}”", required=req, actual=actual
    )


def _match_gender(profile: UserProfile, post: PolicePost) -> dict[str, str]:
    req = _value(post.sex_require)
    gender = _value(profile.gender)
    if not _has_requirement(req):
        return _reason("gender", "pass", "性别不限", required="不限", actual=gender)
    if not gender:
        return _reason("gender", "risk", "资格卡未填写性别", required=req)
    if req in {"男", "女"} and gender != req:
        return _reason(
            "gender",
            "fail",
            f"岗位限{req}，你的性别为{gender}",
            required=req,
            actual=gender,
        )
    return _reason("gender", "pass", f"性别满足“{req}”", required=req, actual=gender)


def _number(text: str) -> int | None:
    match = re.search(r"\d+", text or "")
    return int(match.group()) if match else None


def _match_grassroots(profile: UserProfile, post: PolicePost) -> dict[str, str]:
    required = post.grassroots_years or _number(post.other_req or "")
    if not required:
        return _reason("grassroots", "pass", "无基层年限要求", required="不限")
    years = profile.grassroots_years
    if years is None:
        return _reason(
            "grassroots",
            "risk",
            f"岗位要求{required}年基层经历，资格卡未填写",
            required=f"{required}年",
        )
    if years < required:
        return _reason(
            "grassroots",
            "fail",
            f"岗位要求{required}年基层经历，你填写{years}年",
            required=f"{required}年",
            actual=f"{years}年",
        )
    return _reason(
        "grassroots",
        "pass",
        f"基层经历满足{required}年",
        required=f"{required}年",
        actual=f"{years}年",
    )


def _match_age(profile: UserProfile, post: PolicePost) -> dict[str, str]:
    req = _value(post.age_req)
    if not _has_requirement(req):
        return _reason("age", "pass", "年龄不限", required="不限")
    age = profile.age
    if age is None:
        return _reason("age", "risk", f"岗位年龄要求“{req}”，资格卡未填写年龄", required=req)
    limits = [int(x) for x in re.findall(r"\d{2}", req)]
    if limits and age > max(limits):
        return _reason(
            "age",
            "fail",
            f"岗位年龄要求“{req}”，你填写{age}岁",
            required=req,
            actual=f"{age}岁",
        )
    return _reason(
        "age", "pass", f"年龄满足“{req}”", required=req, actual=f"{age}岁"
    )


def _match_physical(profile: UserProfile, post: PolicePost) -> dict[str, str]:
    req = _value(post.physical_req)
    if not _has_requirement(req):
        return _reason("physical", "pass", "无额外体能要求", required="不限")
    if profile.physical_ok is None:
        return _reason(
            "physical",
            "risk",
            "岗位有体能/体检要求，资格卡未完成体能自评",
            required=req,
            actual="未填写",
        )
    if profile.physical_ok == 0:
        return _reason(
            "physical",
            "risk",
            "资格卡体能自评未通过，请以官方体测为准",
            required=req,
            actual="未通过",
        )
    return _reason(
        "physical",
        "pass",
        "体能自评通过，仍需以官方体测为准",
        required=req,
        actual="已通过",
    )


def match_job(profile: UserProfile | None, post: PolicePost) -> dict[str, Any]:
    """返回可解释的匹配结果；未知条件只标黄，不直接判红。"""
    if profile is None:
        return {
            "level": "yellow",
            "score": 0,
            "reasons": [
                _reason(
                    "profile",
                    "risk",
                    "尚未填写资格卡，无法完成精准匹配",
                    required="完整资格卡",
                )
            ],
            "disclaimer": "本结果为资格预筛，不构成官方资格审核结论。",
        }
    has_structured_requirement = any(
        _has_requirement(value)
        for value in (
            post.education_req or post.education,
            post.major_req or post.profession,
            post.political_req,
            post.fresh_grad_req,
            post.sex_require,
            post.grassroots_years,
            post.age_req,
            post.physical_req,
        )
    )
    if not has_structured_requirement:
        return {
            "level": "yellow",
            "score": 60,
            "reasons": [
                _reason(
                    "data_quality",
                    "risk",
                    "岗位条件尚未结构化，暂无法完成精准匹配",
                    required="结构化岗位条件",
                )
            ],
            "disclaimer": "本结果为资格预筛，不构成官方资格审核结论。",
        }
    reasons = [
        _match_education(profile, post),
        _match_major(profile, post),
        _match_political(profile, post),
        _match_fresh(profile, post),
        _match_gender(profile, post),
        _match_grassroots(profile, post),
        _match_age(profile, post),
        _match_physical(profile, post),
    ]
    if any(item["result"] == "fail" for item in reasons):
        level = "red"
    elif any(item["result"] == "risk" for item in reasons):
        level = "yellow"
    else:
        level = "green"
    passes = sum(1 for item in reasons if item["result"] == "pass")
    base = round(passes / len(reasons) * 100)
    if level == "red":
        score = min(55, base)
    elif level == "yellow":
        score = max(60, min(89, base))
    else:
        score = max(90, base)
    return {
        "level": level,
        "score": score,
        "reasons": reasons,
        "disclaimer": "本结果为资格预筛，不构成官方资格审核结论。最终以招录单位审核为准。",
    }
