# -*- coding: utf-8 -*-
"""P1-b（后端）：文档预览数据服务。

为什么单独建服务文件而不是塞进 materials.py：
  · 这个文件里的逻辑（读 docx 页码、pdf 页数、pdf 转页图、docx 转 HTML + 缓存）
    只依赖"文件路径 + sha256"，与 FastAPI/DB 无关，可单独测、可被上传前预览复用；
  · materials.py 已经 4600+ 行，再堆解析细节会继续恶化可读性。

为什么缓存目录放在 backend/storage 下而不是 backend/data：
  `material_files.py` 里已有实测结论——在 OneDrive 里往 backend/data 频繁写新文件
  会触发目录同步扫描，扫描期间 SQLite 被锁，上传/导入接口偶发卡死 30s。
  预览缓存是"高频写、可随时丢弃"的数据，必须避开库目录。
"""
from __future__ import annotations

import json
import os
import re
import zipfile
from pathlib import Path
from typing import Optional

from ..core.config import settings

# 预览缓存根目录（与原件同盘同层，避开 backend/data）
def cache_root() -> Path:
    base = Path(getattr(settings, "MATERIAL_FILES_DIR", "backend/storage/material_files")).resolve()
    root = base.parent / "preview_cache"
    root.mkdir(parents=True, exist_ok=True)
    return root


# 可"系统内直接看"的图片类型；pdf 单独走页图渲染
IMAGE_EXTS = {"png", "jpg", "jpeg", "webp", "gif"}
PDF_EXTS = {"pdf"}
DOCX_EXTS = {"docx"}
# inline 只允许这两个家族：pdf 交给前端页图渲染（不 inline），图片可 inline
INLINE_EXTS = IMAGE_EXTS


def preview_kind(ext: str) -> str:
    e = (ext or "").lower().lstrip(".")
    if e in DOCX_EXTS:
        return "docx"
    if e in PDF_EXTS:
        return "pdf"
    if e in IMAGE_EXTS:
        return "image"
    return "other"


# ---------------- docx：精确页数（Word 写入的 app.xml） ----------------
_APP_XML_PAGES = re.compile(r"<Pages>(\d+)</Pages>")
_APP_XML_WORDS = re.compile(r"<Words>(\d+)</Words>")


def docx_word_pages(path: Path) -> tuple[Optional[int], Optional[int]]:
    """读 docx 包内 `docProps/app.xml` 的 <Pages>/<Words>（Word 保存时写入）。

    返回 (pages, words)。**采信规则**：pages>0 且 words>0 才算有效——
    实测 `04_讲义_正常.docx` 是 Pages=1/Words=0（程序生成），页数字段不可信。
    """
    try:
        with zipfile.ZipFile(path) as z:
            if "docProps/app.xml" not in z.namelist():
                return None, None
            xml = z.read("docProps/app.xml").decode("utf-8", "ignore")
    except Exception:
        return None, None
    mp, mw = _APP_XML_PAGES.search(xml), _APP_XML_WORDS.search(xml)
    pages = int(mp.group(1)) if mp else None
    words = int(mw.group(1)) if mw else None
    if pages is not None and pages > 0 and words is not None and words > 0:
        return pages, words
    return None, words


# ---------------- pdf：页数 + 页图 ----------------
def pdf_page_count(path: Path) -> Optional[int]:
    """用 PyPDF2 读页数（只读 trailer/xref，几毫秒）。失败返回 None。"""
    try:
        from PyPDF2 import PdfReader
        with open(path, "rb") as f:
            return len(PdfReader(f).pages)
    except Exception:
        return None


def pdf_page_png(path: Path, page_no: int, sha256: str, dpi: int = 130) -> Optional[Path]:
    """把 PDF 第 page_no 页（1 起）渲染成 PNG 并缓存。返回缓存路径；失败 None。

    dpi=130 是"看得清又不爆内存"的折中：A4 单页约 1.1MP，PNG 约 60–120KB。
    """
    if page_no < 1:
        return None
    d = cache_root() / "pdf" / (sha256 or "nohash")
    d.mkdir(parents=True, exist_ok=True)
    out = d / f"p{page_no}.png"
    if out.exists() and out.stat().st_size > 0:
        return out
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(str(path))
        try:
            if page_no > doc.page_count:
                return None
            pix = doc.load_page(page_no - 1).get_pixmap(dpi=dpi)
            pix.save(str(out))
        finally:
            doc.close()
    except Exception:
        return None
    return out if out.exists() and out.stat().st_size > 0 else None


# ---------------- docx：转 HTML（带 sha256 磁盘缓存） ----------------
def docx_html(path: Path, sha256: str) -> Optional[dict]:
    """docx → {html, word_count, chapters, pages, words}；按 sha256 缓存 JSON。

    复用 `material_parser.parse_docx()`（导入链路同一个解析器），保证
    "上传后预览" 与 "入库后预览" 看到的是同一份内容。
    HTML 一律过 `material_sanitizer.sanitize_html()`（全站唯一信任边界）。
    """
    d = cache_root() / "docx"
    d.mkdir(parents=True, exist_ok=True)
    cache = d / (f"{sha256 or path.stem}.json")
    if cache.exists() and cache.stat().st_size > 0:
        try:
            data = json.loads(cache.read_text(encoding="utf-8"))
            if data.get("html") is not None:
                return data
        except Exception:
            pass
    try:
        from .material_parser import parse_docx
        from .material_sanitizer import sanitize_html
        parsed = parse_docx(str(path))
        pages, words = docx_word_pages(path)
        data = {
            "html": sanitize_html(parsed.get("html") or ""),
            "word_count": (words or parsed.get("word_count") or 0) or None,
            "chapters": parsed.get("chapters") or [],
            "pages": pages,
            "pages_source": "word_meta" if pages else None,
        }
        cache.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return data
    except Exception:
        return None


def doc_pages_for_file(path: Path, ext: str) -> tuple[Optional[int], str]:
    """统一取页数：pdf 精确；docx 用 Word 元数据；其它 None。返回 (pages, source)。"""
    e = (ext or "").lower().lstrip(".")
    if e == "pdf":
        n = pdf_page_count(path)
        return (n, "pdf") if n else (None, "")
    if e == "docx":
        pages, _ = docx_word_pages(path)
        return (pages, "word_meta") if pages else (None, "")
    return None, ""
