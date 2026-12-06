# -*- coding: utf-8 -*-
"""PDF 图片锚定回归：图片与文字行无重叠时也必须落占位符。

2024 甘肃行测 p11/p12 的圆柱/正方形图与最近文字行间隔 > 1pt，旧实现把
best_overlap 初始化成 -1，所有 overlap 都是负数，anchor 永远 -1 后整张图
被 continue 丢弃。这里用合成 PDF 锁住「无重叠仍取最近行」的行为。
"""
import io
import re
from pathlib import Path

import pymupdf
from PIL import Image

from app.services.question_ingest import pdf_reader


def _png_bytes(size=(40, 30), color=(30, 30, 30)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def test_image_far_from_text_line_still_gets_marker():
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 72), "1. 题干文字与图片之间有明显间距", fontsize=12)
    page.insert_image(pymupdf.Rect(72, 130, 192, 220), stream=_png_bytes())
    pdf_bytes = doc.tobytes()
    doc.close()

    text = pdf_reader._extract_text_from_pdf(pdf_bytes, doc_role="question")
    assert "[IMAGE:" in text, text
    key = re.search(r"\[IMAGE:([^\]]+)\]", text).group(1)
    # 清理本次落在 static/questions 的暂存图，避免污染工作区
    staged = Path(__file__).resolve().parents[1] / "app" / "static" / "questions" / (key + ".png")
    if staged.exists():
        staged.unlink()
