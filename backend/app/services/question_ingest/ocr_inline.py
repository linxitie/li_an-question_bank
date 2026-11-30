# -*- coding: utf-8 -*-
"""行内小图 OCR：把 [IMAGE:...] 中“能确定是纯文字”的图替换成可搜索文本。

设计口径（2026-11-30 用户确认）：
- 只替换小图（宽<=420、高<=200、面积<=8万像素），大图/整页图一律保留原图；
- 只替换高置信纯文字：每行 score>=0.92、无公式符号、无换行/多行；
- 公式、低置信、OCR 不可用、超时 → 保留原 [IMAGE:...]，绝不静默写错；
- 输出 `<span class="q-img-ocr" data-img-marker="...">文字</span>`，
  前端 sanitizeHtml 白名单已允许 span 与 data-*，可原样渲染。

为什么放在 question_ingest 而不是 ocr_sidecar：这里是“业务判断”（什么图能替换、
怎么替换），sidecar 只负责“把图交给 OCR 并拿回文本”，两层不混。
"""
from __future__ import annotations

import html
import logging
import os
import re
from typing import Dict, List

from .. import ocr_sidecar

logger = logging.getLogger(__name__)

#: 行内小图阈值（与 P0/P3 方案一致；超过即视为图表/整页图，不做文字替换）
SMALL_MAX_W = 420
SMALL_MAX_H = 200
SMALL_MAX_AREA = 80_000
#: 单份文档最多送 OCR 的小图数：防止一份 100+ 图的答案文档把导入拖到几分钟
MAX_IMAGES = 120
#: 每行最低置信度：低于该值宁可保留原图
MIN_SCORE = 0.92
#: 公式/几何符号：只要出现一个就判定“不是纯文字”，保留原图
_FORMULA_CHARS = set('=×÷≠≤≥√∑∫±≈∞∠⊥∥°′″^_{}\\')
#: 明显的 LaTeX/公式残片
_FORMULA_RE = re.compile(r'\\(frac|sqrt|sum|int|times|div)|[_^{}]')
_MARKER_RE = re.compile(r'\[IMAGE:([0-9a-f]{8}_\d+_\d+)\]')


def _stage_dir() -> str:
    """与 pdf_reader / docx_reader 相同的图片暂存目录。"""
    here = os.path.dirname(os.path.abspath(__file__))
    app_dir = os.path.dirname(os.path.dirname(here))
    return os.path.join(app_dir, 'static', 'questions')


def _is_small_image(path: str) -> bool:
    try:
        from PIL import Image
        with Image.open(path) as im:
            w, h = im.size
        return (0 < w <= SMALL_MAX_W and 0 < h <= SMALL_MAX_H
                and w * h <= SMALL_MAX_AREA)
    except Exception:  # noqa: BLE001 — 读不了的图不参与替换
        return False


def _is_safe_text(raw: str, scores: List[float]) -> bool:
    """是否可以用 OCR 文本替换原图：宁可漏替换，不能写错。"""
    text = (raw or '').strip()
    if not text or len(text) > 120:
        return False
    if '\n' in text or '\r' in text:
        return False                         # 多行大概率是公式/版面，保留原图
    if scores and min(float(s) for s in scores) < MIN_SCORE:
        return False
    if any(ch in _FORMULA_CHARS for ch in text):
        return False
    if _FORMULA_RE.search(text):
        return False
    # 至少要有中文或字母/数字，纯标点不替换
    return bool(re.search(r'[\u4e00-\u9fffA-Za-z0-9]', text))


def replace_small_image_markers(text: str) -> str:
    """扫描文本里的图片占位符，把高置信纯文字小图替换成 span；其余原样保留。

    任何 OCR 异常都只记日志并返回原文，不能影响导入主流程。
    """
    if not text or '[IMAGE:' not in text:
        return text
    # 运维开关：OCR 环境故障/导入高峰时可立刻降级为“保留原图”，
    # 不必等 sidecar 探测/超时拖慢整批导入。
    if (os.environ.get('OCR_INLINE') or '1').strip() == '0':
        return text
    markers = list(dict.fromkeys(_MARKER_RE.findall(text)))
    if not markers:
        return text

    stage = _stage_dir()
    candidates: List[Dict[str, str]] = []
    for marker in markers[:MAX_IMAGES]:
        path = os.path.join(stage, f'{marker}.png')
        if os.path.isfile(path) and _is_small_image(path):
            candidates.append({'marker': marker, 'path': path})
    if not candidates:
        return text

    try:
        results = ocr_sidecar.read_images_text(
            [c['path'] for c in candidates],
            timeout=min(120.0, 20.0 + 8.0 * len(candidates)))
    except Exception as exc:  # noqa: BLE001 — OCR 不可用/超时 → 保留原图
        logger.warning('[ocr-inline] 小图 OCR 不可用，保留原图：%s', exc)
        return text

    by_path = {str(r.get('path') or ''): r for r in results if isinstance(r, dict)}
    replaced = 0
    for cand in candidates:
        res = by_path.get(cand['path']) or {}
        raw = str(res.get('text') or '')
        scores = [float(s) for s in (res.get('scores') or []) if isinstance(s, (int, float))]
        if not _is_safe_text(raw, scores):
            continue
        span = ('<span class="q-img-ocr" data-img-marker="{}">{}</span>'
                .format(cand['marker'], html.escape(raw.strip(), quote=False)))
        text = text.replace(f"[IMAGE:{cand['marker']}]", span)
        replaced += 1
    if replaced:
        logger.info('[ocr-inline] 小图转文字 %d/%d 张（其余保留原图）',
                    replaced, len(candidates))
    return text
