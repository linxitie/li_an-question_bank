"""招考信息分类与相关性判定。

首页分类是唯一分类口径；无法归类的党政新闻/证书通知等不进入招考库。
"""

from __future__ import annotations

import re

CATEGORIES = (
    "国考省考",
    "事业单位",
    "教师招聘",
    "国企招聘",
    "医疗卫生",
    "三支一扶",
    "公安招警",
    "基层岗位",
)

_CATEGORY_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("三支一扶", ("三支一扶",)),
    ("教师招聘", ("教师", "学校", "中学", "小学", "幼儿园", "教育系统", "特岗", "教体局", "教育体育局")),
    ("医疗卫生", ("医疗卫生", "医院", "卫生院", "疾控", "卫健", "医师", "护士", "医疗", "卫生专业技术")),
    ("公安招警", ("公安", "警察", "辅警", "警务辅助", "消防", "招警", "交警", "特警", "禁毒")),
    ("基层岗位", ("公益性岗位", "社区", "街道", "村委会", "基层", "政策性岗位", "专项岗位", "专项计划", "社工", "网格员", "普查", "协理员", "乡村振兴", "支农", "基层就业", "西部计划", "引培生")),
    ("国企招聘", ("国企", "国有企业", "央企", "银行", "烟草", "电网", "集团", "公司", "企业")),
    ("事业单位", ("事业单位", "事业编", "人才引进", "选调", "遴选", "公开选聘", "科研院所", "研究所", "服务中心", "博物馆", "图书馆")),
    ("国考省考", ("公务员", "国考", "省考", "考试录用", "参公", "选调生")),
)

_RECRUITMENT_TERMS = (
    "招聘", "招录", "招考", "选调", "遴选", "招募", "人才引进",
    "考试录用", "公开选聘", "考调", "岗位", "报名", "引进", "聘请", "选聘",
    "拟录用", "拟聘用", "录用", "聘用", "面试", "体检", "考察", "资格复审", "成绩",
    "考试", "职位", "专项计划", "支农", "基层就业", "西部计划", "引培生",
)

_NOISE_TERMS = (
    "习近平", "讲话", "会议", "代表大会", "党委", "调研", "会见",
    "庆典", "纪念", "证书",
)

_GENERIC_SITE_SUFFIXES = ("人事考试网", "人事考试信息网", "人事考试中心", "省政务服务")


def _is_generic_site_title(title: str) -> bool:
    compact = normalize_text(title)
    if len(compact) <= 20 and any(compact.endswith(suffix) for suffix in _GENERIC_SITE_SUFFIXES):
        return not any(term in compact for term in ("招聘", "招录", "招募", "公告"))
    return False


def normalize_text(value: str | None) -> str:
    return re.sub(r"\s+", "", value or "")


def is_recruitment_title(title: str) -> bool:
    text = normalize_text(title)
    if len(text) < 8 or _is_generic_site_title(title):
        return False
    if any(term in text for term in _NOISE_TERMS) and not any(
        term in text for term in ("招聘", "招录", "招募")
    ):
        return False
    return any(term in text for term in _RECRUITMENT_TERMS)


def classify_recruitment(title: str, content: str = "") -> str | None:
    """返回首页分类；非招考内容返回 None。"""
    if not is_recruitment_title(title):
        return None
    text = normalize_text(title)
    for category, keywords in _CATEGORY_RULES:
        if any(keyword in text for keyword in keywords):
            return category
    # 标题较弱时，允许正文补充分类，但仍要求标题有招聘意图。
    body = normalize_text(content)
    for category, keywords in _CATEGORY_RULES:
        if any(keyword in body for keyword in keywords):
            return category
    return None
