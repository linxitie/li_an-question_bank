# -*- coding: utf-8 -*-
"""导入质量门禁（v11 B2）。

目的：把「入库之后才发现缺选项/缺解析/图片裂」提前到**导入预览阶段**。
每条问题都带稳定 code，前端据此分组展示；block 级问题默认阻止确认入库。

设计原则：
  · 只判可判定的硬缺陷（数量、键重复、答案越界、占位符）；
  · 与内容缺口体检（content_gaps）保持同一套术语，避免两处口径打架；
  · 不猜测缺什么 —— 判断不了就只报警告，交人工。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable

BLOCK = "block"
WARN = "warn"

PRELUDE_RE = re.compile(
    r"[一二三四五六七八九十]\s*、\s*(?:言语理解与表达|数量关系|判断推理|资料分析|"
    r"常识判断|知觉速度与准确性|科学推理|公安专业科目|申论)\s*[:：]"
)
NOISE_RE = re.compile(r"给具体单位型|（待补充）|\(待补充\)")
PLACEHOLDER_RE = re.compile(r"^\s*[（(]?\s*(待补充|略|暂无|无)\s*[）)]?\s*$")
BLANK_MENTION_RE = re.compile(r"横线|划线|空白处|下划线")
BLANK_PLACEHOLDER_RE = re.compile(r"_{2,}|＿{2,}|（\s*）|\(\s*\)")
IMG_SRC_RE = re.compile(r"<img[^>]+src=[\"']([^\"']+)[\"']", re.I)
IMG_MARKER_RE = re.compile(r"\[IMAGE:([0-9a-f]{8}_\d+_\d+)\]", re.I)

_LABELS = {
    "OPT_EMPTY": "选项内容为空",
    "OPT_PLACEHOLDER": "选项是占位文本",
    "OPT_DUP_KEY": "选项键重复",
    "OPT_LE_ONE": "选项少于 2 个",
    "OPT_LT4": "选择题选项少于 4 个",
    "ANS_MISSING": "答案为空",
    "ANS_OUT_OF_RANGE": "答案超出选项范围",
    "ANA_MISSING": "解析为空",
    "STEM_PRELUDE": "题干混入试卷分节说明",
    "STEM_NOISE": "题干/解析带无关尾注",
    "BLANK_MISSING": "提到横线但没有横线占位",
    "IMG_MISSING_FILE": "配图文件不存在",
    "DUP_STEM": "题干重复",
    "DUP_STEM": "题干重复",
}


def _option_pairs(options: Any) -> list[tuple[str, str]]:
    """兼容历史三种写法：list[dict] / list[str] / JSON 字符串。"""
    pairs: list[tuple[str, str]] = []
    if isinstance(options, str):
        import json
        try:
            options = json.loads(options)
        except Exception:
            return pairs
    if isinstance(options, dict):
        options = [{"key": k, "value": v} for k, v in options.items()]
    if not isinstance(options, list):
        return pairs
    for idx, opt in enumerate(options):
        if isinstance(opt, dict):
            key = str(opt.get("key") or opt.get("label") or "").strip().upper()
            val = opt.get("value")
            if val is None:
                val = opt.get("text") or opt.get("content") or ""
        else:
            key, val = chr(65 + idx), opt
        pairs.append((key or chr(65 + idx), str(val or "")))
    return pairs


def _static_root() -> Path:
    return Path(__file__).resolve().parents[3] / "app" / "static"


def _image_exists(url: str) -> bool:
    url = (url or "").strip()
    if not url:
        return False
    if url.startswith("http://") or url.startswith("https://") or url.startswith("data:"):
        return True
    name = url.split("?")[0].rstrip("/").split("/")[-1]
    if not name:
        return False
    root = _static_root()
    return any((root / part / name).exists() for part in ("questions", "images", "uploads"))


def evaluate(items: Iterable[dict], *, check_images: bool = True) -> dict:
    """对一组待入库题目做门禁检查。

    返回 {items: [{index, number, gates:[{code, level, message}]}], summary, blocking}
    """
    results = []
    seen_stems: dict[str, int] = {}
    counts: dict[str, int] = {}

    for idx, q in enumerate(items):
        stem = str(q.get("question_content") or q.get("content") or "")
        analysis = str(q.get("analysis") or q.get("answer_analysis") or "")
        answer = str(q.get("answer") or "").strip()
        qtype = str(q.get("question_type") or q.get("type") or "单选题")
        gates: list[dict] = []

        def add(code: str, level: str = BLOCK, detail: str = "") -> None:
            msg = _LABELS.get(code, code) + (f"：{detail}" if detail else "")
            gates.append({"code": code, "level": level, "message": msg})
            counts[code] = counts.get(code, 0) + 1

        pairs = _option_pairs(q.get("options"))
        # format 是唯一权威；题型名仅做旧数据兜底。申论解析器历史上把题型
        # 标成“简答题”，若只认“论述题/申论题/写作题”就会把申论误判为选择题。
        is_essay = q.get("format") == "essay" or qtype in (
            "论述题", "申论题", "写作题", "简答题",
        )
        if not is_essay:
            keys = [k for k, _ in pairs]
            if len(pairs) <= 1:
                add("OPT_LE_ONE", BLOCK, f"实际 {len(pairs)} 个")
            elif len(pairs) < 4:
                add("OPT_LT4", WARN, f"实际 {len(pairs)} 个")
            if len(set(keys)) != len(keys):
                dup = sorted({k for k in keys if keys.count(k) > 1})
                add("OPT_DUP_KEY", BLOCK, "/".join(dup))
            for key, val in pairs:
                if not val.strip():
                    add("OPT_EMPTY", BLOCK, f"选项 {key}")
                elif PLACEHOLDER_RE.match(val):
                    add("OPT_PLACEHOLDER", WARN, f"选项 {key}")

            if not answer or answer == "待补充":
                add("ANS_MISSING", BLOCK)
            else:
                letters = [c for c in answer.upper() if c.isalpha()]
                if keys and any(c not in keys for c in letters):
                    add("ANS_OUT_OF_RANGE", BLOCK, f"答案 {answer} / 选项 {''.join(keys)}")

        if not analysis.strip():
            add("ANA_MISSING", WARN)

        if PRELUDE_RE.search(stem) or PRELUDE_RE.search(analysis):
            add("STEM_PRELUDE", BLOCK)
        if NOISE_RE.search(stem[-80:]) or NOISE_RE.search(analysis[-80:]):
            add("STEM_NOISE", WARN, "行尾残留")

        if BLANK_MENTION_RE.search(stem) and not BLANK_PLACEHOLDER_RE.search(stem):
            add("BLANK_MISSING", WARN)

        if check_images:
            for url in IMG_SRC_RE.findall(stem + analysis):
                if not _image_exists(url):
                    add("IMG_MISSING_FILE", BLOCK, url.split("/")[-1])
                    break
            # 预览态还是裸占位符（尚未转 <img>）；这里直接核对暂存文件，
            # 避免“图片丢失”拖到入库后才由前端裂图暴露。
            for marker in IMG_MARKER_RE.findall(stem + analysis):
                marker_file = _static_root() / "questions" / f"{marker}.png"
                if not marker_file.exists():
                    add("IMG_MISSING_FILE", BLOCK, f"{marker}.png")
                    break

        norm = re.sub(r"\s+", "", stem)[:120]
        if norm:
            if norm in seen_stems:
                add("DUP_STEM", WARN, f"与第 {seen_stems[norm]} 题重复")
            else:
                seen_stems[norm] = idx + 1

        if gates:
            results.append({
                "index": idx,
                "number": q.get("question_number") or q.get("number") or idx + 1,
                "gates": gates,
            })

    blocking = sum(1 for g in results if any(x["level"] == BLOCK for x in g["gates"]))
    return {
        "items": results,
        "summary": {
            "total": len(list(items)) if not isinstance(items, list) else len(items),
            "flagged": len(results),
            "blocking": blocking,
            "by_code": counts,
            "labels": _LABELS,
        },
    }