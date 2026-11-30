"""招考职位与用户资格卡的规则匹配引擎（v2：专业代码 + 截止时间 + 可解释得分）。"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from .major_catalog import codes_for_profile, codes_for_requirement, describe_codes
from .recruitment_deadline import extract_registration_window
from ..models.models import PolicePost, UserProfile

MATCH_VERSION = "2.0"

# 各维度权重之和为 100。专业是核心条件，权重最高；未知/缺失信息按部分得分处理。
_WEIGHTS = {
    "education": 18,
    "major": 30,
    "political": 10,
    "fresh_grad": 8,
    "gender": 6,
    "grassroots": 6,
    "age": 12,
    "physical": 10,
}
_CREDIT = {"pass": 1.0, "risk": 0.45, "fail": 0.0}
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
_NO_REQUIREMENT = {"不限", "无", "无要求", "不限专业", "不限学历", "无要求。"}
_DATE_RE = re.compile(r"(20\d{2})[-/年.](\d{1,2})[-/月.](\d{1,2})")


def _value(value: Any) -> str:
    return str(value or "").strip()


def _has_requirement(value: Any) -> bool:
    text = _value(value)
    return bool(text and text not in _NO_REQUIREMENT)


def _reason(
    field: str,
    result: str,
    message: str,
    *,
    required: Any = "",
    actual: Any = "",
    required_codes: str = "",
    actual_codes: str = "",
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "field": field,
        "label": _LABELS.get(field, field),
        "result": result,
        "required": _value(required),
        "actual": _value(actual),
        "message": message,
    }
    if required_codes:
        item["required_codes"] = required_codes
    if actual_codes:
        item["actual_codes"] = actual_codes
    return item


def parse_registration_deadline(value: Any) -> datetime | None:
    """解析报名截止时间。

    支持中文日期区间（“2026年11月2日9:00至6日16:00”）与单日期；
    只有单个日期且没有具体时刻时按当天 23:59:59 处理。
    """
    text = _value(value)
    window = extract_registration_window(text)
    if window and window.end:
        return window.end
    match = _DATE_RE.search(text)
    if not match:
        return None
    try:
        return datetime(int(match.group(1)), int(match.group(2)), int(match.group(3)), 23, 59, 59)
    except ValueError:
        return None


def is_open_for_registration(
    post: PolicePost,
    *,
    now: datetime | None = None,
    deadline: datetime | None = None,
) -> bool:
    """只有报名截止时间明确且 >= 当前时间的岗位才进入雷达。

    deadline 可由调用方从公告正文兜底解析后传入；未传时只读岗位结构化字段。
    """
    if deadline is None:
        deadline = parse_registration_deadline(post.registration_end)
    if deadline is None:
        return False
    return deadline >= (now or datetime.now())


def _match_education(profile: UserProfile, post: PolicePost) -> dict[str, Any]:
    req = _value(post.education_req or post.education)
    degree = _value(profile.degree)
    if not _has_requirement(req):
        return _reason("education", "pass", "岗位未设置学历限制，按不限处理", actual=degree)
    if not degree:
        return _reason(
            "education", "risk", f"岗位要求{req}，资格卡未提供学历，请补充", required=req
        )
    required_rank = 0
    for name, rank in _DEGREE_RANK.items():
        if name in req:
            required_rank = max(required_rank, rank)
    if "研究生" in req:
        required_rank = max(required_rank, 3)
    current_rank = _DEGREE_RANK.get(degree, 0)
    if required_rank and current_rank < required_rank:
        return _reason(
            "education", "fail", f"学历不符：岗位要求{req}，你的学历为{degree}",
            required=req, actual=degree,
        )
    if "仅" in req and current_rank > required_rank:
        return _reason(
            "education", "risk", f"岗位写明“{req}”，你的学历为{degree}，可能超出限制，请核实",
            required=req, actual=degree,
        )
    return _reason(
        "education", "pass", f"{degree}满足{req}", required=req, actual=degree
    )


def _match_major(profile: UserProfile, post: PolicePost) -> dict[str, Any]:
    """通过专业目录代码判断：岗位要求“法学类”与用户专业代码 0301 即视为匹配。"""
    req = _value(post.major_req or post.profession)
    major = _value(profile.major_name)
    category = _value(profile.major_category)
    actual = f"{category}/{major}" if category and major else (major or category)
    req_codes = codes_for_requirement(req)
    user_codes = codes_for_profile(profile)

    if not _has_requirement(req):
        return _reason(
            "major", "pass", "岗位未设置专业限制，按专业不限处理",
            required="不限", actual=actual, actual_codes=describe_codes(user_codes),
        )
    req_text = f"{req}（{describe_codes(req_codes)}）" if req_codes else req
    actual_text = f"{actual}（{describe_codes(user_codes)}）" if user_codes else (actual or "未提供")
    if not actual:
        return _reason(
            "major", "risk", f"岗位要求{req_text}，资格卡未提供专业名称或专业大类，请补充",
            required=req, required_codes=describe_codes(req_codes),
        )
    if req_codes and user_codes:
        matched = req_codes & user_codes
        if matched:
            return _reason(
                "major", "pass",
                f"专业匹配：岗位要求{req_text}，你的专业{actual_text}同属{describe_codes(matched)}",
                required=req, actual=actual,
                required_codes=describe_codes(req_codes),
                actual_codes=describe_codes(user_codes),
            )
        return _reason(
            "major", "fail",
            f"专业不符：岗位要求{req_text}，你的专业{actual_text}；请核对招录单位专业目录",
            required=req, actual=actual,
            required_codes=describe_codes(req_codes),
            actual_codes=describe_codes(user_codes),
        )
    if not req_codes:
        if major in req or (category and category in req):
            return _reason(
                "major", "pass", f"专业名称命中：你的专业{actual}在岗位要求“{req}”中",
                required=req, actual=actual,
            )
        return _reason(
            "major", "risk",
            f"岗位专业要求“{req}”未收录到标准代码，按名称比对未命中，请核对公告原文",
            required=req, actual=actual,
        )
    return _reason(
        "major", "risk",
        f"岗位专业代码为{describe_codes(req_codes)}，你的专业“{actual}”未匹配到目录代码，请补充专业大类",
        required=req, actual=actual, required_codes=describe_codes(req_codes),
    )


def _match_political(profile: UserProfile, post: PolicePost) -> dict[str, Any]:
    req = _value(post.political_req)
    status = _value(profile.political_status)
    if not _has_requirement(req):
        return _reason("political", "pass", "岗位未设置政治面貌限制，按不限处理", actual=status)
    if not status:
        return _reason(
            "political", "risk", f"岗位要求{req}，资格卡未提供政治面貌，请补充", required=req
        )
    if "党员" in req:
        if status in {"党员", "中共党员", "中共预备党员", "预备党员"}:
            return _reason(
                "political", "pass", f"{status}满足党员要求", required=req, actual=status
            )
        return _reason(
            "political", "fail", f"政治面貌不符：岗位要求党员，你的政治面貌为{status}",
            required=req, actual=status,
        )
    if "团员" in req:
        if status in {"团员", "党员", "中共预备党员", "预备党员"}:
            return _reason(
                "political", "pass", f"{status}满足团员要求", required=req, actual=status
            )
        return _reason(
            "political", "fail", f"政治面貌不符：岗位要求团员，你的政治面貌为{status}",
            required=req, actual=status,
        )
    return _reason(
        "political", "risk", f"岗位政治面貌要求“{req}”，你的政治面貌为{status}，请核实",
        required=req, actual=status,
    )


def _match_fresh(profile: UserProfile, post: PolicePost) -> dict[str, Any]:
    req = _value(post.fresh_grad_req)
    fresh = profile.fresh_grad
    actual = "" if fresh is None else ("应届" if fresh == 1 else "往届")
    if not _has_requirement(req):
        return _reason("fresh_grad", "pass", "岗位未设置应届身份限制，按不限处理", actual=actual)
    if fresh is None:
        return _reason(
            "fresh_grad", "risk", f"岗位要求{req}，资格卡未提供应届身份，请补充", required=req
        )
    if "应届" in req and fresh != 1:
        return _reason(
            "fresh_grad", "fail", f"应届身份不符：岗位要求应届生，你当前为{actual}",
            required=req, actual=actual,
        )
    if "往届" in req and fresh == 1:
        return _reason(
            "fresh_grad", "fail", f"应届身份不符：岗位要求往届生，你当前为{actual}",
            required=req, actual=actual,
        )
    return _reason(
        "fresh_grad", "pass", f"应届身份满足“{req}”", required=req, actual=actual
    )


def _match_gender(profile: UserProfile, post: PolicePost) -> dict[str, Any]:
    req = _value(post.sex_require)
    gender = _value(profile.gender)
    if not _has_requirement(req):
        return _reason("gender", "pass", "岗位未设置性别限制，按不限处理", actual=gender)
    if not gender:
        return _reason("gender", "risk", f"岗位限{req}，资格卡未提供性别，请补充", required=req)
    if req in {"男", "女"} and gender != req:
        return _reason(
            "gender", "fail", f"性别不符：岗位限{req}，你的性别为{gender}",
            required=req, actual=gender,
        )
    return _reason("gender", "pass", f"性别满足“{req}”", required=req, actual=gender)


def _number(text: str) -> int | None:
    match = re.search(r"\d+", text or "")
    return int(match.group()) if match else None


def _match_grassroots(profile: UserProfile, post: PolicePost) -> dict[str, Any]:
    required = post.grassroots_years or _number(post.other_req or "")
    if not required:
        return _reason("grassroots", "pass", "岗位未设置基层年限要求，按不限处理")
    years = profile.grassroots_years
    if years is None:
        return _reason(
            "grassroots", "risk", f"岗位要求{required}年基层经历，资格卡未提供年限，请补充",
            required=f"{required}年",
        )
    if years < required:
        return _reason(
            "grassroots", "fail", f"基层经历不足：岗位要求{required}年，你填写{years}年",
            required=f"{required}年", actual=f"{years}年",
        )
    return _reason(
        "grassroots", "pass", f"基层经历满足{required}年",
        required=f"{required}年", actual=f"{years}年",
    )


def _match_age(profile: UserProfile, post: PolicePost) -> dict[str, Any]:
    req = _value(post.age_req)
    if not _has_requirement(req):
        return _reason("age", "pass", "岗位未设置年龄限制，按不限处理")
    age = profile.age
    if age is None:
        return _reason(
            "age", "risk", f"岗位年龄要求“{req}”，资格卡未提供年龄，请补充", required=req
        )
    limits = [int(x) for x in re.findall(r"\d{2}", req)]
    if limits and age > max(limits):
        return _reason(
            "age", "fail", f"年龄不符：岗位要求“{req}”，你填写{age}岁",
            required=req, actual=f"{age}岁",
        )
    return _reason("age", "pass", f"年龄满足“{req}”", required=req, actual=f"{age}岁")


def _match_physical(profile: UserProfile, post: PolicePost) -> dict[str, Any]:
    req = _value(post.physical_req)
    if not _has_requirement(req):
        return _reason("physical", "pass", "岗位未设置额外体能/体检限制，按不限处理")
    if profile.physical_ok is None:
        return _reason(
            "physical", "risk", f"岗位要求“{req}”，资格卡未完成体能自评，请补充",
            required=req, actual="未提供",
        )
    if profile.physical_ok == 0:
        return _reason(
            "physical", "risk", f"岗位要求“{req}”，资格卡体能自评未通过，请以官方体测为准",
            required=req, actual="未通过",
        )
    return _reason(
        "physical", "pass", f"体能自评通过（岗位要求“{req}”），仍需以官方体测为准",
        required=req, actual="已通过",
    )


def _profile_completeness(profile: UserProfile) -> float:
    fields = (
        profile.degree, profile.major_name or profile.major_category,
        profile.fresh_grad, profile.political_status, profile.gender,
        profile.grassroots_years, profile.age, profile.physical_ok,
    )
    return sum(1 for item in fields if item not in (None, "", 0)) / len(fields)


def match_job(profile: UserProfile | None, post: PolicePost) -> dict[str, Any]:
    """返回按权重计算、可解释的匹配结果。"""
    if profile is None:
        return {
            "version": MATCH_VERSION,
            "level": "yellow",
            "score": 0,
            "reasons": [
                _reason(
                    "profile", "risk", "尚未填写资格卡，无法完成精准匹配",
                    required="完整资格卡", actual="未提供",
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
    structured = any(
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
    if not structured:
        # 公告没有结构化条件时，不伪造“60 分”，按资格卡完整度给参考分并明确说明。
        score = round(40 + 45 * _profile_completeness(profile))
        reasons.append(
            _reason(
                "data_quality", "risk",
                "公告未列出可结构化的资格条件，当前分数仅按资格卡完整度估算，请以公告原文为准",
                required="结构化岗位条件", actual="未提供",
            )
        )
        return {
            "version": MATCH_VERSION,
            "level": "yellow",
            "score": score,
            "reasons": reasons,
            "disclaimer": "本结果为资格预筛，不构成官方资格审核结论。",
        }

    score = round(sum(_WEIGHTS[item["field"]] * _CREDIT[item["result"]] for item in reasons))
    has_fail = any(item["result"] == "fail" for item in reasons)
    has_risk = any(item["result"] == "risk" for item in reasons)
    if has_fail:
        level = "red"
        score = min(score, 55)
    elif has_risk:
        level = "yellow"
        score = min(89, max(45, score))
    else:
        level = "green"
        score = max(90, score)
    return {
        "version": MATCH_VERSION,
        "level": level,
        "score": score,
        "reasons": reasons,
        "disclaimer": "本结果为资格预筛，不构成官方资格审核结论。最终以招录单位审核为准。",
    }
