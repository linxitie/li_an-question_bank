"""招考来源环境变量开关测试。"""

from types import SimpleNamespace

from app.services import recruitment_sources as sources_module
from app.services.recruitment_sources import RecruitmentSource


SAMPLE = (
    RecruitmentSource("gd", "广东", "https://gd.example.gov.cn/", enabled=True),
    RecruitmentSource("bj", "北京", "https://bj.example.gov.cn/"),
    RecruitmentSource("tj", "天津", "https://tj.example.gov.cn/"),
)


def test_switch_appends_to_default(monkeypatch):
    monkeypatch.setattr(
        sources_module,
        "settings",
        SimpleNamespace(
            RECRUITMENT_ENABLED_SOURCES="+bj",
            RECRUITMENT_ENABLE_ALL_SOURCES=False,
        ),
    )
    result = sources_module._apply_source_switches(SAMPLE)
    assert {item.code for item in result if item.enabled} == {"gd", "bj"}


def test_switch_exact_codes_override_default(monkeypatch):
    monkeypatch.setattr(
        sources_module,
        "settings",
        SimpleNamespace(
            RECRUITMENT_ENABLED_SOURCES="bj,tj",
            RECRUITMENT_ENABLE_ALL_SOURCES=False,
        ),
    )
    result = sources_module._apply_source_switches(SAMPLE)
    assert {item.code for item in result if item.enabled} == {"bj", "tj"}


def test_switch_enable_all(monkeypatch):
    monkeypatch.setattr(
        sources_module,
        "settings",
        SimpleNamespace(
            RECRUITMENT_ENABLED_SOURCES="",
            RECRUITMENT_ENABLE_ALL_SOURCES=True,
        ),
    )
    result = sources_module._apply_source_switches(SAMPLE)
    assert {item.code for item in result if item.enabled} == {"gd", "bj", "tj"}


def test_switch_defaults_unchanged(monkeypatch):
    monkeypatch.setattr(
        sources_module,
        "settings",
        SimpleNamespace(
            RECRUITMENT_ENABLED_SOURCES="",
            RECRUITMENT_ENABLE_ALL_SOURCES=False,
        ),
    )
    assert sources_module._apply_source_switches(SAMPLE) == SAMPLE
