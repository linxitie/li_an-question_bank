# -*- coding: utf-8 -*-
"""题目复核原因规则（单一事实来源）。

为什么独立成模块
----------------
导入预览、入库落库、教师「内容修复」页签、历史回填命令都要求同一套判定。
如果各写一份，迟早出现「预览说缺答案、列表说没问题」的分叉。

边界
----
* 本模块只产出**原因**，不决定是否入库；blocked 仍由导入闸门负责。
* 原因分 blocker / warn 两级：blocker 必须逐题处理，warn 允许批量确认。
* 所有原因都有稳定 code，中文 label 只用于展示；落库存 JSON，便于统计与回填。
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, Iterable, List, Optional

# code -> (中文名, 级别, 字段, 修复提示)
REASONS: Dict[str, tuple] = {
    "CONTENT_EMPTY": ("题干为空", "blocker", "question_content", "补录题干后重新体检"),
    "OPTION_TEXT_MISSING": ("选项待补文字", "blocker", "options", "纯图片选项需补文字，或确认答案不依赖选项文字"),
    "OPTION_COUNT_LOW": ("选项残缺", "blocker", "options", "补齐 A/B/C/D 选项"),
    "OPTION_VALUE_SHIFTED": ("选项值疑似错位", "blocker", "options", "检查选项切分点，避免把标签当内容"),
    "ANSWER_MISSING": ("答案缺失", "blocker", "answer", "补录答案"),
    "ANSWER_PLACEHOLDER": ("答案为占位文本", "blocker", "answer", "用真实答案替换占位文本"),
    "ANSWER_NOT_IN_OPTIONS": ("答案不在选项内", "blocker", "answer", "核对答案与选项键"),
    "ANALYSIS_MISSING": ("解析缺失", "warn", "answer_analysis", "补录解析（至少 10 字）"),
    "MATERIAL_GROUP_MISSING": ("材料关联异常", "blocker", "group_id", "把题目关联到正确的材料题组"),
    "MATERIAL_EMPTY": ("题组材料为空", "warn", "group_id", "补录题组共享材料"),
    "TYPE_SUSPECT": ("题型存疑", "warn", "type_id", "人工确认题型"),
    "CONTENT_IMAGE_MISSING": ("题干配图缺失", "warn", "question_content", "补图或删除失效 marker"),
    "ANALYSIS_IMAGE_MISSING": ("解析配图缺失", "warn", "answer_analysis", "补图或删除失效 marker"),
    "BLANK_MISSING": ("横线缺失", "warn", "question_content", "在空格位置补 ____ 占位符"),
    "REQUIREMENT_MISSING": ("申论要求缺失", "warn", "requirements", "补录作答要求/采分点依据"),
    "DUPLICATE_SUSPECT": ("疑似重复题", "warn", "question_content", "核对是否与既有题目重复"),
    "GROUP_ORDER_INVALID": ("题组序号异常", "warn", "sort_order", "补正题组内排序"),
    # 兜底：旧预览可能产出本模块未登记的自由文本，不能让未知原因变成
    # blocker（会误伤批量确认），也不能静默丢弃（会丢证据）。
    "OTHER_REASON": ("其他复核原因", "warn", "review_status", "人工核对原始导入提示"),
}

LEVEL_ORDER = {"none": 0, "warn": 1, "blocker": 2}

_LABEL_TO_CODE = {v[0]: k for k, v in REASONS.items()}
# 兼容旧预览产生的自由文本
_ALIASES = {
    "选项结构异常": "OPTION_VALUE_SHIFTED",
    "选项值疑似错位": "OPTION_VALUE_SHIFTED",
    "答案缺失": "ANSWER_MISSING",
    "答案为占位文本": "ANSWER_PLACEHOLDER",
    "解析缺失": "ANALYSIS_MISSING",
    "材料关联异常": "MATERIAL_GROUP_MISSING",
    "题型存疑": "TYPE_SUSPECT",
}
_ANSWER_LETTER = re.compile(r"^\s*[A-Da-d](\s*[,，、]\s*[A-Da-d])*\s*$")
_BLANK_MENTION = re.compile(r"横线|划线|空白处|下划线")
_BLANK_PLACEHOLDER = re.compile(r"_{2,}|＿{2,}|（\s{2,}）|\(\s{2,}\)|【\s*】|\[\s*\]")
# 导入器对缺失答案写入的占位文本。内容修复页与复核原因必须共用同一口径，
# 否则会出现「待复核：答案缺失 98」但「答案缺失卡 0」的自相矛盾读数。
ANSWER_PLACEHOLDERS = ("待补充", "待补充答案", "暂无", "无", "略", "见解析")
_MATERIAL_MENTION = re.compile(
    r"给定资料|根据资料|根据材料|阅读以下材料|以下材料|材料[一二三四五六七八九十\d]|阅读材料"
)


def _parse_options(raw: Any) -> List[Dict[str, str]]:
    data = raw
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except Exception:
            return []
    if isinstance(data, dict):
        data = [{"key": k, "value": v} for k, v in data.items()]
    if not isinstance(data, list):
        return []
    out: List[Dict[str, str]] = []
    for idx, item in enumerate(data):
        if isinstance(item, dict):
            key = str(item.get("key") or item.get("label") or chr(65 + idx)).strip()
            value = str(item.get("value") or item.get("text") or item.get("content") or "")
        else:
            key = chr(65 + idx)
            value = str(item or "")
        out.append({"key": key, "value": value.strip()})
    return out


def _reason(code: str, note: str = "") -> Dict[str, str]:
    label, level, field, hint = REASONS[code]
    item = {
        "code": code,
        "label": label,
        "level": level,
        "field": field,
        "hint": hint,
    }
    if note:
        item["note"] = note
    return item


def labels_to_codes(labels: Iterable[Any]) -> List[str]:
    """把旧预览的中文原因/字符串反解为稳定 code，未知文本保留为 OTHER。"""
    codes: List[str] = []
    # 入参可能是单个中文原因，也可能被 JSON 编码成字符串；按字符迭代会把
    # “答案缺失”拆成四个未知原因，必须先归一成一项。
    if isinstance(labels, str):
        labels = [labels]
    for raw in labels or []:
        if isinstance(raw, dict):
            code = str(raw.get("code") or "").strip()
            if code in REASONS:
                codes.append(code)
                continue
            raw = raw.get("label") or raw.get("message") or ""
        text = str(raw or "").strip()
        if not text:
            continue
        code = _ALIASES.get(text) or _LABEL_TO_CODE.get(text)
        if code:
            codes.append(code)
        else:
            codes.append("OTHER_REASON")
    return codes


def serialize(reasons: Iterable[Dict[str, Any]]) -> str:
    return json.dumps(list(reasons or []), ensure_ascii=False)


def deserialize(raw: Any) -> List[Dict[str, Any]]:
    """容错读取：JSON 数组、JSON 字符串、旧中文数组。"""
    data = raw
    if isinstance(data, str):
        text = data.strip()
        if not text:
            return []
        try:
            data = json.loads(text)
        except Exception:
            data = [text]
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        return []
    out: List[Dict[str, Any]] = []
    for item in data:
        if isinstance(item, dict) and item.get("code") in REASONS:
            out.append(item)
        else:
            label = item.get("label") if isinstance(item, dict) else item
            codes = labels_to_codes([label])
            out.extend(_reason(c) for c in codes)
    return out


def evaluate(q, group=None, extra_labels: Optional[Iterable[Any]] = None,
             require_requirements: bool = False) -> Dict[str, Any]:
    """对单题产出复核原因。q 可为 ORM 行或普通对象。"""
    reasons: List[Dict[str, Any]] = []

    def add(code: str, note: str = "") -> None:
        if all(r.get("code") != code for r in reasons):
            reasons.append(_reason(code, note))

    content = str(getattr(q, "question_content", "") or "").strip()
    options = _parse_options(getattr(q, "options", None))
    answer = str(getattr(q, "answer", "") or "").strip()
    analysis = str(getattr(q, "answer_analysis", "") or "").strip()
    group_id = getattr(q, "group_id", None) or 0
    question_level = int(getattr(q, "question_level", 0) or 1)
    sort_order = int(getattr(q, "sort_order", 0) or 0)
    requirements = str(getattr(q, "requirements", "") or "").strip()
    subject_id = int(getattr(q, "subject_id", 0) or 0)

    if not content:
        add("CONTENT_EMPTY")

    option_values = [o["value"] for o in options]
    answer_is_letter = bool(_ANSWER_LETTER.match(answer))
    looks_choice = bool(options) or answer_is_letter
    if looks_choice:
        if option_values and all(not v for v in option_values):
            add("OPTION_TEXT_MISSING")
        if 0 < len(options) < 4:
            add("OPTION_COUNT_LOW")
        if any(re.fullmatch(r"[A-DＡ-Ｄ][.．、]?", v or "") for v in option_values):
            add("OPTION_VALUE_SHIFTED")
        if answer_is_letter and options:
            keys = {o["key"].upper()[:1] for o in options if o["key"]}
            wanted = {c for c in re.findall(r"[A-D]", answer.upper())}
            if wanted and not wanted.issubset(keys):
                add("ANSWER_NOT_IN_OPTIONS")

    # 导入器对缺失答案会写「待补充」占位（question_bank.answer NOT NULL），
    # 若只判空串，这些题会被误判为「有答案」。
    if not answer:
        add("ANSWER_MISSING")
    elif answer in ANSWER_PLACEHOLDERS:
        add("ANSWER_PLACEHOLDER")
    if len(analysis) < 10:
        add("ANALYSIS_MISSING")

    if group_id:
        material = str(getattr(group, "shared_content", "") or "") if group is not None else ""
        if group is None:
            add("MATERIAL_GROUP_MISSING")
        elif len(material.strip()) < 10:
            add("MATERIAL_EMPTY")
    elif _MATERIAL_MENTION.search(content):
        add("MATERIAL_GROUP_MISSING")

    if _BLANK_MENTION.search(content) and not _BLANK_PLACEHOLDER.search(content):
        add("BLANK_MISSING")

    if require_requirements and subject_id == 2 and not requirements:
        add("REQUIREMENT_MISSING")

    if group_id and question_level == 2 and sort_order <= 0:
        add("GROUP_ORDER_INVALID")

    for label in extra_labels or []:
        for code in labels_to_codes([label]):
            add(code)

    level = "none"
    for r in reasons:
        if LEVEL_ORDER.get(r["level"], 0) > LEVEL_ORDER[level]:
            level = r["level"]
    return {
        "reasons": reasons,
        "level": level,
        "need_review": bool(reasons),
        "labels": [r["label"] for r in reasons],
    }


def apply_to_question(q, group=None, extra_labels: Optional[Iterable[Any]] = None) -> Dict[str, Any]:
    """把判定结果写回题目行（不 commit），并维护状态机。

    已人工确认/误判的题：只有内容确实仍缺才回到 pending；否则保持人工结论。
    这样教师确认后不会被下一次体检无故翻回待复核。
    """
    result = evaluate(q, group=group, extra_labels=extra_labels)
    previous = str(getattr(q, "review_status", "") or "")
    q.review_reasons = serialize(result["reasons"])
    q.review_level = result["level"]
    q.need_review = 1 if result["need_review"] else 0
    if result["need_review"]:
        q.review_status = "pending"
    elif previous in ("confirmed", "misjudged"):
        q.review_status = previous
    else:
        q.review_status = "none" if not previous else "recomputed"
    return result
