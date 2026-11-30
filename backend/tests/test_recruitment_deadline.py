"""报名时间抽取与雷达口径回归（基于真实公告写法）。"""

from datetime import datetime

from app.services.recruitment_deadline import extract_registration_window


def _end(text: str, published: str = "2026-11-25"):
    window = extract_registration_window(text, published_at=datetime.fromisoformat(published))
    return None if window is None else window.end


def test_guangdong_range_with_unicode_colon_and_omitted_month():
    text = (
        "法律法规规定不得录用为公务员的其他情形的人员。 "
        "2026年11月2日9︰00至6日16︰00。 "
        "报考者登录广东省公务员考试录用管理信息系统，选择一个职位报名。"
    )
    window = extract_registration_window(text)
    assert window is not None
    assert window.start == datetime(2026, 11, 2, 9, 0)
    assert window.end == datetime(2026, 11, 6, 16, 0)


def test_zhejiang_range_with_hour_only():
    text = "报名和资格初审报名时间：2026年11月6日9时—11月11日17时。资格初审时间：2026年11月6日9时—11月13日17时。"
    window = extract_registration_window(text)
    assert window is not None
    assert window.end == datetime(2026, 11, 11, 17, 0)


def test_shandong_range_with_spaces_between_digits():
    text = "个人报名 报名时间： 2026 年 1 月 26 日 9:00— 1 月 30 日 16:00 查询时间： 2026 年 1 月 26 日 11:00"
    window = extract_registration_window(text)
    assert window is not None
    assert window.end == datetime(2026, 1, 30, 16, 0)


def test_month_day_deadline_uses_publish_year_and_ignores_unrelated_date():
    text = (
        "计算的截止日期统一设定为2026年12月31日。"
        "报名的时间窗口是从9月20日开始, 一直持续到24日的16:00之前。"
    )
    window = extract_registration_window(text, published_at=datetime(2026, 10, 13))
    assert window is not None
    assert window.end == datetime(2026, 9, 24, 16, 0)


def test_birth_dates_and_payment_window_are_not_deadlines():
    text = (
        "报考年龄为18至38周岁（即1987年11月2日至2008年11月1日期间出生）。"
        "成功报名的报考者，需于2026年11月14日9︰00至16日16︰00，登录原报名系统进行缴费。"
    )
    assert _end(text) is None


def test_single_date_deadline_does_not_crash():
    """单个"报名截止：日期"写法走 SINGLE_RE 分支，必须能正常返回而不抛异常。"""
    window = extract_registration_window("报名截止：2026年11月30日")
    assert window is not None
    assert window.end == datetime(2026, 11, 30, 23, 59)


def test_no_registration_text_returns_none():
    assert _end("笔试科目为行政职业能力测验和申论。") is None
