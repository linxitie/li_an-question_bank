#!/usr/bin/env python3
"""P5 轻量只读压测：只打 GET，不写业务数据。

用途：
- 发布前确认首页/题库在目标并发下没有明显劣化；
- 结果写 JSON，作为 P5 性能证据的一部分；
- 不做浏览器渲染，渲染性能由 e2e 检查覆盖。

示例：
  python deploy/tests/perf/load.py --path /api/questions/?page=1&page_size=20 \
    --requests 200 --concurrency 10 --max-p95-ms 1500
"""

from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List


def one(url: str, token: str, timeout: float) -> Dict[str, Any]:
    headers = {"Accept": "application/json, text/plain, */*"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, headers=headers, method="GET")
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp.read(1024)
            return {"status": resp.status, "ms": (time.perf_counter() - started) * 1000}
    except urllib.error.HTTPError as exc:
        return {"status": exc.code, "ms": (time.perf_counter() - started) * 1000}
    except Exception as exc:  # 超时/连接失败都要计入失败率
        return {"status": 0, "ms": (time.perf_counter() - started) * 1000, "error": str(exc)}


def percentile(values: List[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((p / 100) * (len(ordered) - 1)))))
    return ordered[idx]


def main() -> int:
    parser = argparse.ArgumentParser(description="P5 只读压测")
    parser.add_argument("--base-url", default="http://127.0.0.1:8080")
    parser.add_argument("--path", default="/api/questions/?page=1&page_size=20")
    parser.add_argument("--requests", type=int, default=100)
    parser.add_argument("--concurrency", type=int, default=5)
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--max-p95-ms", type=float, default=1500.0)
    parser.add_argument("--max-error-rate", type=float, default=0.01)
    parser.add_argument("--token", default="")
    parser.add_argument("--out", default="")
    args = parser.parse_args()

    url = args.base_url.rstrip("/") + args.path
    started = time.perf_counter()
    rows: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=max(1, args.concurrency)) as pool:
        futures = [pool.submit(one, url, args.token, args.timeout) for _ in range(args.requests)]
        for fut in as_completed(futures):
            rows.append(fut.result())
    elapsed = time.perf_counter() - started

    ms = [row["ms"] for row in rows]
    errors = [row for row in rows if row["status"] != 200]
    error_rate = len(errors) / len(rows) if rows else 1.0
    p95 = percentile(ms, 95)
    result = {
        "schema": "liankao-perf-v1",
        "url": url,
        "requests": len(rows),
        "concurrency": args.concurrency,
        "elapsed_seconds": round(elapsed, 3),
        "rps": round(len(rows) / elapsed, 2) if elapsed else 0,
        "p50_ms": round(percentile(ms, 50), 1),
        "p95_ms": round(p95, 1),
        "max_ms": round(max(ms) if ms else 0, 1),
        "error_rate": round(error_rate, 4),
        "thresholds": {"max_p95_ms": args.max_p95_ms, "max_error_rate": args.max_error_rate},
        "ok": p95 <= args.max_p95_ms and error_rate <= args.max_error_rate,
        "errors": errors[:5],
    }
    text = json.dumps(result, ensure_ascii=False, indent=2)
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
