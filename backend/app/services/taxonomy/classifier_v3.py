# -*- coding: utf-8 -*-
"""题库三层分类 v3。

设计：
- 规范目标只有 91 个 level=2 考点；level=3 通过 parent 归并到 L2。
- 规则词表负责可解释命中，已标注题面的字符 n-gram 近邻负责覆盖词表外表达。
- 低置信输出 review / blocked，不把题静默塞进“其他”。
"""
from __future__ import annotations

import json
import math
import re
import sqlite3
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .canonical import by_subject, children_of_subcategory, point, sc_name, subject_name
from .classifier import normalize_text, options_to_text

RULES_PATH = Path(__file__).with_name("rules") / "canonical_v3.json"
_TAIL_CHARS = 140
_IMAGE_RE = re.compile(r"\[IMAGE:[^\]]*\]")

AUTO_TOTAL = 10.0
AUTO_MARGIN = 3.0
REVIEW_TOTAL = 6.0
REVIEW_MARGIN = 1.0


@lru_cache(maxsize=1)
def _rules() -> Dict[int, dict]:
    data = json.loads(RULES_PATH.read_text(encoding="utf-8"))
    return {int(k): v for k, v in (data.get("points") or {}).items()}


def _weight(kw: str) -> float:
    n = len(kw)
    if n >= 4:
        return 3.0
    if n == 3:
        return 2.0
    if n == 2:
        return 2.0
    return 1.0


@lru_cache(maxsize=2048)
def _pattern(p: str):
    try:
        return re.compile(p)
    except re.error:
        return None


def _parts(question_text: str, options_text: Optional[str], context_text: Optional[str]) -> Optional[dict]:
    stem = normalize_text(question_text)
    opts = normalize_text(options_to_text(options_text))
    body = (stem + "\n" + opts) if opts else stem
    if not body:
        return None
    tail = stem[-_TAIL_CHARS:] if stem else body[-_TAIL_CHARS:]
    ctx = normalize_text(context_text)[:4000] if context_text else ""
    return {"stem": stem, "body": body, "tail": tail, "ctx": ctx, "ctx_cap": 6 if (ctx and len(stem) < 40) else 3}


def _rule_score(p: dict, body: str, tail: str, ctx: str, ctx_cap: int) -> Tuple[float, List[str]]:
    score = 0.0
    hits: List[str] = []
    for kw in p.get("keywords") or []:
        kw = str(kw)
        if not kw:
            continue
        w = _weight(kw)
        if kw in body:
            score += w
            hits.append(kw)
        if kw in tail and kw not in body:
            score += w
            hits.append("尾:" + kw)
    for pat_s in p.get("patterns") or []:
        pat = _pattern(str(pat_s))
        if pat and pat.search(body):
            score += 4.0
            hits.append(str(pat_s))
    if ctx:
        ctx_hits = 0.0
        for kw in p.get("keywords") or []:
            if kw and str(kw) in ctx:
                ctx_hits += 1.0
                hits.append("材料:" + str(kw))
        score += min(ctx_hits, float(ctx_cap))
    for kw in p.get("exclude") or []:
        if kw and str(kw) in body:
            return 0.0, []
    return score, hits


def _grams(text: str, n: int) -> List[str]:
    s = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", text or "")
    if len(s) < n:
        return []
    return [s[i:i + n] for i in range(len(s) - n + 1)]


class ExampleIndex:
    """已标注题面的 n-gram 近邻；不依赖第三方库。"""

    def __init__(self, examples: Sequence[Tuple[int, str, int]]):
        self.point_ids: List[int] = []
        self.doc_norm: List[float] = []
        docs: List[List[str]] = []
        for point_id, text, _qid in examples:
            grams = list(dict.fromkeys(_grams(text, 2) + _grams(text, 3)))
            if not grams:
                continue
            self.point_ids.append(int(point_id))
            docs.append(grams)
        self.n_docs = len(docs)
        df: Dict[str, int] = {}
        for grams in docs:
            for g in grams:
                df[g] = df.get(g, 0) + 1
        self.idf = {g: math.log((self.n_docs + 1) / (d + 1)) + 1.0 for g, d in df.items()}
        self.postings: Dict[str, List[int]] = {}
        norms: List[float] = []
        for i, grams in enumerate(docs):
            norm = 0.0
            for g in grams:
                w = self.idf.get(g, 1.0)
                norm += w * w
                self.postings.setdefault(g, []).append(i)
            norms.append(math.sqrt(norm) or 1.0)
        self.doc_norm = norms

    def query(self, text: str, top_docs: int = 30) -> Tuple[Dict[int, float], List[dict]]:
        if not self.n_docs:
            return {}, []
        grams = list(dict.fromkeys(_grams(text, 2) + _grams(text, 3)))
        if not grams:
            return {}, []
        scores: Dict[int, float] = {}
        qnorm = 0.0
        for g in grams:
            w = self.idf.get(g, 1.0)
            qnorm += w * w
            for i in self.postings.get(g, ()):  # type: ignore[arg-type]
                scores[i] = scores.get(i, 0.0) + w
        qnorm = math.sqrt(qnorm) or 1.0
        ranked = sorted(scores.items(), key=lambda x: (-x[1], x[0]))[:top_docs]
        by_point: Dict[int, float] = {}
        top: List[dict] = []
        for i, raw in ranked:
            sim = raw / (self.doc_norm[i] * qnorm)
            pid = self.point_ids[i]
            by_point[pid] = by_point.get(pid, 0.0) + sim
            top.append({"point_id": pid, "similarity": round(sim, 4)})
        return by_point, top


def load_examples_from_db(limit: int = 8000) -> List[Tuple[int, str, int]]:
    """从当前库已标注可见题读取训练样本；L3 归并到有效 L2。"""
    from app.core.config import settings
    from pathlib import Path as _Path

    db_path = _Path(settings.SQLITE_PATH)
    if not db_path.is_absolute():
        db_path = _Path(__file__).resolve().parents[3] / db_path
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    parent: Dict[int, int] = {}
    for r in con.execute("select point_id, parent_id, level, status from knowledge_point"):
        if int(r["level"] or 0) == 3 and r["parent_id"]:
            parent[int(r["point_id"])] = int(r["parent_id"])
    groups = {
        int(r["id"]): (r["shared_content"] or "")
        for r in con.execute("select id, shared_content from question_groups")
    }
    out: List[Tuple[int, str, int]] = []
    for r in con.execute(
        """select question_id, point_id, question_content, options, group_id
           from question_bank
           where status=1 and audit_status=1 and point_id is not null and point_id != 0
           order by question_id limit ?""",
        (limit,),
    ):
        pid = int(r["point_id"])
        canonical = point(pid)
        if not canonical:
            canonical = point(parent.get(pid))
        if not canonical:
            continue
        text = normalize_text(r["question_content"]) + " " + normalize_text(options_to_text(r["options"]))
        ctx = groups.get(int(r["group_id"] or 0)) if r["group_id"] else ""
        if ctx:
            text += " " + normalize_text(ctx)[:700]
        if text.strip():
            out.append((int(canonical["id"]), text, int(r["question_id"])))
    con.close()
    return out


class ClassifierV3:
    def __init__(self, examples: Optional[Sequence[Tuple[int, str, int]]] = None):
        self.index = ExampleIndex(examples or [])

    def _candidates(self, subject_id: Optional[int], sub_category_id: Optional[int]) -> List[dict]:
        if sub_category_id:
            hit = children_of_subcategory(int(sub_category_id))
            if hit:
                return hit
        if subject_id:
            return by_subject(int(subject_id))
        return by_subject(1) + by_subject(2) + by_subject(3)

    def classify(self,
                 question_text: str,
                 subject_id: Optional[int],
                 sub_category_id: Optional[int] = None,
                 options_text: Optional[str] = None,
                 context_text: Optional[str] = None,
                 question_type: Optional[str] = None) -> Dict[str, Any]:
        parts = _parts(question_text, options_text, context_text)
        if not parts:
            return {"point_id": None, "sub_category_id": None, "subject_id": subject_id,
                    "score": 0.0, "margin": 0.0, "tier": "blocked", "candidates": [],
                    "reason": "空题干/纯图片"}
        candidates = self._candidates(subject_id, sub_category_id)
        if not candidates:
            return {"point_id": None, "sub_category_id": sub_category_id, "subject_id": subject_id,
                    "score": 0.0, "margin": 0.0, "tier": "blocked", "candidates": [],
                    "reason": "无候选考点"}
        sims, top_docs = self.index.query(parts["stem"] + " " + parts["body"])
        scored: List[dict] = []
        for p in candidates:
            pid = int(p["id"])
            rule, hits = _rule_score(p, parts["body"], parts["tail"], parts["ctx"], parts["ctx_cap"])
            if rule <= 0.0 and float(sims.get(pid, 0.0)) <= 0.0:
                continue
            example = min(10.0, float(sims.get(pid, 0.0)) * 14.0)
            # 知识点先验：候选已按 sub_category 收窄；仍给同 sc 一点稳定性
            prior = 2.0 if sub_category_id and int(p.get("sub_category_id") or 0) == int(sub_category_id) else 0.0
            total = rule + example + prior
            scored.append({
                "point_id": pid,
                "name": p.get("name"),
                "sub_category_id": int(p.get("sub_category_id") or 0),
                "score": round(total, 2),
                "rule_score": round(rule, 2),
                "example_score": round(example, 2),
                "hits": hits[:6],
            })
        scored.sort(key=lambda x: (-x["score"], x["point_id"]))
        if not scored:
            return {"point_id": None, "sub_category_id": sub_category_id, "subject_id": subject_id,
                    "score": 0.0, "margin": 0.0, "tier": "blocked", "candidates": [],
                    "reason": "无信号", "top_docs": top_docs[:5]}
        best = scored[0]
        second = scored[1]["score"] if len(scored) > 1 else 0.0
        margin = round(float(best["score"]) - float(second), 2)
        if float(best["score"]) >= AUTO_TOTAL and margin >= AUTO_MARGIN:
            tier = "auto"
        elif float(best["score"]) >= REVIEW_TOTAL and margin >= REVIEW_MARGIN:
            tier = "review"
        else:
            tier = "blocked"
        reason = json.dumps({"hits": best["hits"], "margin": margin,
                             "rule": best["rule_score"], "example": best["example_score"]},
                            ensure_ascii=False)
        return {
            "point_id": int(best["point_id"]),
            "name": best["name"],
            "sub_category_id": int(best["sub_category_id"]),
            "subject_id": subject_id,
            "score": float(best["score"]),
            "margin": margin,
            "tier": tier,
            "candidates": scored[:5],
            "reason": reason,
            "top_docs": top_docs[:5],
        }


_default: Optional[ClassifierV3] = None


def default_classifier() -> ClassifierV3:
    global _default
    if _default is None:
        _default = ClassifierV3(load_examples_from_db())
    return _default


def classify(question_text: str,
             subject_id: Optional[int],
             sub_category_id: Optional[int] = None,
             options_text: Optional[str] = None,
             context_text: Optional[str] = None,
             question_type: Optional[str] = None) -> Dict[str, Any]:
    return default_classifier().classify(
        question_text=question_text,
        subject_id=subject_id,
        sub_category_id=sub_category_id,
        options_text=options_text,
        context_text=context_text,
        question_type=question_type,
    )