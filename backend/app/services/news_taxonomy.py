"""新闻 2.0 的业务分类与地域标签规则。"""

from __future__ import annotations

from typing import Any

BUSINESS_CATEGORIES = (
    "政策文件",
    "重大会议",
    "公安要闻",
    "基层治理",
    "英模事迹",
    "法治动态",
)

REGION_LEVELS = ("national", "province", "city")

_PROVINCES = (
    "北京", "天津", "河北", "山西", "内蒙古", "辽宁", "吉林", "黑龙江",
    "上海", "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南",
    "湖北", "湖南", "广东", "广西", "海南", "重庆", "四川", "贵州",
    "云南", "西藏", "陕西", "甘肃", "青海", "宁夏", "新疆",
)

_BUSINESS_RULES = (
    ("英模事迹", ("英模", "英雄", "模范", "先进", "事迹", "表彰", "最美")),
    ("重大会议", ("全会", "会议", "代表大会", "峰会", "座谈会", "部署会", "研讨会")),
    ("公安要闻", ("公安", "警察", "警务", "民警", "辅警", "执法", "治安", "打击", "反诈", "禁毒")),
    ("基层治理", ("基层", "社区", "街道", "乡村", "治理", "网格", "矛盾", "调解", "群众")),
    ("法治动态", ("法治", "法律", "法院", "检察", "司法", "立法", "普法", "案件", "判决")),
    ("政策文件", ("政策", "条例", "规定", "办法", "意见", "决定", "规划", "方案", "通知", "白皮书")),
)

_LEVEL_ALIASES = {
    "national": "national",
    "全国": "national",
    "中央": "national",
    "province": "province",
    "省级": "province",
    "省": "province",
    "city": "city",
    "市级": "city",
    "市": "city",
}


def normalize_text(value: str | None) -> str:
    return " ".join((value or "").split())


def normalize_business(value: str | None) -> str | None:
    text = normalize_text(value)
    return text if text in BUSINESS_CATEGORIES else None


def normalize_region_level(value: str | None) -> str | None:
    return _LEVEL_ALIASES.get(normalize_text(value).lower())


def clean_region(value: str | None) -> str:
    text = normalize_text(value)
    if text in ("全国", "中央", "国家"):
        return "全国"
    for province in _PROVINCES:
        if text.startswith(province):
            return province
    return text


def fallback_business(news: Any) -> str | None:
    text = f"{getattr(news, 'title', '')} {getattr(news, 'content', '')[:2000]}"
    for category, keywords in _BUSINESS_RULES:
        if any(keyword in text for keyword in keywords):
            return category
    return None


def infer_region(news: Any, entities: list[dict[str, Any]] | None = None) -> tuple[str, str | None]:
    """从 AI 实体、标题、来源推断地域；无法确定时返回空值。"""
    for entity in entities or []:
        if str(entity.get("type") or "").lower() != "region":
            continue
        name = clean_region(str(entity.get("name") or ""))
        if name:
            if name == "全国":
                return name, "national"
            if any(name.startswith(province) for province in _PROVINCES):
                return name, "province"
            if name.endswith("市"):
                return name, "city"

    text = f"{getattr(news, 'title', '')} {getattr(news, 'source', '')}"
    if any(word in text for word in ("全国", "中央", "国家", "国务院", "部委", "公安部", "最高法", "最高检")):
        return "全国", "national"
    for province in _PROVINCES:
        if province in text:
            return province, "province"
    for token in text.replace("，", " ").replace("。", " ").split():
        if token.endswith("市") and 2 <= len(token) <= 8:
            return clean_region(token), "city"
    return "", None


def normalize_taxonomy(news: Any, data: dict[str, Any]) -> dict[str, Any]:
    business = normalize_business(data.get("business_category")) or fallback_business(news)
    region = clean_region(data.get("region") or "")
    level = normalize_region_level(data.get("region_level"))
    if not region or level is None:
        inferred_region, inferred_level = infer_region(news, data.get("entities"))
        region = region or inferred_region
        level = level or inferred_level
    data["business_category"] = business or ""
    data["region"] = region
    data["region_level"] = level or ""
    return data
