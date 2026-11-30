# -*- coding: utf-8 -*-
"""扫描件 OCR worker（P1 sidecar 的执行端，跑在 `C:\\ocr-env`，不在主环境）。

为什么是独立脚本：主后端是 Python 3.14、不装 onnxruntime/opencv；OCR 环境是 3.11
（`C:\\ocr-env`）。主进程只负责起子进程 + 读 JSONL，主环境零新增依赖。
方案与 P0 实测见 `docs/plans/扫描件OCR能力_方案_v1.md` §3 / §9。

stdout 协议（一行一个 JSON，**只有这些**；诊断一律走 stderr）：

    {"t":"meta","pages":24,"will_do":24,"dpi":200,"engine":"rapidocr"}
    {"t":"page","page":1,"chars":1245,"secs":9.2,"text":"1、正确答案是：D\\n..."}
    {"t":"page_error","page":7,"message":"..."}
    {"t":"done","pages_done":23,"pages_failed":1,"secs":206.3,"truncated":false}

为什么要 `-u`（无缓冲）：主进程按行读做逐页超时，缓冲会把进度一次性吐出来。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time

#: 每 12px 归为一行（与 P0 PoC 同口径；200dpi 下正文行高约 25–35px）
LINE_BUCKET = 12


def emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def render_png(page, dpi: int) -> bytes:
    """页面 → PNG 字节（不落盘：P0 时落盘是为了出证据图，线上没必要）。"""
    return page.get_pixmap(dpi=dpi).tobytes("png")


def _binarize(cv2, np, png: bytes, thresh: int = 120) -> bytes:
    """去水印：灰度后按阈值二值化，只留深色正文（背景纯白）。

    用途（D10，2026-11-28 实测 2025 广东答案扫描件）：斜向水印把 `本题为选非题，故正确答案为D。`
    整行压住时，原样 OCR 会把这一行**整行漏掉**；二值化后水印（浅灰）被抹平、正文（黑）保留，
    同一页再识一遍就能把结论句捞回来。正文识别质量会略降（`考查`→`考否`），所以只做**补答案**用。
    """
    arr = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    gray = cv2.cvtColor(arr, cv2.COLOR_BGR2GRAY)
    bw = (gray < int(thresh)).astype(np.uint8) * 255
    bw = 255 - bw
    ok, buf = cv2.imencode(".png", bw)
    return buf.tobytes() if ok else png


# ---------------------------------------------------------------------------
# 引擎适配（B 方案，2026-11-28 用户拍板）
#   · `v3`：`rapidocr` 3.x + PP-OCRv6（small / tiny 可选）——实测 tiny 比旧包快约 3 倍；
#   · `legacy`：`rapidocr_onnxruntime`（PP-OCRv3，旧行为，保留回退）；
#   · `auto`：优先 v3，装不上才回退 legacy。
# 两个包返回结构不同（旧包 (list, elapse) / 新包带 .boxes/.txts/.scores 的对象），
# 这里统一适配成 [(box, text, score), ...]，上层 `ocr_page()` 不用改。
# ---------------------------------------------------------------------------
class V3Engine:
    """`rapidocr` 3.x 适配器。`model`: tiny / small / medium / mobile（空=包默认）。"""

    def __init__(self, model: str = "", threads: int = 4):
        from rapidocr import RapidOCR
        from rapidocr.utils.typings import OCRVersion, ModelType

        pars = {"EngineConfig.onnxruntime.intra_op_num_threads": int(threads)}
        mt = getattr(ModelType, (model or "").upper(), None) if model else None
        if mt is not None:
            for m in ("Det", "Rec"):
                pars[f"{m}.ocr_version"] = OCRVersion.PPOCRV6
                pars[f"{m}.model_type"] = mt
        self.eng = RapidOCR(params=pars)
        self.name = f"rapidocr-v3/{model or 'default'}"

    def __call__(self, arr):
        out = self.eng(arr)
        boxes = getattr(out, "boxes", None)
        txts = getattr(out, "txts", None) or []
        scores = getattr(out, "scores", None) or []
        res = []
        for b, t, s in zip(boxes if boxes is not None else [], txts, scores):
            res.append((b, t, float(s)))
        return res


class LegacyEngine:
    """`rapidocr_onnxruntime` 适配器（旧行为，回退用）。"""

    def __init__(self, model: str = "", threads: int = 4):
        from rapidocr_onnxruntime import RapidOCR

        self.eng = RapidOCR()
        self.name = "rapidocr-legacy"

    def __call__(self, arr):
        result = self.eng(arr)
        boxes = result[0] if isinstance(result, tuple) else result
        return list(boxes or [])


def make_engine(kind: str = "auto", model: str = "", threads: int = 4):
    """按 `kind` 造引擎；`auto` 优先新包，失败回退旧包（原因写 stderr）。"""
    kind = (kind or "auto").strip().lower()
    if kind in ("v3", "auto"):
        try:
            return V3Engine(model=model, threads=threads)
        except Exception as exc:                    # noqa: BLE001
            sys.stderr.write(f"rapidocr v3 不可用（{exc}），回退 legacy\n")
            if kind == "v3":
                raise
    return LegacyEngine(model=model, threads=threads)


def ocr_page(engine, cv2, np, png: bytes, *, with_layout: bool = False,
             binarize: bool = False):
    """PNG 字节 → 按"先上后下、同行从左到右"排好的文本行列表。

    T1（2026-11-14）：`with_layout=True` 时返回**带坐标的框**（text/x/y/w/h/score），
    让下游能区分「正文行」和「斜向水印框」（水印框高 187–343px，正文只有 30–34px）。
    默认仍返回纯文本，老调用方零改动。
    `binarize=True`（D10，2026-11-28）：先去水印再识别，用于补被水印压住的结论行。
    """
    if binarize:
        png = _binarize(cv2, np, png)
    arr = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    result = engine(arr)
    boxes = result[0] if isinstance(result, tuple) else result
    items = []
    for box, text, score in (boxes or []):
        if not (text or "").strip():
            continue
        ys = [p[1] for p in box]
        xs = [p[0] for p in box]
        items.append({"y": sum(ys) / len(ys), "x": min(xs),
                      "w": max(xs) - min(xs), "h": max(ys) - min(ys),
                      "text": text.strip(), "score": float(score)})
    items.sort(key=lambda it: (round(it["y"] / LINE_BUCKET), it["x"]))
    if with_layout:
        return items
    return [it["text"] for it in items]


def ocr_document(engine, cv2, np, pymupdf, path: str, dpi: int, max_pages: int,
                 with_layout: bool = False, binarize: bool = False,
                 page_threads: int = 1, engine_kind: str = "auto",
                 model: str = "", pages=None) -> int:
    """识别一份 PDF 并逐事件输出。返回 0=有页成功 / 4=全失败 / 2=PDF 打不开。

    一次性模式与常驻模式**共用**这一段，保证两条路径行为一致（常驻只是模型不重复加载）。
    `with_layout=True` 时每页事件多带 `lines`（带坐标的框），供试卷拆题用水印/缩进判断。

    `page_threads>1`（2026-11-29 提速）：**页级线程池**并行识别，每线程各自持有一个
    `intra_op=1` 的引擎。实测（20 页扫描件，i7-14650HX 24 线程）：单线程 4 intra-op
    32.4s → 8 页线程 18.8s，且答案覆盖完全一致。

    `pages`（2026-11-29 定点补漏）：只识别指定页（**1 基**列表）；给空/None 就整份。
    用途是"定点二值化"——主识别只缺 1 题时，只把那一题所在页去水印重识一遍，
    而不是整份 20 页再跑一遍。
    """
    only = [int(p) for p in (pages or []) if int(p) > 0]
    if page_threads and page_threads > 1:
        return _ocr_document_threaded(cv2, np, pymupdf, path, dpi, max_pages,
                                      with_layout=with_layout, binarize=binarize,
                                      page_threads=int(page_threads),
                                      engine_kind=engine_kind, model=model,
                                      pages=only or None)
    try:
        doc = pymupdf.open(path)
    except Exception as exc:                        # noqa: BLE001
        sys.stderr.write(f"PDF 打不开：{exc}\n")
        emit({"t": "error", "message": f"PDF 打不开：{exc}"[:300]})
        return 2

    total = int(doc.page_count)
    if only:
        page_indexes = [p - 1 for p in only if 1 <= p <= total]
        will_do = len(page_indexes)
    else:
        page_indexes = list(range(min(total, max(1, max_pages))))
        will_do = len(page_indexes)
    emit({"t": "meta", "pages": total, "will_do": will_do,
          "dpi": dpi, "engine": "rapidocr", "layout": bool(with_layout),
          "pages_filter": only or None})

    done = failed = 0
    t_all = time.time()
    for i in page_indexes:
        t0 = time.time()
        try:
            png = render_png(doc[i], dpi)
            lines = ocr_page(engine, cv2, np, png, with_layout=with_layout,
                             binarize=binarize)
        except Exception as exc:                    # noqa: BLE001
            failed += 1
            emit({"t": "page_error", "page": i + 1, "message": str(exc)[:300]})
            continue
        done += 1
        text = "\n".join(it["text"] if isinstance(it, dict) else it for it in lines)
        evt = {"t": "page", "page": i + 1, "chars": len(text),
               "secs": round(time.time() - t0, 2), "text": text}
        if with_layout:
            evt["lines"] = lines
        emit(evt)

    emit({"t": "done", "pages_done": done, "pages_failed": failed,
          "secs": round(time.time() - t_all, 1),
          "truncated": will_do < total})
    doc.close()
    return 0 if done else 4


def _ocr_document_threaded(cv2, np, pymupdf, path: str, dpi: int, max_pages: int,
                           *, with_layout: bool, binarize: bool,
                           page_threads: int, engine_kind: str, model: str,
                           pages=None) -> int:
    """页级线程池版 `ocr_document`（结果仍按页序 emit，进度条不会乱序）。"""
    import threading
    from concurrent.futures import ThreadPoolExecutor

    try:
        doc = pymupdf.open(path)
        total = int(doc.page_count)
        doc.close()
    except Exception as exc:                        # noqa: BLE001
        sys.stderr.write(f"PDF 打不开：{exc}\n")
        emit({"t": "error", "message": f"PDF 打不开：{exc}"[:300]})
        return 2

    only = [int(p) for p in (pages or []) if int(p) > 0]
    if only:
        page_indexes = [p - 1 for p in only if 1 <= p <= total]
    else:
        page_indexes = list(range(min(total, max(1, max_pages))))
    will_do = len(page_indexes)
    page_threads = max(1, min(int(page_threads), max(1, will_do)))
    emit({"t": "meta", "pages": total, "will_do": will_do, "dpi": dpi,
          "engine": "rapidocr", "layout": bool(with_layout),
          "page_threads": page_threads, "pages_filter": only or None})

    local = threading.local()

    def _engine():
        eng = getattr(local, "eng", None)
        if eng is None:
            # 每线程独立引擎 + intra_op=1：onnxruntime session 不跨线程共享更稳，
            # 且实测与共享引擎同速（19.5s vs 19.6s / 20 页）。
            eng = make_engine(engine_kind, model=model, threads=1)
            local.eng = eng
        return eng

    def _one(i: int) -> dict:
        t0 = time.time()
        try:
            # 每页单独开/关文档：PyMuPDF 的 Document 不保证跨线程安全，
            # 开一次只花几毫秒，避免共享 doc 并发渲染偶发崩溃。
            d = pymupdf.open(path)
            try:
                png = render_png(d[i], dpi)
            finally:
                d.close()
            lines = ocr_page(_engine(), cv2, np, png, with_layout=with_layout,
                             binarize=binarize)
        except Exception as exc:                    # noqa: BLE001
            return {"t": "page_error", "page": i + 1, "message": str(exc)[:300]}
        text = "\n".join(it["text"] if isinstance(it, dict) else it for it in lines)
        evt = {"t": "page", "page": i + 1, "chars": len(text),
               "secs": round(time.time() - t0, 2), "text": text}
        if with_layout:
            evt["lines"] = lines
        return evt

    done = failed = 0
    t_all = time.time()
    with ThreadPoolExecutor(max_workers=page_threads) as pool:
        futures = [pool.submit(_one, i) for i in page_indexes]
        for fut in futures:            # 按提交顺序取结果 → 事件天然按页序
            evt = fut.result()
            if evt.get("t") == "page":
                done += 1
            else:
                failed += 1
            emit(evt)

    emit({"t": "done", "pages_done": done, "pages_failed": failed,
          "secs": round(time.time() - t_all, 1),
          "truncated": (not only) and will_do < total})
    return 0 if done else 4


def crop_event(engine, cv2, np, pymupdf, path: str, page_no: int, rect, dpi: int) -> dict:
    """只识别**一页里的一个矩形**（单位 pt）→ `{"t":"crop", ...}`（T4 缺行回收，2026-11-14）。

    为什么收 pt 而不是 px：上层手里的版面坐标是 px，而 px 与渲染 dpi 绑定；
    传 pt 就与 dpi 解耦 —— 300dpi 裁剪重跑后还能换回 200dpi 版面坐标插回原行序。
    """
    doc = pymupdf.open(path)
    try:
        total = int(doc.page_count)
        if not (1 <= page_no <= total):
            raise ValueError(f"页码越界：{page_no}/{total}")
        page = doc[page_no - 1]
        clip = pymupdf.Rect(*[float(v) for v in rect]) & page.rect   # 越界部分裁掉
        if clip.is_empty:
            raise ValueError("裁剪区域不在页面内")
        t0 = time.time()
        png = page.get_pixmap(dpi=dpi, clip=clip).tobytes("png")
        items = ocr_page(engine, cv2, np, png, with_layout=True)
        k = 72.0 / float(dpi)                                      # 像素 → pt
        lines = [{"text": it["text"], "score": it["score"],
                  "x": clip.x0 + it["x"] * k, "y": clip.y0 + it["y"] * k,
                  "w": it["w"] * k, "h": it["h"] * k} for it in items]
        return {"t": "crop", "page": page_no, "secs": round(time.time() - t0, 2),
                "lines": lines}
    finally:
        doc.close()


def images_event(engine, cv2, np, paths) -> dict:
    """识别一批小图（PNG 路径）→ `{"t":"images","results":[...]}`。

    为什么走常驻进程：一页行测答案可能有十几张公式图，逐张起进程会重复加载模型；
    主进程只把 **已经落盘的小图路径** 发过来，worker 只读文件、不写盘。
    单图失败只记在该图结果里，不能让整批 OCR 失败。
    """
    results = []
    for path in paths:
        try:
            with open(path, "rb") as fh:
                png = fh.read()
            items = ocr_page(engine, cv2, np, png, with_layout=True)
            results.append({
                "path": path,
                "text": "\\n".join(it["text"] for it in items),
                "scores": [round(float(it["score"]), 4) for it in items],
            })
        except Exception as exc:                    # noqa: BLE001 — 单图失败不拖垮整批
            results.append({"path": path, "text": "", "scores": [],
                            "error": f"{type(exc).__name__}: {exc}"[:200]})
    return {"t": "images", "results": results}


def serve(engine, cv2, np, pymupdf, *, page_threads: int = 1,
          engine_kind: str = "auto", model: str = "") -> int:
    """**常驻模式**（S-C）：加载一次模型，之后按行收命令、按事件回写。

    协议（stdin 一行一个 JSON）：
      {"cmd":"ping"}                                  -> {"t":"pong"}
      {"cmd":"ocr","path":"...","dpi":200,"max_pages":60}
                                                      -> meta / page* / (page_error)* / done
      {"cmd":"quit"}                                  -> 退出
    """
    emit({"t": "ready", "pid": os.getpid()})
    for raw in sys.stdin:
        line = (raw or "").strip()
        if not line:
            continue
        try:
            cmd = json.loads(line)
        except ValueError:
            emit({"t": "error", "message": "命令不是合法 JSON"})
            continue
        action = cmd.get("cmd")
        if action == "quit":
            break
        if action == "ping":
            emit({"t": "pong", "pid": os.getpid()})
            continue
        if action == "crop":
            try:
                evt = crop_event(engine, cv2, np, pymupdf,
                                 str(cmd.get("path") or ""),
                                 int(cmd.get("page") or 0),
                                 [float(v) for v in (cmd.get("rect") or [])],
                                 int(cmd.get("dpi") or 300))
            except Exception as exc:                # noqa: BLE001 — 单条带失败不能带崩常驻进程
                emit({"t": "error", "message": str(exc)[:300]})
            else:
                emit(evt)
            continue
        if action == "images":
            try:
                evt = images_event(engine, cv2, np,
                                   [str(p) for p in (cmd.get("paths") or [])])
            except Exception as exc:                # noqa: BLE001
                emit({"t": "error", "message": str(exc)[:300]})
            else:
                emit(evt)
            continue
        if action != "ocr":
            emit({"t": "error", "message": f"未知命令 {action}"})
            continue
        ocr_document(engine, cv2, np, pymupdf, str(cmd.get("path") or ""),
                     int(cmd.get("dpi") or 200), int(cmd.get("max_pages") or 60),
                     with_layout=bool(cmd.get("with_layout")),
                     binarize=bool(cmd.get("binarize")),
                     page_threads=int(cmd.get("page_threads") or page_threads),
                     engine_kind=engine_kind, model=model,
                     pages=cmd.get("pages") or None)
    return 0


def default_page_threads() -> int:
    """页级线程数默认值：`OCR_PAGE_THREADS` 显式给了就用，否则 min(8, cpu//3)。

    24 线程机器 → 8（实测最优）；8 核 → 2；4 核 → 1（退回串行路径）。
    """
    raw = (os.environ.get("OCR_PAGE_THREADS") or "").strip()
    if raw:
        try:
            return max(1, int(raw))
        except ValueError:
            pass
    cpu = os.cpu_count() or 4
    return max(1, min(8, cpu // 3))


def main() -> int:
    ap = argparse.ArgumentParser(description="RapidOCR 扫描件识别（JSONL 输出）")
    ap.add_argument("pdf", nargs="?", help="待识别的 PDF 绝对路径（一次性模式）")
    ap.add_argument("--dpi", type=int, default=200)
    ap.add_argument("--max-pages", type=int, default=60)
    ap.add_argument("--serve", action="store_true", help="常驻模式：从 stdin 收命令（S-C）")
    ap.add_argument("--with-layout", action="store_true",
                    help="每页多回带坐标的框（水印/缩进判断用；T1，2026-11-14）")
    ap.add_argument("--page", type=int, default=0,
                    help="只识别这一页（1 基）；与 --clip 一起做条带重跑（T4）")
    ap.add_argument("--clip", default="",
                    help="裁剪矩形 x0,y0,x1,y1（单位 pt）；配合 --page 使用（T4）")
    ap.add_argument("--binarize", action="store_true",
                    help="先去水印再识别（二值化；D10，答案补漏用）")
    ap.add_argument("--pages", default="",
                    help="只识别这些页（1 基，逗号分隔）；给空=整份。定点二值化用")
    ap.add_argument("--engine", default=os.environ.get("OCR_ENGINE", "auto"),
                    help="auto | v3 | legacy（默认 auto：v3 优先、旧包回退）")
    ap.add_argument("--model", default=os.environ.get("OCR_MODEL", "small"),
                    help="v3 模型档位：tiny | small | medium | mobile（默认 small：与随包模型匹配）")
    ap.add_argument("--threads", type=int, default=int(os.environ.get("OCR_THREADS", "4")),
                    help="单进程 onnxruntime 线程数（串行路径用；实测 4 最优）")
    ap.add_argument("--page-threads", type=int, default=default_page_threads(),
                    help="页级并行线程数（>1 时每线程一个 intra_op=1 的引擎；"
                         "实测 8 线程把 20 页扫描件从 32s 降到 19s）")
    args = ap.parse_args()
    page_threads = max(1, int(args.page_threads))

    try:
        import cv2
        import numpy as np
        import pymupdf
    except Exception as exc:                        # noqa: BLE001
        sys.stderr.write(f"OCR 环境不完整：{exc}\n")
        return 3

    # B 方案：默认走 rapidocr v3（PP-OCRv6），--engine legacy 可回退旧包
    engine = make_engine(args.engine, model=args.model, threads=args.threads)
    sys.stderr.write(f"[ocr] engine={engine.name} threads={args.threads} "
                     f"page_threads={page_threads}\n")
    if args.serve:
        return serve(engine, cv2, np, pymupdf, page_threads=page_threads,
                     engine_kind=args.engine, model=args.model)
    if args.page and args.clip:
        rect = [float(v) for v in re.split(r"[, ]+", args.clip.strip()) if v]
        if len(rect) != 4:
            sys.stderr.write("--clip 需要 4 个数（x0,y0,x1,y1，单位 pt）\n")
            return 2
        try:
            emit(crop_event(engine, cv2, np, pymupdf, args.pdf or "",
                            args.page, rect, args.dpi))
        except Exception as exc:                    # noqa: BLE001
            emit({"t": "error", "message": str(exc)[:300]})
            return 4
        return 0
    if not args.pdf:
        sys.stderr.write("一次性模式需要 PDF 路径；常驻模式请加 --serve\n")
        return 2
    return ocr_document(engine, cv2, np, pymupdf, args.pdf, args.dpi, args.max_pages,
                        binarize=args.binarize,
                        with_layout=bool(args.with_layout),
                        page_threads=page_threads,
                        engine_kind=args.engine, model=args.model,
                        pages=[int(v) for v in re.split(r"[, ]+", args.pages.strip()) if v] or None)


if __name__ == "__main__":
    sys.exit(main())
