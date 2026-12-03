"""每日金句 8 类分类规则（唯一类）。

判定不是"看到第一个词就归"，而是按信号强度打分：
长词/专有词权重高，泛词权重低；分数相同才按固定优先级决出唯一类。
这样「全面从严治党…高质量发展」不会被一个泛经济词抢走，
「营商环境」也不会被泛生态词「环境」误判。
"""
from __future__ import annotations

from typing import Optional

# 顺序即同分时的优先级；前端徽章与后端白名单都以此为准。
QUOTE_CATEGORIES = [
    "公安专题",
    "法治",
    "民生",
    "生态",
    "经济",
    "政治",
    "文化",
    "古典名言",
]

# (类, 词, 权重)。权重只表达"这个词有多能代表该类"，不做概率解释。
_RULES = [
    ("公安专题", (
        ("人民警察", 6), ("公安机关", 6), ("派出所", 5), ("警徽", 5),
        ("警旗", 5), ("警务", 4), ("辅警", 4), ("民警", 4), ("警察", 4),
        ("公安", 4), ("治安", 3), ("忠诚", 2), ("执法", 2),
    )),
    ("法治", (
        ("全面依法治国", 6), ("法治体系", 5), ("法治国家", 5), ("习近平法治思想", 6),
        ("依法治理", 4), ("法治", 4), ("宪法", 4), ("司法", 3), ("立法", 3),
        ("守法", 3), ("依法", 3), ("法律", 3), ("法典", 3), ("法制", 3),
        ("法者", 3), ("法度", 3), ("法令", 3),
    )),
    ("民生", (
        ("共同富裕", 5), ("社会保障", 4), ("民生福祉", 5), ("民生", 4),
        ("群众", 3), ("百姓", 3), ("民心", 3), ("教育", 2), ("医疗", 2),
        ("就业", 2), ("养老", 2), ("住房", 2), ("乡村", 2), ("脱贫", 3),
        ("福祉", 3), ("为民", 2),
    )),
    ("生态", (
        ("生态文明", 5), ("生态修复", 4), ("生态治理", 4), ("生态环境", 4),
        ("碳中和", 4), ("低碳", 3), ("河湖", 3), ("林草", 3), ("绿色", 2),
        ("生态", 3), ("山水", 2), ("自然", 1), ("污染", 3),
    )),
    ("经济", (
        ("新质生产力", 6), ("高质量发展", 5), ("现代化产业", 5), ("营商环境", 5),
        ("改革开放", 4), ("产业发展", 4), ("科技创新", 4), ("经济", 3),
        ("市场", 2), ("产业", 3), ("金融", 3), ("贸易", 3), ("消费", 2),
        ("投资", 2),
    )),
    ("政治", (
        ("全面从严治党", 6), ("中国式现代化", 5), ("民族复兴", 5), ("马克思主义", 5),
        ("中国特色社会主义", 5), ("党的建设", 5), ("治国", 3), ("治理", 2),
        ("党建", 4), ("政治", 3), ("制度", 2), ("理论", 2), ("主义", 2),
        ("党", 3), ("国家", 2), ("人民", 2),
    )),
    ("文化", (
        ("文化自信", 5), ("传统文化", 5), ("文化遗产", 5), ("文旅融合", 5),
        ("文化", 3), ("文明", 2), ("诗词", 3), ("读书", 3), ("品德", 3),
        ("修养", 3), ("文艺", 3), ("道德", 3), ("家风", 3), ("精神", 1),
    )),
]

_CLASSIC_SOURCES = (
    "论语", "孟子", "大学", "中庸", "道德经", "老子", "庄子", "诗经",
    "尚书", "礼记", "周易", "左传", "管子", "韩非子", "史记", "资治通鉴",
    "荀子", "墨子", "孙子兵法", "古文观止", "唐诗", "宋词", "苏轼", "杜甫",
    "李白", "白居易", "王阳明", "朱熹", "张居正", "顾炎武", "曾国藩",
)

_MAX_HITS = 3


def _text(*values: Optional[str]) -> str:
    return " ".join(str(v or "") for v in values)


def _score(text: str) -> tuple[dict[str, float], dict[str, str]]:
    scores: dict[str, float] = {}
    hits: dict[str, str] = {}
    for category, words in _RULES:
        total = 0.0
        first_hit = ""
        for word, weight in words:
            count = min(text.count(word), _MAX_HITS)
            if count:
                total += weight * count
                if not first_hit:
                    first_hit = word
        if total:
            scores[category] = total
            hits[category] = first_hit
    return scores, hits


def classify_quote(
    content: Optional[str],
    source: Optional[str] = None,
    author: Optional[str] = None,
    old_category: Optional[str] = None,
) -> tuple[str, str]:
    """返回 (category, reason)；reason 只写命中依据，便于审计复判。"""
    text = _text(content, source, author)
    scores, hits = _score(text)
    if scores:
        best = max(
            scores,
            key=lambda c: (scores[c], -QUOTE_CATEGORIES.index(c)),
        )
        # 只有最高分且与次高分有明显差距才采用；否则回落旧类/来源，
        # 避免一句里同时出现「党」和「产业」时被随机词频左右。
        ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
        if len(ranked) == 1 or ranked[0][1] >= ranked[1][1] * 1.25:
            return best, f"命中「{hits[best]}」等词，得分 {scores[best]:.1f}"

    source_text = _text(source, author)
    for name in _CLASSIC_SOURCES:
        if name in source_text:
            return "古典名言", f"古籍/诗词来源「{name}」"

    old = (old_category or "").strip()
    if old in ("品德", "哲理"):
        return "古典名言", f"旧类「{old}」且无强类信号"
    if old == "法治":
        return "法治", "旧类「法治」兜底"
    if old == "民心":
        return "民生", "旧类「民心」兜底"
    if old in ("治国", "党建", "理论"):
        return "政治", f"旧类「{old}」兜底"
    if old == "评论":
        return "文化", "旧类「评论」且无强类信号"
    return "文化", "无强类信号，归文化"


def normalize_category(value: Optional[str]) -> Optional[str]:
    """把外部传入的分类收敛到 8 类白名单；不认识返回 None。"""
    text = (value or "").strip()
    return text if text in QUOTE_CATEGORIES else None
