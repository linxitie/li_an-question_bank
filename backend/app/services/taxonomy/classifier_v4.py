# -*- coding: utf-8 -*-
"""题库三层分类 v4（高精度分区 + v3 考点词表）。

v3 的问题：入参 sub_category_id 往往本身就是错的，一旦传错，v3 只会在错误
知识点内选考点，出现「数学题→马克思主义」「类比题→逻辑填空」这类硬伤。

v4 先做「高精度分区」：只对题面有明确结构信号的题覆盖知识点，
其余题保留原知识点交给 v3；避免规则误伤。分区命中后，考点只在该知识点内选。
"""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

from .classifier import normalize_text, options_to_text
from .classifier_v3 import ClassifierV3, default_classifier

# 只写高精度信号；宁可不覆盖，也不要把题推到错误分区。
_RE = lambda p: re.compile(p)

_PERCEPTION = _RE(r"同符查找|数字区间定位|字符替换|字符间隔|字符核对")
_STAT = _RE(r"同比|环比|增长率|增长量|增速|比重|占比|年均|平均|百分点|统计|指数|产值|收入|产量|面积|人口|金额|亿元|万元|万吨|万人|相差|最接近|约")
_YEAR = _RE(r"(19|20)\d{2}")
_MATH = _RE(r"多少种|几种|概率|排列组合|工程问题|行程问题|利润问题|浓度问题|年龄问题|容斥|相遇|追及|余数|数列|方案数|顺序种数|不同的.{0,8}(方式|方法|排法|选法)|满减|打折|优惠后|购买.{0,12}件|最大的?\s*直径|最大的?\s*半径|表面积|体积|周长")
_MATH_UNIT = _RE(r"米|厘米|毫米|cm|mm|千米|元|吨|人|天|小时|分钟|万元|%")
_GRAPH = _RE(r"图形|问号处|如图所示")
_ANALOGY = _RE(r"对于.{0,30}相当于|相当于.{0,30}对于")
_DEFINE = _RE(r"是指|定义|概念|所谓")
_LOGIC = _RE(r"削弱|加强|质疑|支持|前提|结论|推出|论证|如果|只有|除非|所有|有些|必然|可能")
_BLANK = _RE(r"填入|划横线|横线处|括号内|____|_{2,}")
_READ = _RE(r"这段文字|该段文字|主旨|意在|主要说明|主要讲述|主要介绍|文章脉络|文章结构|标题|概括最准确|作者想|文段")
_SENT = _RE(r"排序|语序|衔接|病句|标点|下一句")
_POLITICS = _RE(r"习近平|二十大|二十届|马克思主义|唯物|辩证法|哲学原理|中国式现代化|新发展理念|全面从严治党|党的自我革命|政治立场|政治敏锐|方针政策|乡村振兴|共同富裕|就业质量|人民收入|政治定力|实干兴邦|毛泽东|党内斗争|重大战略|区域发展")
_SCIENCE = _RE(r"实验|电路图|受力分析|化学式|遗传|光学|声学|力学|细胞|电流|电压|基因|航天器|轨道|卫星变轨")
# 常识科技（不是科学推理）
_TECH_COMMON = _RE(r"充电器|电磁炉|微波炉|电热毯|电熨斗|生活用电|保险丝|高压电|物理常识|无线充电")
_HISTORY = _RE(r"罗马数字|计数规则|宋朝|唐朝|汉代|明代|清代|朝代|古代|文景之治|贞观之治|开元盛世|书法家|书法")

# 公专（subject_id=3）情境题的强信号。公专题干常把「法条」和「警情处置」
# 混在一段材料里，v3 只按原 sub_category 选点会落到「中国特色社会主义」
# 这类完全无关的考点；这里按处置动作直接定到基本警务能力/刑事执法。
_POLICE_RULES = [
    (81, 15, _RE(r"纠纷|调解|矛盾")),
    (93, 15, _RE(r"赌博|嫖娼|吸毒|斗殴|扰乱|治安案件|行政拘留|治安处罚")),
    (88, 15, _RE(r"接警|处警|110|报警|警情")),
    (87, 15, _RE(r"巡逻|巡查|步巡|巡逻组|巡逻路线|设卡")),
    (71, 14, _RE(r"盗窃|抢劫|抢夺|诈骗|杀人|故意伤害|强奸|贩毒|走私|经济犯罪|刑事犯罪|侦查|讯问|搜查|拘留|逮捕|取保候审|监视居住|立案|破案|追逃|现场勘查|证据|合议庭|开庭|审判|诉讼")),
    (87, 15, _RE(r"盘查|盘问")),
    (80, 15, _RE(r"调研|调查|问卷|统计|抽样")),
    (84, 15, _RE(r"信息收集|监控|取款|银行卡|轨迹|数据")),
    (79, 15, _RE(r"服务群众|接待|上访|群众工作")),
    (64, 1, _RE(r"警服|警容|警纪|借.{0,6}警服")),
]

# 高精度点覆盖：仅在分区已确定时使用
POINT_RULES = [
    (23, _RE(r"对于.{0,30}相当于|相当于.{0,30}对于")),
    (23, _RE(r"^[^。；：\n]{1,20}(?:[：:][^。；：\n]{1,20}){1,3}$")),
    (21, _RE(r"图形|问号处")),
    (13, _RE(r"填入|划横线|横线处|括号内|____")),
    (14, _RE(r"这段文字|该段文字|主旨|意在|主要说明|主要讲述|主要介绍|文章脉络|文章结构|标题|概括最准确|作者想|文段")),
    (15, _RE(r"排序|语序|衔接|病句|标点|下一句")),
    (19, _RE(r"数列|下一个数|数字推理")),
    (20, _RE(r"多少种|几种|概率|排列组合|工程问题|行程问题|利润问题|浓度问题|年龄问题|容斥|相遇|追及|余数|方案数|顺序种数|满减|打折|优惠后|购买.{0,12}件|最大的?\s*直径|最大的?\s*半径")),
    (11, _RE(r"充电器|电磁炉|微波炉|电热毯|电熨斗|生活用电|保险丝|高压电|物理常识|无线充电")),
    (7, _RE(r"罗马数字|计数规则|宋朝|唐朝|汉代|明代|清代")),
    (3, _RE(r"哲学原理|唯物|辩证法")),
    (1, _RE(r"就业质量|人民收入|政治定力|实干兴邦")),
    (4, _RE(r"重大战略|区域发展|国家发展重大战略")),
]

_SC_MAP = {
    "perception": 7, "stat": 6, "math": 4, "judge": 5, "verbal": 3,
    "politics": 1, "science": 16, "common": 2,
}

def _section(body: str, ctx: str) -> Optional[str]:
    first = (body.splitlines() or [""])[0]
    if _PERCEPTION.search(body):
        return "perception"
    if ctx and len(ctx) > 80 and _STAT.search(body):
        return "stat"
    if _STAT.search(body) and _YEAR.search(body) and re.search(r"同比|环比|增长率|增长量|比重|占比|年均|平均|倍|百分点", body):
        return "stat"
    if _MATH.search(body) and (_MATH_UNIT.search(body) or re.search(r"[A-D][.、．]\s*[-+]?\d", body)):
        return "math"
    if _GRAPH.search(body) and re.search(r"[A-D][.、．]\s*[A-D]\b", body):
        return "judge"
    if _ANALOGY.search(body):
        return "judge"
    if (re.search(r"^[^。；：\n]{1,20}(?:[：:][^。；：\n]{1,20}){1,3}$", first)
            and not first.rstrip().endswith(("：", ":"))
            and not re.search(r"下列|不属于|属于|包括|是[：:]?$", first)
            and "\n" not in body and len(body) < 80 and not _POLITICS.search(body)):
        return "judge"
    if _SENT.search(body):
        return "verbal"
    if _BLANK.search(body):
        return "verbal"
    if _READ.search(body):
        return "verbal"
    if _POLITICS.search(body):
        return "politics"
    if _DEFINE.search(body):
        return "judge"
    if _TECH_COMMON.search(body) or _HISTORY.search(body):
        return "common"
    if _SCIENCE.search(body):
        return "science"
    return None


class ClassifierV4:
    def __init__(self, base: Optional[ClassifierV3] = None):
        self.base = base or default_classifier()

    def classify(self,
                 question_text: str,
                 subject_id: Optional[int],
                 sub_category_id: Optional[int] = None,
                 options_text: Optional[str] = None,
                 context_text: Optional[str] = None,
                 question_type: Optional[str] = None) -> Dict[str, Any]:
        stem = normalize_text(question_text)
        opts = normalize_text(options_to_text(options_text))
        body = (stem + "\n" + opts) if opts else stem
        ctx = normalize_text(context_text) if context_text else ""
        if subject_id == 3:
            for pid, psc, pat in _POLICE_RULES:
                if pat.search(body):
                    from .canonical import point as _canon
                    p = _canon(pid)
                    return {"point_id": int(pid), "name": p.get("name") if p else None,
                            "sub_category_id": psc, "subject_id": 3,
                            "score": 40.0, "margin": 20.0, "tier": "auto",
                            "candidates": [], "reason": '{"override":"police"}'}
        sec = _section(body, ctx) if subject_id == 1 else None
        first = (stem.splitlines() or [""])[0]
        if (sec is None and re.search(r"^[^。；：\n]{1,20}(?:[：:][^。；：\n]{1,20}){1,3}$", first)
                and not first.rstrip().endswith(("：", ":"))
                and not re.search(r"下列|不属于|属于|包括|是[：:]?$", first)):
            sec = "judge"
        # 申论/公专不覆盖分区，交给 v3 + 现有 sub_category
        if sec:
            sc = _SC_MAP[sec]
            # 高精度点规则
            point_id = None
            if sec == "judge" and re.search(r"^[^。；：\n]{1,20}(?:[：:][^。；：\n]{1,20}){1,3}$", first):
                point_id = 23
            if point_id is None:
                for pid, pat in POINT_RULES:
                    if pat.search(body):
                        point_id = pid
                        break
            if point_id:
                p = self.base._point_by_id(point_id) if hasattr(self.base, "_point_by_id") else None
                if p is None:
                    from .canonical import point as _canon
                    p = _canon(point_id)
                return {"point_id": int(point_id), "name": p.get("name") if p else None,
                        "sub_category_id": sc, "subject_id": subject_id,
                        "score": 40.0, "margin": 20.0, "tier": "auto",
                        "candidates": [], "reason": '{"override":"%s"}' % sec}
            res = self.base.classify(question_text, subject_id, sc, options_text, context_text, question_type)
            res["reason"] = (res.get("reason") or "")[:80] + ',"override":"%s"' % sec
            # 分区明确但考点不确定：至少不 block，落最佳点并标 review
            if res.get("tier") == "blocked" and res.get("point_id"):
                res["tier"] = "review"
            return res
        res = self.base.classify(question_text, subject_id, sub_category_id, options_text, context_text, question_type)
        if res.get("tier") == "blocked" and res.get("point_id") and float(res.get("score") or 0) >= 4.0 and float(res.get("margin") or 0) >= 1.5:
            res["tier"] = "review"
        return res


_default_v4: Optional[ClassifierV4] = None

def default_classifier_v4() -> ClassifierV4:
    global _default_v4
    if _default_v4 is None:
        _default_v4 = ClassifierV4()
    return _default_v4

def classify_v4(question_text: str, subject_id: Optional[int], sub_category_id: Optional[int] = None,
                options_text: Optional[str] = None, context_text: Optional[str] = None,
                question_type: Optional[str] = None) -> Dict[str, Any]:
    return default_classifier_v4().classify(question_text, subject_id, sub_category_id, options_text, context_text, question_type)
