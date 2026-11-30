"""招考官方来源配置：默认启用广东/江苏/山东/河南/四川。

其余来源可通过环境变量开启，无需修改本文件：
- RECRUITMENT_ENABLE_ALL_SOURCES=true：开启全部来源；
- RECRUITMENT_ENABLED_SOURCES=bj,tj：精确启用指定来源（覆盖默认值）；
- RECRUITMENT_ENABLED_SOURCES=+bj,tj：在默认来源基础上追加；
- RECRUITMENT_SOURCE_BATCH=1|2|3|4|all：分批逐步开启（累加语义，默认 1）。
  批次1=已验证5省+浙江；批次2=华北东北10省；批次3=华东华中西北+兵团；批次4=公安专项（=all）。
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from urllib.parse import urlparse

from app.core.config import settings


@dataclass(frozen=True)
class RecruitmentSource:
    code: str
    name: str
    list_url: str
    category: str = "国考省考"
    adapter: str = "http"
    link_regex: str = r"/(?:art|content|post|article|t\d+_|ARTI|20\d{2})"
    enabled: bool = False

    @property
    def host(self) -> str:
        return urlparse(self.list_url).netloc.lower()


SOURCES = (
    RecruitmentSource("gd", "广东人事考试网", "http://rsks.gd.gov.cn/", link_regex=r"/zwgk/gzdt/content/post_\d+\.html$", enabled=True),
    RecruitmentSource("js", "江苏省人事考试网", "http://jshrss.jiangsu.gov.cn/col/col57253/", link_regex=r"/art/20\d{2}/\d{1,2}/\d{1,2}/art_\d+_\d+\.html$", enabled=True),
    RecruitmentSource("sd", "山东人事考试信息网", "http://hrss.shandong.gov.cn/rsks/", link_regex=r"/articles/ch\d+/\d{6}/[a-f0-9-]+\.shtml$", enabled=True),
    RecruitmentSource("hn", "河南人事考试网", "http://www.hnrsks.com", link_regex=r"/article[a-f0-9]+\.html$", enabled=True),
    RecruitmentSource("sc", "四川人事考试专栏", "https://www.scpta.com.cn", adapter="http", link_regex=r"/front/News/info/[a-f0-9]{32}", enabled=True),
    RecruitmentSource("bj", "北京市人事考试网", "http://rsj.beijing.gov.cn/ywsite/bjpta/"),
    RecruitmentSource("tj", "天津人事考试网", "http://hrss.tj.gov.cn/jsdw/rsksw/"),
    RecruitmentSource("heb", "河北省人事考试网", "https://www.hebpta.com.cn"),
    RecruitmentSource("sx", "山西人事考试专栏", "http://rst.shanxi.gov.cn/rsks/"),
    RecruitmentSource("nmg", "内蒙古人事考试网", "http://www.impta.com.cn"),
    RecruitmentSource("ln", "辽宁人事考试网", "https://www.lnrsks.com/"),
    RecruitmentSource("jl", "吉林公务员考试网", "http://www.jlgwyks.cn"),
    RecruitmentSource("hlj", "黑龙江省公务员考试网", "http://www.hljsgwy.org.cn"),
    RecruitmentSource("sh", "上海市公务员局", "https://www.shacs.gov.cn"),
    RecruitmentSource("zj", "浙江人事考试网", "http://www.zjks.com/"),
    RecruitmentSource("ah", "安徽省人事考试网", "http://www.apta.gov.cn", link_regex=r"/[A-Za-z]+/[A-Za-z]+Detail$"),
    RecruitmentSource("fj", "福建省公务员考试录用网", "http://gwykl.fujian.gov.cn", link_regex=r"/news/[a-f0-9-]{36}"),
    RecruitmentSource("jx", "江西人事考试网", "http://www.jxpta.com/"),
    RecruitmentSource("hubei", "湖北省人事考试网", "https://rst.hubei.gov.cn/hbrsksw/"),
    RecruitmentSource("hunan", "湖南人事考试网", "http://www.hunanpea.com/"),
    RecruitmentSource("gx", "广西人事考试网", "http://www.gxpta.com.cn"),
    RecruitmentSource("hainan", "海南省考试局网站", "http://ea.hainan.gov.cn"),
    RecruitmentSource("cq", "重庆市人力资源和社会保障局", "https://rlsbj.cq.gov.cn"),
    RecruitmentSource("gz", "贵州人事考试信息网", "http://www.gzrsks.com.cn"),
    RecruitmentSource("yn", "云岭先锋公务员招录", "http://www.ynylxf.cn/topicweb/ynskslygwy/index.html"),
    RecruitmentSource("xz", "西藏人社厅", "http://hrss.xizang.gov.cn"),
    RecruitmentSource("shaanxi", "陕西人事考试网", "http://www.sxrsks.cn"),
    RecruitmentSource("gs", "甘肃省人事考试网", "http://ks.rst.gansu.gov.cn/ncms/index.shtml"),
    RecruitmentSource("qh", "青海省人事考试信息网", "http://www.qhpta.com/ncms/index.shtml"),
    RecruitmentSource("nx", "宁夏人事考试中心", "http://www.nxpta.com"),
    RecruitmentSource("xj", "新疆人事考试中心", "http://www.xjrsks.com.cn"),
    RecruitmentSource("bt", "新疆生产建设兵团考试信息网", "http://btpta.xjbt.gov.cn"),
    RecruitmentSource("sd_police", "山东省公安厅", "http://gat.shandong.gov.cn", category="公安招警"),
    RecruitmentSource("hlj_police", "黑龙江省公安厅龙警网", "https://gat.hlj.gov.cn/", category="公安招警", link_regex=r"/gat/c\d+/\d{6}/c00_\d+\.shtml"),
    RecruitmentSource("shaanxi_police", "陕西省公安厅", "http://gat.shaanxi.gov.cn", category="公安招警"),
    RecruitmentSource("gs_police", "甘肃省公安厅", "http://www.gsgaw.gov.cn/", category="公安招警"),
    RecruitmentSource("qh_police", "青海省公安厅", "http://www.qhga.gov.cn/", category="公安招警"),
    RecruitmentSource("xj_police", "新疆公安厅", "http://www.xjgat.gov.cn/", category="公安招警"),
)


# 分批逐步开启（累加语义）：批次 1 为已验证省份，批次 4 含全部省级来源 + 公安专项。
_BATCH_1 = frozenset({"gd", "js", "sd", "hn", "sc", "zj"})
_BATCH_2 = _BATCH_1 | frozenset(
    {"bj", "tj", "heb", "sx", "nmg", "ln", "jl", "hlj", "sh", "ah"}
)
_BATCH_3 = _BATCH_2 | frozenset(
    {
        "fj", "jx", "hubei", "hunan", "gx", "hainan", "cq",
        "gz", "yn", "xz", "shaanxi", "gs", "qh", "nx", "xj", "bt",
    }
)
_BATCH_4 = _BATCH_3 | frozenset(
    {"sd_police", "hlj_police", "shaanxi_police", "gs_police", "qh_police", "xj_police"}
)
_BATCHES = {"1": _BATCH_1, "2": _BATCH_2, "3": _BATCH_3, "4": _BATCH_4, "all": _BATCH_4}


def _batch_enabled_codes() -> frozenset[str]:
    """按 RECRUITMENT_SOURCE_BATCH 返回该批次及之前所有来源 code（累加）。"""
    raw = str(getattr(settings, "RECRUITMENT_SOURCE_BATCH", "1") or "1").strip().lower()
    return _BATCHES.get(raw, _BATCH_1)


def _apply_source_switches(
    sources: tuple[RecruitmentSource, ...],
) -> tuple[RecruitmentSource, ...]:
    """按环境变量覆盖 enabled 标记；未配置时按批次逐步开启。

    优先级：全开关 > 精确/追加指定 > 批次累加。
    显式指定来源时不受批次限制（便于单省 dry-run 校准）。
    """
    raw = (settings.RECRUITMENT_ENABLED_SOURCES or "").strip()
    append_mode = raw.startswith("+")
    codes = {
        item.strip().lower()
        for item in raw.lstrip("+").split(",")
        if item.strip()
    }
    if settings.RECRUITMENT_ENABLE_ALL_SOURCES or "all" in codes:
        return tuple(replace(source, enabled=True) for source in sources)

    batch_codes = _batch_enabled_codes()
    if not codes:
        # 未显式指定：按批次累加开启（原 enabled=True 的来源始终保留）
        return tuple(
            replace(source, enabled=(source.enabled or source.code in batch_codes))
            for source in sources
        )
    return tuple(
        replace(
            source,
            enabled=(source.enabled or source.code in codes or source.code in batch_codes)
            if append_mode
            else source.code in codes,
        )
        for source in sources
    )


SOURCES = _apply_source_switches(SOURCES)


def source_by_code(code: str) -> RecruitmentSource | None:
    return next((item for item in SOURCES if item.code == code), None)
