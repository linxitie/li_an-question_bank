# -*- coding: utf-8 -*-
"""题库三层规范树（3 科目 -> 16 知识点 -> 91 考点）只读访问。

level=3 是细分考点，不是导航层；任何入口都应先归到其 level=2 父节点。
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional

TREE_PATH = Path(__file__).resolve().parents[4] / "docs" / "design" / "题库三层规范树_v1.json"


@lru_cache(maxsize=1)
def load_tree() -> dict:
    return json.loads(TREE_PATH.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def points() -> List[dict]:
    return list(load_tree().get("points") or [])


@lru_cache(maxsize=1)
def point_index() -> Dict[int, dict]:
    return {int(p["id"]): p for p in points()}


@lru_cache(maxsize=1)
def sub_categories() -> Dict[int, dict]:
    return {int(x["id"]): x for x in (load_tree().get("sub_categories") or [])}


@lru_cache(maxsize=1)
def subjects() -> Dict[int, dict]:
    return {int(x["id"]): x for x in (load_tree().get("subjects") or [])}


def by_subject(subject_id: int) -> List[dict]:
    return [p for p in points() if int(p["subject_id"]) == int(subject_id)]


def children_of_subcategory(sub_category_id: int) -> List[dict]:
    return [p for p in points() if int(p["sub_category_id"]) == int(sub_category_id)]


def point(point_id: Optional[int]) -> Optional[dict]:
    if not point_id:
        return None
    return point_index().get(int(point_id))


def parent_of_l3(point_id: Optional[int]) -> Optional[dict]:
    """把 level=3 的 point_id 归到 level=2 父节点；已是 L2 则原样返回。"""
    p = point(point_id)
    if not p:
        return None
    # 规范树只含 L2；L3 不在树内，交给调用方按数据库 parent 解析。
    return p


def canonical_point_for_question(question_point_id: Optional[int], parent_id: Optional[int] = None) -> Optional[dict]:
    """question_bank.point_id 可能是 L2 或 L3；返回 L2 规范节点。"""
    p = point(question_point_id)
    if p:
        return p
    if question_point_id and parent_id:
        return point(parent_id)
    return None


def sc_name(sub_category_id: Optional[int]) -> str:
    if not sub_category_id:
        return ""
    return str(sub_categories().get(int(sub_category_id), {}).get("name") or "")


def subject_name(subject_id: Optional[int]) -> str:
    if not subject_id:
        return ""
    return str(subjects().get(int(subject_id), {}).get("name") or "")


def validate() -> List[str]:
    errs: List[str] = []
    if len(subjects()) != 3:
        errs.append(f"subjects={len(subjects())}")
    if len(sub_categories()) != 16:
        errs.append(f"sub_categories={len(sub_categories())}")
    if len(points()) != 91:
        errs.append(f"points={len(points())}")
    for p in points():
        if int(p.get("level") or 0) != 2:
            errs.append(f"point {p.get('id')} level != 2")
        if int(p.get("sub_category_id") or 0) not in sub_categories():
            errs.append(f"point {p.get('id')} bad sub_category")
        if int(p.get("subject_id") or 0) not in subjects():
            errs.append(f"point {p.get('id')} bad subject")
    return errs
