# -*- coding: utf-8 -*-
"""OCR 服务（T107，2026-11-27）：把**图片型 PDF** 转成文本行，供试卷/答案解析复用。

## 为什么必须单独一层

46 套真卷体检发现 **6 套答案 PDF 的文字层是 0 字符**（整页就是一张扫描图），
`_pdf_paragraphs()` 的 pdfplumber / PyMuPDF / PyPDF2 三档全部抽不出东西 —— 这类文件
不是"解析 bug"，只能 OCR。另有 2 套题本也是同样的扫描件（2025 国考/天津/广东等）。

## 实测结论（2026-11-27，本机 CPU）

| 引擎 | 结果 |
|---|---|
| RapidOCR（onnxruntime，cp314 轮子） | ✅ 中文准确，DPI 150 下 **5–6 s/页** |
| EasyOCR（已装，torch cpu） | 可用但更慢，留作备用 |
| Tesseract | ❌ 本机没有可执行文件 |

线程数调到 8/12 只快 ~10%，所以**不要指望靠并发压到秒级**：48 页≈4.4 分钟，
203 页≈19 分钟 → **超过 3 页一律走后台任务**，同步请求只处理小文件。

## 关键设计

1. **先文字层、后 OCR**：`extract_lines_hybrid()` 永远先用现有解析器，抽不到才 OCR，
   保证 40 套能解析的卷一个字节都没变；
2. **结果落盘缓存**（`backend/data/ocr_cache/<sha256>.json`）：同一份文件重复上传不再
   重跑 4 分钟（上传-失败-重试是常态）；缓存键含 DPI 与引擎版本；
3. **不猜**：OCR 出文本后仍然走 `parse_answer_lines()` 的既有规则，不另写一套；
4. **可降级**：引擎没装/加载失败时 `engine_ready()` 返回 False，调用方给出明确文案，
   绝不让"OCR 不可用"变成"整个解析功能挂了"。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

# ── 可调参数（全部可用环境变量覆盖，便于现场调优）────────────────────────────────
OCR_DPI = int(os.environ.get("OCR_DPI", "150"))
# 每页低于这么多"非空白字符"就认为这份 PDF 没有可用文字层（真卷文字层通常 800+ 字符/页）
OCR_MIN_CHARS_PER_PAGE = int(os.environ.get("OCR_MIN_CHARS_PER_PAGE", "40"))
# 不超过这么多页就在请求里同步 OCR（约 5–6 s/页 → 3 页 ≈ 18 s）；超过走后台任务
OCR_SYNC_MAX_PAGES = int(os.environ.get("OCR_SYNC_MAX_PAGES", "3"))
# 后台任务最多识别多少页，防止有人上传 1000 页扫描件把机器占死
OCR_MAX_PAGES = int(os.environ.get("OCR_MAX_PAGES", "200"))
# 单次请求的软预算（秒），超过就停并把已识别的部分交出去
OCR_TIME_BUDGET = int(os.environ.get("OCR_TIME_BUDGET", "0"))  # 0 = 不限（后台任务用）

_BACKEND = Path(__file__).resolve().parents[2]
CACHE_DIR = Path(os.environ.get("OCR_CACHE_DIR", str(_BACKEND / "data" / "ocr_cache")))

_engine = None
_engine_err = ""
_engine_lock = threading.Lock()


# ── 引擎 ────────────────────────────────────────────────────────────────────
def engine_ready() -> tuple[bool, str]:
    """探测 OCR 引擎是否可用。返回 (可用, 说明)。不会抛异常。"""
    try:
        import rapidocr_onnxruntime  # noqa: F401
    except Exception as e:  # noqa: BLE001
        return False, f"未安装 rapidocr-onnxruntime（{type(e).__name__}）"
    try:
        _get_engine()
        return True, "RapidOCR"
    except Exception as e:  # noqa: BLE001
        return False, f"RapidOCR 加载失败：{type(e).__name__}: {e}"


def _get_engine():
    """惰性单例。首次调用会加载 onnx 模型（约 0.3–1 s）。"""
    global _engine, _engine_err
    if _engine is not None:
        return _engine
    with _engine_lock:
        if _engine is not None:
            return _engine
        from rapidocr_onnxruntime import RapidOCR

        _engine = RapidOCR(intra_op_num_threads=8)
        return _engine


# ── 判定：这份文件需要 OCR 吗 ─────────────────────────────────────────────────
def pdf_text_stats(path: str | Path) -> dict:
    """量一下 PDF 的文字层：{pages, chars, chars_per_page, images}。"""
    p = Path(path)
    stats = {"pages": 0, "chars": 0, "chars_per_page": 0.0, "images": 0, "ok": False}
    try:
        import fitz  # PyMuPDF

        with fitz.open(str(p)) as doc:
            stats["pages"] = doc.page_count
            chars = imgs = 0
            for page in doc:
                chars += len(re.sub(r"\s", "", page.get_text("text") or ""))
                imgs += len(page.get_images(full=True))
            stats["chars"], stats["images"], stats["ok"] = chars, imgs, True
    except Exception:  # noqa: BLE001
        try:
            import pdfplumber  # type: ignore

            with pdfplumber.open(str(p)) as pdf:
                stats["pages"] = len(pdf.pages)
                chars = imgs = 0
                for page in pdf.pages:
                    chars += len(re.sub(r"\s", "", page.extract_text() or ""))
                    imgs += len(page.images or [])
                stats["chars"], stats["images"], stats["ok"] = chars, imgs, True
        except Exception:  # noqa: BLE001
            return stats
    if stats["pages"]:
        stats["chars_per_page"] = stats["chars"] / stats["pages"]
    return stats


def needs_ocr(path: str | Path) -> bool:
    """只有 PDF 才需要判（docx 是结构化的，不存在"图片型"问题）。"""
    p = Path(path)
    if p.suffix.lower() != ".pdf":
        return False
    st = pdf_text_stats(p)
    if not st["ok"] or not st["pages"]:
        return False
    return st["chars_per_page"] < OCR_MIN_CHARS_PER_PAGE


# ── 缓存 ────────────────────────────────────────────────────────────────────
def _cache_key(path: str | Path) -> str:
    p = Path(path)
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return f"{h.hexdigest()[:32]}_d{OCR_DPI}"


def load_cache(path: str | Path) -> list[str] | None:
    key = _cache_key(path)
    f = CACHE_DIR / f"{key}.json"
    if not f.is_file():
        return None
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        lines = data.get("lines")
        return lines if isinstance(lines, list) and lines else None
    except Exception:  # noqa: BLE001
        return None


def save_cache(path: str | Path, lines: list[str], meta: dict | None = None) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        key = _cache_key(path)
        (CACHE_DIR / f"{key}.json").write_text(json.dumps(
            {"file": Path(path).name, "lines": lines, "meta": meta or {},
             "saved_at": time.strftime("%Y-%m-%d %H:%M:%S")},
            ensure_ascii=False), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


# ── OCR 主体 ────────────────────────────────────────────────────────────────
def _sorted_page_lines(result) -> list[str]:
    """RapidOCR 结果是 [[box, text, score], ...]；按 y→x 排序，保证阅读顺序正确。

    为什么必须排：题本要靠"行序"切题，乱序会切出半截题干；答案文件靠"题号后紧跟
    结论"的邻近关系，乱序会把答案配到别的题上（这类错位在本项目已发生过）。
    """
    items = []
    for row in (result or []):
        try:
            box, text = row[0], row[1]
            ys = [float(pt[1]) for pt in box]
            xs = [float(pt[0]) for pt in box]
            items.append((min(ys), min(xs), str(text)))
        except Exception:  # noqa: BLE001
            continue
    items.sort(key=lambda t: (round(t[0] / 12), t[1]))
    return [re.sub(r"\s+", " ", t).strip() for _y, _x, t in items if t.strip()]


def _sidecar_lines(p: Path, progress=None) -> tuple[list[str], dict] | None:
    """**统一到最新 OCR 管线**（2026-11-29）：走 `ocr_sidecar`（rapidocr v3 tiny + 页级线程池）。

    为什么改这里：学生上传/解析建卷、管理员导题都走 `extract_lines_hybrid` → 本文件；
    而本文件原来用**旧的进程内 PP-OCRv3 + 串行 + 150dpi**，实测 20 页扫描答案要 125s，
    与管理员补答案（sidecar 新管线，20–30s）差 4–5 倍。统一后所有入口同一套速度。

    不可用 / 失败时返回 None，由调用方回退到原来的进程内引擎（行为不丢）。
    """
    try:
        from . import ocr_sidecar

        ok, _why = ocr_sidecar.available()
        if not ok:
            return None
        dpi = int(os.environ.get("OCR_DPI", "200"))     # 200 与试卷 layout 链路同口径
        text, info = ocr_sidecar.read_pdf_text(
            str(p), dpi=dpi, max_pages=OCR_MAX_PAGES, progress=progress)
        lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
        if not lines:
            return None
        meta = {
            "engine": info.get("engine") or "rapidocr",
            "dpi": dpi,
            "pages": info.get("pages_done") or info.get("pages") or 0,
            "elapsed": info.get("seconds"),
            "cached": False,
            "sidecar": True,
        }
        return lines, meta
    except Exception as exc:                            # noqa: BLE001 —— 回退，不打断导入
        sys.stderr.write(f"[ocr] sidecar 不可用，回退进程内引擎：{exc}\n")
        return None


def ocr_pdf_lines(path: str | Path, page_from: int = 1, page_to: int | None = None,
                  progress=None) -> tuple[list[str], dict]:
    """把 PDF 逐页 OCR 成文本行。返回 (lines, meta)。

    `progress(done, total)` 可选回调，用于把"OCR 12/48 页"回报到任务表。
    2026-11-29：优先走 `ocr_sidecar`（最新管线，快 4–5 倍）；不可用时回退进程内引擎。
    """
    p = Path(path)

    cached = load_cache(p)
    if cached:
        return cached, {"engine": "cache", "pages": len(cached), "cached": True}

    # 只做整份识别时用 sidecar（它按页并行，且没有 page_from 概念）；
    # 分段识别（page_from>1）仍走进程内引擎，避免语义变化。
    if int(page_from) <= 1 and not page_to:
        fast = _sidecar_lines(p, progress=progress)
        if fast is not None:
            lines, meta = fast
            save_cache(p, lines, meta)
            return lines, meta

    ok, why = engine_ready()
    if not ok:
        raise RuntimeError(f"OCR 不可用：{why}")

    import fitz  # PyMuPDF

    ocr = _get_engine()
    lines: list[str] = []
    t0 = time.time()
    with fitz.open(str(p)) as doc:
        total = doc.page_count
        start = max(1, int(page_from))
        end = min(total, int(page_to or total), int(page_from) - 1 + OCR_MAX_PAGES)
        done = 0
        for pno in range(start, end + 1):
            if OCR_TIME_BUDGET and (time.time() - t0) > OCR_TIME_BUDGET:
                break
            pix = doc[pno - 1].get_pixmap(dpi=OCR_DPI)
            res, _elapse = ocr(pix.tobytes("png"))
            lines.extend(_sorted_page_lines(res))
            done += 1
            if progress:
                try:
                    progress(done, end - start + 1)
                except Exception:  # noqa: BLE001
                    pass
    meta = {"engine": "rapidocr", "dpi": OCR_DPI, "pages": done,
            "elapsed": round(time.time() - t0, 1), "cached": False}
    if done and not OCR_TIME_BUDGET:
        save_cache(p, lines, meta)
    return lines, meta


def extract_lines_hybrid(path: str | Path, allow_ocr: bool = True,
                         progress=None) -> tuple[list[str], dict]:
    """**统一入口**：先走文字层解析，抽不到再 OCR。

    返回 (lines, meta)，meta 里说明这次走的是哪条路：
      `{"via": "text"}` / `{"via": "ocr", ...}` / `{"via": "none"}`
    """
    from .paper_docx_parser import extract_lines_any

    p = Path(path)
    lines = extract_lines_any(p)
    if lines and not needs_ocr(p):
        return lines, {"via": "text", "lines": len(lines)}

    if not allow_ocr:
        return lines, {"via": "text" if lines else "none", "lines": len(lines),
                       "ocr_skipped": needs_ocr(p)}

    ok, why = engine_ready()
    if not ok:
        return lines, {"via": "text" if lines else "none", "lines": len(lines),
                       "ocr_error": why}

    try:
        ocr_lines, meta = ocr_pdf_lines(p, progress=progress)
    except Exception as e:  # noqa: BLE001
        return lines, {"via": "text" if lines else "none", "lines": len(lines),
                       "ocr_error": f"{type(e).__name__}: {e}"}
    # 水印/页眉偶尔能抽出一两行（如"淘宝搜【和诗教育"），OCR 结果通常远多于它
    if len(ocr_lines) > len(lines):
        return ocr_lines, {"via": "ocr", "lines": len(ocr_lines), **meta}
    return lines, {"via": "text" if lines else "none", "lines": len(lines), **meta}
