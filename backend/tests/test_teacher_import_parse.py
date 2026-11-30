# -*- coding: utf-8 -*-
"""教师端导入回归：申论字段、essay 门禁、解析标记。

为什么只测这几个点：
  · /parse 曾把 format/requirements/material_text 丢掉，导致申论被当选择题；
  · 申论解析器历史题型是“简答题”，门禁必须同时认 format 与题型名；
  · “文章分析”是用户真实文档里的答案/解析分界词，漏掉会把范文全塞进答案。
"""
from app.schemas.schemas import ParsedQuestion
from app.services.question_ingest import gates
from app.services.text_parser import _ESSAY_ANALYSIS_MARK_RE


def test_parsed_question_keeps_essay_fields() -> None:
    q = ParsedQuestion(
        question_number=4,
        question_content="结合给定资料，写一篇议论文。",
        format="essay",
        requirements=["立意鲜明", "1000-1200字"],
        material_text="给定资料……",
        material_titles=["资料4"],
        question_type="简答题",
        answer="参考范文",
        analysis="文章分析",
        score=40,
    )

    assert q.format == "essay"
    assert q.requirements == ["立意鲜明", "1000-1200字"]
    assert q.material_text == "给定资料……"
    assert q.material_titles == ["资料4"]
    assert q.score == 40


def test_essay_gate_does_not_require_options() -> None:
    result = gates.evaluate(
        [{
            "format": "essay",
            "question_type": "简答题",
            "question_content": "结合给定资料，写一篇议论文。",
            "answer": "参考范文",
            "analysis": "文章分析",
        }],
        check_images=False,
    )

    codes = [g["code"] for item in result["items"] for g in item["gates"]]
    assert "OPT_LE_ONE" not in codes
    assert "ANS_MISSING" not in codes
    assert result["summary"]["blocking"] == 0


def test_choice_gate_still_blocks_missing_options() -> None:
    result = gates.evaluate(
        [{
            "format": "choice",
            "question_type": "单选题",
            "question_content": "1+1=?",
            "options": [],
            "answer": "A",
        }],
        check_images=False,
    )

    codes = [g["code"] for item in result["items"] for g in item["gates"]]
    assert "OPT_LE_ONE" in codes
    assert result["summary"]["blocking"] > 0


def test_essay_analysis_marker_covers_article_analysis() -> None:
    assert _ESSAY_ANALYSIS_MARK_RE.search("文章分析：")
    assert _ESSAY_ANALYSIS_MARK_RE.search("范文点评：")
    assert _ESSAY_ANALYSIS_MARK_RE.search("作答分析：")
