"""新闻 2.0 分类：6 个业务类 + 全国/省/市地域。

只做规则分类，不调用 LLM；输出唯一 business_category 与唯一 region。
无法判定城市时退回省级（region_code 可信）或全国，绝不伪造城市。
"""
from __future__ import annotations

import re
from typing import Dict, Optional, Tuple

BUSINESS_CATEGORIES = [
    "政策文件",
    "重大会议",
    "英模事迹",
    "公安要闻",
    "基层治理",
    "法治动态",
]

# 旧分类兜底：仅在没有命中任何关键词时使用，保证 100% 有唯一业务类。
_OLD_CODE_FALLBACK = {
    "police_news": "公安要闻",
    "legal_news": "法治动态",
    "policy_news": "政策文件",
    "current_politics": "重大会议",
    "theory": "政策文件",
    "police_education": "公安要闻",
    "party_history": "重大会议",
    "exam_news": "政策文件",
    "rumor_control": "法治动态",
}

# 优先级从高到低；同一级内按命中次数计分，最高分唯一输出。
_BUSINESS_RULES = [
    ("政策文件", [
        "通知", "意见", "办法", "条例", "规定", "决定", "规划", "方案", "细则",
        "印发", "出台", "发布", "修订", "立法计划", "指导意见", "实施办法",
        "政策", "举措", "国务院", "中办", "国办",
    ]),
    ("重大会议", [
        "会议", "大会", "全会", "峰会", "论坛", "研讨会", "座谈会", "部署会",
        "代表大会", "两会", "政治局", "常委会", "党委会", "开幕式", "闭幕式",
        "宣讲会", "读书班", "培训班", "动员会",
    ]),
    ("英模事迹", [
        "英雄", "模范", "先进", "表彰", "荣立", "一等功", "二等功", "三等功",
        "最美", "榜样", "事迹", "烈士", "牺牲", "追授", "先进个人", "先进集体",
        "感动", "标兵", "好民警", "优秀人民警察",
    ]),
    ("公安要闻", [
        "公安", "警察", "民警", "辅警", "派出所", "刑侦", "治安", "交警", "特警",
        "禁毒", "反诈", "抓获", "破获", "缉毒", "追逃", "安保", "警情", "警务",
        "执法办案", "打击", "整治", "专项行动", "警犬", "边检", "移民管理",
    ]),
    ("基层治理", [
        "社区", "街道", "乡镇", "村", "网格", "基层", "治理", "矛盾纠纷", "调解",
        "群众", "居民", "物业", "乡村", "振兴", "民生", "服务窗口", "枫桥经验",
    ]),
    ("法治动态", [
        "法治", "法院", "检察", "司法", "立法", "执法", "普法", "案件", "判决",
        "起诉", "律师", "宪法", "民法典", "刑法", "行政处罚", "行政复议", "庭审",
        "仲裁", "守法", "依法",
    ]),
]

_NEGATIVE = ("招聘", "招考", "广告", "培训班招生", "促销")


def _count_hits(text: str, words: Tuple[str, ...]) -> int:
    score = 0
    for word in words:
        n = text.count(word)
        if n:
            score += min(n, 3)
    return score


def classify_business(
    title: str = "",
    summary: str = "",
    content: str = "",
    source: str = "",
    old_code: str = "",
) -> Dict[str, object]:
    """返回唯一业务类。标题权重最高，正文只取前 2000 字控制成本。"""
    title = (title or "").strip()
    head = (summary or "")[:800]
    body = (content or "")[:2000]
    heavy = title + " " + head
    light = title + " " + head + " " + body + " " + (source or "")

    scores = []
    for name, words in _BUSINESS_RULES:
        # 标题/摘要命中权重 3，正文/来源命中权重 1。
        score = _count_hits(heavy, tuple(words)) * 3 + _count_hits(light, tuple(words))
        scores.append((score, name))
    scores.sort(reverse=True)
    best_score, best = scores[0]

    if best == "公安要闻" and any(w in light for w in _NEGATIVE):
        best_score -= 3
        scores[0] = (best_score, best)
        scores.sort(reverse=True)
        best_score, best = scores[0]

    if best_score > 0:
        return {"business_category": best, "confidence": min(1.0, best_score / 12.0),
                "reason": f"关键词命中 {best_score}"}

    fallback = _OLD_CODE_FALLBACK.get(old_code or "", "公安要闻")
    return {"business_category": fallback, "confidence": 0.5, "reason": f"旧分类兜底 {old_code or '空'}"}


REGION_BY_CODE: Dict[str, str] = {
    "000000": "全国",
    "110000": "北京", "120000": "天津", "130000": "河北", "140000": "山西",
    "150000": "内蒙古", "210000": "辽宁", "220000": "吉林", "230000": "黑龙江",
    "310000": "上海", "320000": "江苏", "330000": "浙江", "340000": "安徽",
    "350000": "福建", "360000": "江西", "370000": "山东", "410000": "河南",
    "420000": "湖北", "430000": "湖南", "440000": "广东", "450000": "广西",
    "460000": "海南", "500000": "重庆", "510000": "四川", "520000": "贵州",
    "530000": "云南", "540000": "西藏", "610000": "陕西", "620000": "甘肃",
    "630000": "青海", "640000": "宁夏", "650000": "新疆", "710000": "台湾",
    "810000": "香港", "820000": "澳门",
}

# 333 个地级行政区（含自治州/地区/盟），按省归组；只用于标题/来源/正文命中。
_CITIES: Dict[str, Tuple[str, str]] = {}
_CITY_GROUPS = {
    "河北": "石家庄市 唐山市 秦皇岛市 邯郸市 邢台市 保定市 张家口市 承德市 沧州市 廊坊市 衡水市",
    "山西": "太原市 大同市 阳泉市 长治市 晋城市 朔州市 晋中市 运城市 忻州市 临汾市 吕梁市",
    "内蒙古": "呼和浩特市 包头市 乌海市 赤峰市 通辽市 鄂尔多斯市 呼伦贝尔市 巴彦淖尔市 乌兰察布市 兴安盟 锡林郭勒盟 阿拉善盟",
    "辽宁": "沈阳市 大连市 鞍山市 抚顺市 本溪市 丹东市 锦州市 营口市 阜新市 辽阳市 盘锦市 铁岭市 朝阳市 葫芦岛市",
    "吉林": "长春市 吉林市 四平市 辽源市 通化市 白山市 松原市 白城市 延边朝鲜族自治州",
    "黑龙江": "哈尔滨市 齐齐哈尔市 鸡西市 鹤岗市 双鸭山市 大庆市 伊春市 佳木斯市 七台河市 牡丹江市 黑河市 绥化市 大兴安岭地区",
    "江苏": "南京市 无锡市 徐州市 常州市 苏州市 南通市 连云港市 淮安市 盐城市 扬州市 镇江市 泰州市 宿迁市",
    "浙江": "杭州市 宁波市 温州市 嘉兴市 湖州市 绍兴市 金华市 衢州市 舟山市 台州市 丽水市",
    "安徽": "合肥市 芜湖市 蚌埠市 淮南市 马鞍山市 淮北市 铜陵市 安庆市 黄山市 滁州市 阜阳市 宿州市 六安市 亳州市 池州市 宣城市",
    "福建": "福州市 厦门市 莆田市 三明市 泉州市 漳州市 南平市 龙岩市 宁德市",
    "江西": "南昌市 景德镇市 萍乡市 九江市 新余市 鹰潭市 赣州市 吉安市 宜春市 抚州市 上饶市",
    "山东": "济南市 青岛市 淄博市 枣庄市 东营市 烟台市 潍坊市 济宁市 泰安市 威海市 日照市 临沂市 德州市 聊城市 滨州市 菏泽市",
    "河南": "郑州市 开封市 洛阳市 平顶山市 安阳市 鹤壁市 新乡市 焦作市 濮阳市 许昌市 漯河市 三门峡市 南阳市 商丘市 信阳市 周口市 驻马店市 济源市",
    "湖北": "武汉市 黄石市 十堰市 宜昌市 襄阳市 鄂州市 荆门市 孝感市 荆州市 黄冈市 咸宁市 随州市 恩施土家族苗族自治州 仙桃市 潜江市 天门市 神农架林区",
    "湖南": "长沙市 株洲市 湘潭市 衡阳市 邵阳市 岳阳市 常德市 张家界市 益阳市 郴州市 永州市 怀化市 娄底市 湘西土家族苗族自治州",
    "广东": "广州市 韶关市 深圳市 珠海市 汕头市 佛山市 江门市 湛江市 茂名市 肇庆市 惠州市 梅州市 汕尾市 河源市 阳江市 清远市 东莞市 中山市 潮州市 揭阳市 云浮市",
    "广西": "南宁市 柳州市 桂林市 梧州市 北海市 防城港市 钦州市 贵港市 玉林市 百色市 贺州市 河池市 来宾市 崇左市",
    "海南": "海口市 三亚市 三沙市 儋州市",
    "四川": "成都市 自贡市 攀枝花市 泸州市 德阳市 绵阳市 广元市 遂宁市 内江市 乐山市 南充市 眉山市 宜宾市 广安市 达州市 雅安市 巴中市 资阳市 阿坝藏族羌族自治州 甘孜藏族自治州 凉山彝族自治州",
    "贵州": "贵阳市 六盘水市 遵义市 安顺市 毕节市 铜仁市 黔西南布依族苗族自治州 黔东南苗族侗族自治州 黔南布依族苗族自治州",
    "云南": "昆明市 曲靖市 玉溪市 保山市 昭通市 丽江市 普洱市 临沧市 楚雄彝族自治州 红河哈尼族彝族自治州 文山壮族苗族自治州 西双版纳傣族自治州 大理白族自治州 德宏傣族景颇族自治州 怒江傈僳族自治州 迪庆藏族自治州",
    "西藏": "拉萨市 日喀则市 昌都市 林芝市 山南市 那曲市 阿里地区",
    "陕西": "西安市 铜川市 宝鸡市 咸阳市 渭南市 延安市 汉中市 榆林市 安康市 商洛市",
    "甘肃": "兰州市 嘉峪关市 金昌市 白银市 天水市 武威市 张掖市 平凉市 酒泉市 庆阳市 定西市 陇南市 临夏回族自治州 甘南藏族自治州",
    "青海": "西宁市 海东市 海北藏族自治州 黄南藏族自治州 海南藏族自治州 果洛藏族自治州 玉树藏族自治州 海西蒙古族藏族自治州",
    "宁夏": "银川市 石嘴山市 吴忠市 固原市 中卫市",
    "新疆": "乌鲁木齐市 克拉玛依市 吐鲁番市 哈密市 昌吉回族自治州 博尔塔拉蒙古自治州 巴音郭楞蒙古自治州 阿克苏地区 克孜勒苏柯尔克孜自治州 喀什地区 和田地区 伊犁哈萨克自治州 塔城地区 阿勒泰地区",
}
for _prov, _names in _CITY_GROUPS.items():
    for _n in _names.split():
        _CITIES[_n] = (_n, _prov)
        # 标题里常省略“市/盟/州”后缀，登记短名；短名冲突时保留先出现的。
        if len(_n) >= 3 and _n[-1] in "市盟州":
            _CITIES.setdefault(_n[:-1], (_n, _prov))
# 直辖市标题通常直接写城市名。
for _municipality in ("北京", "上海", "天津", "重庆", "香港", "澳门"):
    _CITIES.setdefault(_municipality, (_municipality, _municipality.replace("市", "")))


def classify_region(
    region_code: Optional[str],
    title: str = "",
    summary: str = "",
    source: str = "",
    content: str = "",
) -> Dict[str, object]:
    """返回 region/region_level/region_confidence。城市命中优先，其次省码，最后全国。"""
    code = (region_code or "").strip()
    # 城市只在标题/摘要/来源里认，正文常引用外地案例，纳入正文会大面积误挂城市。
    text = (title or "") + " " + (summary or "") + " " + (source or "")

    hits = []
    for key, (display, prov) in _CITIES.items():
        if key in text:
            hits.append((len(key), display, prov))
    if hits:
        hits.sort(reverse=True)
        _, city, prov = hits[0]
        if code and code not in ("000000", "") and REGION_BY_CODE.get(code) not in (prov, None):
            # 省码与城市冲突时以省码为准，避免标题里的外地案例把新闻错挂到别的省。
            prov = REGION_BY_CODE.get(code, prov)
            return {"region": prov, "region_level": "province",
                    "region_confidence": "high", "reason": f"省码优先 {code}"}
        return {"region": city, "region_level": "city",
                "region_confidence": "high", "reason": f"城市命中 {city}"}

    prov = REGION_BY_CODE.get(code, "")
    if prov and prov != "全国":
        return {"region": prov, "region_level": "province",
                "region_confidence": "high", "reason": f"省码 {code}"}

    # 没有省码时，标题/来源出现省名也归到省，避免把“江西……”全判成全国。
    for p_name in set(REGION_BY_CODE.values()):
        if p_name != "全国" and p_name in text:
            return {"region": p_name, "region_level": "province",
                    "region_confidence": "medium", "reason": f"省名命中 {p_name}"}

    return {"region": "全国", "region_level": "national",
            "region_confidence": "low", "reason": "无地域信号"}


def classify_news(
    title: str = "",
    summary: str = "",
    content: str = "",
    source: str = "",
    old_code: str = "",
    region_code: Optional[str] = None,
) -> Dict[str, object]:
    business = classify_business(title, summary, content, source, old_code)
    region = classify_region(region_code, title, summary, source, content)
    return {
        "business_category": business["business_category"],
        "region": region["region"],
        "region_level": region["region_level"],
        "confidence": round(min(float(business["confidence"]), 1.0), 3),
        "tier": "auto" if business["confidence"] >= 0.5 else "review",
        "reason": business["reason"] + "；" + str(region["reason"]),
        "region_confidence": region["region_confidence"],
    }
