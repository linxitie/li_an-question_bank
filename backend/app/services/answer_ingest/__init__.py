# -*- coding: utf-8 -*-
"""答案上传（P4，2026-11-09）对外入口。

调用方只认这些：
  · `parse_answers(...)`  解析答案文件 → 草稿（pdf/docx/xlsx/txt）——同步壳
  · `create_answer_draft` / `fill_answer_draft`  扫描件异步用（P4，2026-11-13）
  · `pdf_text_layer_empty(...)`  判扫描件（路由用来决定同步还是转后台）
  · `items_of` / `draft_brief` / `latest_of`  只读视图
  · `update_items(...)`   人工改/补
  · `apply_draft(...)`    写入 `question_bank.answer` / `answer_analysis`
  · `discard_draft(...)` / `cleanup_expired(...)`
  · `check_paper_match(...)`  A4（2026-11-24）：判断答案是不是这张卷的（不符则不予通过）

`extractor.py` 是纯函数实现细节（四层取答案 + 幻影题号），测试可单独 import。
"""
from .service import (MAX_CONFLICT_RATIO, MIN_COVER_RATIO, AnswerIngestError,
                      apply_draft, check_paper_match, cleanup_expired,
                      create_answer_draft, discard_draft, draft_brief,
                      draft_payload, fill_answer_draft, items_of, latest_of,
                      paper_brief, paper_questions, parse_answer_file,
                      parse_answers,
                      pdf_text_layer_empty, update_items)

__all__ = [
    "MAX_CONFLICT_RATIO", "MIN_COVER_RATIO", "AnswerIngestError", "apply_draft",
    "check_paper_match", "cleanup_expired", "create_answer_draft",
    "discard_draft", "draft_brief", "draft_payload", "fill_answer_draft",
    "items_of", "latest_of", "paper_brief", "paper_questions", "parse_answers",
    "pdf_text_layer_empty", "update_items",
]
