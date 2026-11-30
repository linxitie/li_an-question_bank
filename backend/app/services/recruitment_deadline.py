"""从招考公告正文中稳健抽取报名起止时间。

真实公告里的写法非常不统一，例如：

- ``2026年11月2日9︰00至6日16︰00。``（广东，结束日省略年份和月份，冒号为异体字符）
- ``报名时间：2026年11月6日9时—11月11日17时。``（浙江，时间只写到“时”）
- ``报名时间： 2026 年 1 月 26 日 9:00— 1 月 30 日 16:00``（山东，数字与汉字间有空格）
- ``9月24号截止报名``（上海，只有月日，需要从发布日期补年份）

本模块只做保守抽取：没有明确“报名”语义候选的一律返回 None，避免把
年龄出生日期、缴费时间、工作经历截止日等误判为报名截止。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

_DATE_RE = re.compile(
    r"(?P<y>20\d{2})\s*年\s*(?P<m>\d{1,2})\s*月\s*(?P<d>\d{1,2})\s*[日号]?"
)
_CLOCK_PART = r"(?:\d{1,2}\s*[时]|\d{1,2}\s*[：:︰∶]\s*\d{2})"
_SEP = r"(?:至|到|—|–|~|～|-|－)"
_RANGE_RE = re.compile(
    rf"(?P<start>20\d{{2}}\s*年\s*\d{{1,2}}\s*月\s*\d{{1,2}}\s*[日号]?)\s*"
    rf"(?P<st>{_CLOCK_PART})?\s*{_SEP}\s*"
    rf"(?P<end>(?:20\d{{2}}\s*年\s*)?(?:\d{{1,2}}\s*月\s*)?\d{{1,2}}\s*[日号]?)\s*"
    rf"(?P<et>{_CLOCK_PART})?"
)
_MONTH_RANGE_RE = re.compile(
    rf"(?P<sm>\d{{1,2}})\s*月\s*(?P<sd>\d{{1,2}})\s*[日号]?开始"
    rf".{{0,30}}?(?:到|至|—|持续到)\s*"
    rf"(?:(?P<em>\d{{1,2}})\s*月\s*)?(?P<ed>\d{{1,2}})\s*[日号]?\s*的?\s*(?P<et>{_CLOCK_PART})?"
)
_SHORT_DEADLINE_RE = re.compile(
    rf"(?P<m>\d{{1,2}})\s*月\s*(?P<d>\d{{1,2}})\s*[日号]?\s*(?P<t>{_CLOCK_PART})?\s*"
    r"(?:截止报名|报名截止|报名截至|报名结束)"
)
_SINGLE_RE = re.compile(
    rf"(?P<date>20\d{{2}}\s*年\s*\d{{1,2}}\s*月\s*\d{{1,2}}\s*[日号]?)\s*(?P<t>{_CLOCK_PART})?"
)

_POSITIVE_LABELS = (
    "报名时间",
    "报名的时间",
    "报名时段",
    "报名窗口",
    "报名日期",
    "报名开始",
)
_DEADLINE_LABELS = ("报名截止", "截止报名", "报名截至", "报名结束")
_GENERIC_POSITIVE = "报名"
_NEGATIVE_LABELS = (
    "缴费", "出生", "年龄", "查询时间", "初审时间", "单位初审", "准考证",
    "笔试", "面试", "体检", "工作经历", "计算截止日期", "报名确认",
    "报名人数", "报名序号",
)
_AFTER_POSITIVE = (
    "报名系统",
    "选择一个职位报名",
    "进行报名",
    "完成报名",
    "报考者登录",
    "考试录用管理信息系统",
)


@dataclass(frozen=True)
class RegistrationWindow:
    start: datetime | None
    end: datetime | None
    evidence: str
    score: int


def _normalize(text: str) -> str:
    value = text or ""
    value = value.replace("︰", ":").replace("∶", ":").replace("：", ":")
    value = re.sub(r"(?<=\d)\s+(?=\d)", "", value)
    value = re.sub(r"\s*([年月日号时])\s*", r"\1", value)
    return re.sub(r"[ \t]+", " ", value)


def _date(value: str, *, year: int | None = None, month: int | None = None) -> datetime | None:
    match = _DATE_RE.search(value or "")
    if match:
        y, m, d = int(match.group("y")), int(match.group("m")), int(match.group("d"))
    else:
        if not year or not month:
            return None
        match = re.search(r"(?:(?P<m>\d{1,2})\s*月\s*)?(?P<d>\d{1,2})\s*[日号]?", value or "")
        if not match:
            return None
        m = int(match.group("m")) if match.group("m") else month
        d = int(match.group("d"))
        y = year
    try:
        return datetime(y, m, d)
    except ValueError:
        return None


def _time(value: str | None, *, default_last: bool) -> tuple[int, int]:
    if not value:
        return (0, 0) if not default_last else (23, 59)
    digits = re.findall(r"\d+", value)
    if not digits:
        return (0, 0) if not default_last else (23, 59)
    hour = min(23, int(digits[0]))
    minute = min(59, int(digits[1])) if len(digits) > 1 else 0
    return hour, minute


def _context_score(context: str, near: str) -> int:
    """near 只覆盖日期前后很短的一段，避免标题里的“初审/缴费”误伤报名时间。"""
    score = 0
    if any(label in near for label in _POSITIVE_LABELS):
        score += 100
    if any(label in near for label in _DEADLINE_LABELS):
        score += 90
    if _GENERIC_POSITIVE in context:
        score += 40
    if any(label in near for label in _NEGATIVE_LABELS):
        score -= 120
    if any(label in context for label in _AFTER_POSITIVE):
        score += 30
    return score


def _candidate(
    start: datetime | None,
    end: datetime | None,
    evidence: str,
    context: str,
    near: str,
) -> RegistrationWindow | None:
    score = _context_score(context, near)
    # 写明具体截止时刻（如 16:00）比只写日期更可信。
    if end is not None and (end.hour, end.minute) != (23, 59):
        score += 15
    if score < 30 or end is None:
        return None
    return RegistrationWindow(start=start, end=end, evidence=evidence.strip()[:240], score=score)


def extract_registration_window(
    text: str | None,
    *,
    published_at: datetime | None = None,
) -> RegistrationWindow | None:
    """返回公告正文里最可信的报名时段；找不到时返回 None。"""
    normalized = _normalize(text or "")
    if not normalized:
        return None
    fallback_year = published_at.year if published_at else datetime.now().year
    candidates: list[RegistrationWindow] = []

    for match in _RANGE_RE.finditer(normalized):
        start = _date(match.group("start"))
        if start is None:
            continue
        end = _date(match.group("end"), year=start.year, month=start.month)
        if end is None:
            continue
        if end.date() < start.date() and "年" not in match.group("end"):
            try:
                end = end.replace(year=end.year + 1) if end.month == 12 and start.month == 1 else end.replace(month=end.month + 1)
            except ValueError:
                pass
        sh, sm = _time(match.group("st"), default_last=False)
        eh, em = _time(match.group("et"), default_last=True)
        start = start.replace(hour=sh, minute=sm)
        end = end.replace(hour=eh, minute=em)
        context = normalized[max(0, match.start() - 90) : match.end() + 300]
        near = normalized[max(0, match.start() - 20) : match.end() + 40]
        item = _candidate(start, end, match.group(0), context, near)
        if item:
            candidates.append(item)

    for match in _MONTH_RANGE_RE.finditer(normalized):
        sm, sd = int(match.group("sm")), int(match.group("sd"))
        em = int(match.group("em")) if match.group("em") else sm
        ed = int(match.group("ed"))
        try:
            start = datetime(fallback_year, sm, sd)
            end = datetime(fallback_year, em, ed)
        except ValueError:
            continue
        eh, emin = _time(match.group("et"), default_last=True)
        end = end.replace(hour=eh, minute=emin)
        context = normalized[max(0, match.start() - 90) : match.end() + 180]
        near = normalized[max(0, match.start() - 20) : match.end() + 40]
        item = _candidate(start, end, match.group(0), context, near)
        if item:
            candidates.append(item)

    for match in _SHORT_DEADLINE_RE.finditer(normalized):
        m, d = int(match.group("m")), int(match.group("d"))
        try:
            end = datetime(fallback_year, m, d)
        except ValueError:
            continue
        eh, emin = _time(match.group("t"), default_last=True)
        end = end.replace(hour=eh, minute=emin)
        context = normalized[max(0, match.start() - 90) : match.end() + 90]
        near = normalized[max(0, match.start() - 20) : match.end() + 40]
        item = _candidate(None, end, match.group(0), context, near)
        if item:
            candidates.append(item)

    for match in _SINGLE_RE.finditer(normalized):
        end = _date(match.group("date"))
        if end is None:
            continue
        eh, emin = _time(match.group("t"), default_last=True)
        end = end.replace(hour=eh, minute=emin)
        context = normalized[max(0, match.start() - 90) : match.end() + 90]
        near = normalized[max(0, match.start() - 20) : match.end() + 40]
        # 单个日期必须出现明确的"报名截止"语义，否则极可能是其他截止日。
        if not any(label in context for label in _DEADLINE_LABELS):
            continue
        item = _candidate(None, end, match.group(0), context, near)
        if item:
            candidates.append(item)

    if not candidates:
        return None
    candidates.sort(key=lambda item: item.score, reverse=True)
    return candidates[0]


def format_datetime(value: datetime | None) -> str:
    if value is None:
        return ""
    if value.hour == 0 and value.minute == 0:
        return value.strftime("%Y-%m-%d")
    return value.strftime("%Y-%m-%d %H:%M")


def window_from_any(value: Any, *, published_at: datetime | None = None) -> RegistrationWindow | None:
    """兼容结构化字段：可能是单日期，也可能是完整报名时段文本。"""
    return extract_registration_window(str(value or ""), published_at=published_at)
