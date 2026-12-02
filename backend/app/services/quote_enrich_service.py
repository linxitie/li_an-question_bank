"""古籍金句的 LLM 翻译、释义与申论考点加工。"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Callable

from . import llm_client

_SYSTEM = (
    "你是警校公考培训专家。只输出严格 JSON，不输出 Markdown 代码块或任何解释文字。"
    "古文的翻译必须准确、通顺；释义必须结合警务、政法和申论语境；"
    "exam_points 最多 3 个，使用简短考点标签。"
)
_JSON_RE = re.compile(r"\{.*\}", re.S)


def build_prompt(sentence: str, book_name: str) -> str:
    return (
        "你是一个警校公考培训专家。请处理以下古文金句：\n"
        f"原句：{sentence}\n"
        f"出处：{book_name}\n"
        "请返回严格的 JSON 格式，包含：\n\n"
        "translation: 准确、通顺的白话文翻译；\n"
        "explanation: 结合警务/政法的核心思想释义；\n"
        "exam_points: 关联的申论考点（如‘基层治理’、‘忠诚担当’、‘法治建设’），最多3个。"
    )


def _call_llm(prompt: str) -> str:
    async def run() -> str:
        return await llm_client._post(
            [
                {"role": "system", "content": _SYSTEM},
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
            prompt_name="book_quote_enrich",
        )

    return asyncio.run(run())


def _extract_json(text: str) -> dict[str, Any]:
    match = _JSON_RE.search(text or "")
    if not match:
        raise ValueError("LLM response has no JSON")
    data = json.loads(match.group(0))
    if not isinstance(data, dict):
        raise ValueError("LLM response must be object")
    return data


def _as_points(value: Any) -> list[str]:
    if isinstance(value, list):
        raw = value
    elif isinstance(value, str):
        raw = re.split(r"[,，、;；\n]+", value)
    else:
        raw = []
    points = []
    for item in raw:
        point = str(item or "").strip()
        if point and point not in points:
            points.append(point)
    return points[:3]


def normalize_enrichment(data: dict[str, Any]) -> dict[str, Any]:
    translation = str(data.get("translation") or "").strip()
    explanation = str(data.get("explanation") or "").strip()
    exam_points = _as_points(data.get("exam_points"))
    if not translation or not explanation:
        raise ValueError("LLM enrichment missing translation or explanation")
    if not exam_points:
        raise ValueError("LLM enrichment missing exam_points")
    return {
        "translation": translation,
        "explanation": explanation,
        "exam_points": exam_points,
    }


def enrich_quote(
    sentence: str,
    book_name: str,
    *,
    client: Callable[[str], str] | None = None,
) -> dict[str, Any]:
    raw = (client or _call_llm)(build_prompt(sentence, book_name))
    return normalize_enrichment(_extract_json(raw))


# ------------------------------
# 审核中心现算考点（现代金句专用，不生成古文翻译/释义）
# ------------------------------

_EXAM_POINTS_SYSTEM = (
    "你是警校公考培训专家。只输出严格 JSON，不输出 Markdown 代码块或任何解释文字。"
    "exam_points 最多 3 个，每个为简短考点标签（4-8 字），"
    "必须紧扣金句内容与公安联考申论常见主题，如‘基层治理’‘法治建设’‘忠诚担当’"
    "‘网络生态治理’‘作风建设’‘为民服务’。"
)


def build_exam_points_prompt(sentence: str, category: str = "", source: str = "") -> str:
    return (
        "请为以下金句标注申论考点。\n"
        f"金句：{sentence}\n"
        f"分类：{category or '未分类'}\n"
        f"来源：{source or '未知'}\n"
        "请返回严格的 JSON 格式：\n"
        '{"exam_points": ["考点1", "考点2", "考点3"]}\n'
        "最多 3 个考点，不要输出其他字段或解释。"
    )


def _call_exam_points_llm(prompt: str) -> str:
    async def run() -> str:
        return await llm_client._post(
            [
                {"role": "system", "content": _EXAM_POINTS_SYSTEM},
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
            prompt_name="quote_exam_points",
        )

    return asyncio.run(run())


def enrich_exam_points(
    sentence: str,
    category: str = "",
    source: str = "",
    *,
    client: Callable[[str], str] | None = None,
) -> list[str]:
    """仅为金句生成申论考点，不生成古文翻译/释义。"""
    if not sentence or not sentence.strip():
        raise ValueError("empty sentence")
    raw = (client or _call_exam_points_llm)(
        build_exam_points_prompt(sentence, category, source)
    )
    points = _as_points(_extract_json(raw).get("exam_points"))
    if not points:
        raise ValueError("LLM enrichment missing exam_points")
    return points
