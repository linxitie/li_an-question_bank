"""全国专业分类与代码字典查询工具。

数据来源：用户整理的《中国大学专业大类与专业编号总表.xlsx》
（本科 / 高职专科 / 职业本科三套目录，2026 版）。
代码口径：前 2 位为学科门类，前 4 位为专业类，完整 6 位为具体专业。
"""

from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_DEFAULT_DATA_PATH = Path(__file__).resolve().parents[2] / "data" / "major_catalog.json"
# 允许部署环境指定目录文件；测试也靠它模拟文件缺失。
_DATA_PATH = Path(os.environ.get("MAJOR_CATALOG_PATH") or _DEFAULT_DATA_PATH)
_EMPTY_CATALOG: dict[str, dict] = {
    "category_to_code": {},
    "code_to_categories": {},
    "major_to_code": {},
}


def _load_catalog(path: Path) -> dict[str, dict]:
    """读取专业目录。

    目录文件是部署侧数据（backend/data 默认不入库）。文件缺失或损坏时不能阻断
    后端启动，只降级为空目录，专业匹配退回“按名称比对”。
    """
    try:
        with path.open(encoding="utf-8") as fp:
            data = json.load(fp)
    except FileNotFoundError:
        logger.warning(
            "专业目录数据缺失：%s；招考雷达专业代码匹配将降级为按专业名称匹配。"
            "请恢复该文件或设置 MAJOR_CATALOG_PATH。",
            path,
        )
        return {key: {} for key in _EMPTY_CATALOG}
    except (OSError, json.JSONDecodeError):
        logger.exception("专业目录数据读取失败：%s；已降级为空目录。", path)
        return {key: {} for key in _EMPTY_CATALOG}

    if not isinstance(data, dict):
        logger.error("专业目录数据格式错误：%s；已降级为空目录。", path)
        return {key: {} for key in _EMPTY_CATALOG}

    return {
        key: value if isinstance(value, dict) else {}
        for key, value in ((key, data.get(key)) for key in _EMPTY_CATALOG)
    }


_DATA = _load_catalog(_DATA_PATH)

CATEGORY_TO_CODE: dict[str, str] = _DATA["category_to_code"]
CODE_TO_CATEGORIES: dict[str, list[str]] = _DATA["code_to_categories"]
MAJOR_TO_CODE: dict[str, str] = _DATA["major_to_code"]

_KNOWN_CODES = (
    set(CODE_TO_CATEGORIES) | set(CATEGORY_TO_CODE.values()) | set(MAJOR_TO_CODE.values())
)
_CODE_RE = re.compile(r"(?<![0-9A-Za-z])[A-Za-z]?(\d{4,6})(?![0-9])")
_SPLIT_RE = re.compile(r"[\s,，、;；/（）()\[\]【】]+")


def _normalized(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "")).strip()


def _codes_in_text(text: str) -> set[str]:
    """从文本中提取 4 位专业类代码（兼容 B0301 / 030101K 等写法）。"""
    result: set[str] = set()
    for match in _CODE_RE.finditer(text or ""):
        digits = match.group(1)
        code = digits[:4]
        if code in _KNOWN_CODES:
            result.add(code)
    return result


def codes_for_requirement(text: Any) -> set[str]:
    """解析岗位专业要求：既认专业类名称，也认括号里的专业代码。"""
    raw = _normalized(text)
    if not raw:
        return set()
    result = _codes_in_text(raw)
    for token in _SPLIT_RE.split(raw):
        token = token.strip()
        if not token:
            continue
        if token in CATEGORY_TO_CODE:
            result.add(CATEGORY_TO_CODE[token])
        elif token in MAJOR_TO_CODE:
            result.add(MAJOR_TO_CODE[token])
        else:
            simplified = token.replace("专业", "").replace("类", "")
            if simplified in MAJOR_TO_CODE:
                result.add(MAJOR_TO_CODE[simplified])
            elif simplified in CATEGORY_TO_CODE:
                result.add(CATEGORY_TO_CODE[simplified])
    return result


def codes_for_profile(profile: Any) -> set[str]:
    """从资格卡专业名称 / 专业大类 / 专业代码推导专业类代码集合。"""
    result: set[str] = set()
    values = (
        getattr(profile, "major_category", None),
        getattr(profile, "major_name", None),
        getattr(profile, "major_code", None),
    )
    for value in values:
        text = _normalized(value)
        if not text:
            continue
        if text in CATEGORY_TO_CODE:
            result.add(CATEGORY_TO_CODE[text])
        elif text in MAJOR_TO_CODE:
            result.add(MAJOR_TO_CODE[text])
        result.update(_codes_in_text(text))
    return result


def describe_codes(codes: set[str] | list[str]) -> str:
    """把代码格式化成“0301（法学类）”形式，用于 API 诊断原因。"""
    parts: list[str] = []
    for code in sorted(set(codes)):
        names = CODE_TO_CATEGORIES.get(code, [])
        parts.append(f"{code}（{names[0]}）" if names else code)
    return "、".join(parts)
