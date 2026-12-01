"""启动耗时测量（P1，2026-12-01）。

为什么要有它：启动预算必须是可测的数字，不能靠体感。脚本用 sqlite3.backup()
把生产库复制成临时副本（R10：WAL 模式下禁止直接 copy 主库），起一个临时
uvicorn，分别记录「/health 首次 200」与「/readyz 就绪」的耗时。

用法（在 backend/ 目录下）：
    python scripts/measure_startup.py                    # 默认读 ./data/question_bank.db
    python scripts/measure_startup.py --source "D:/.../question_bank.db" --port 8124
    python scripts/measure_startup.py --budget-ready-ms 4000   # 超预算退出码 3
    python scripts/measure_startup.py --warm-runs 2             # 测两次，预算只判第二次（稳态）
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _free_port(preferred: int) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind(("127.0.0.1", preferred))
            return preferred
        except OSError:
            sock.bind(("127.0.0.1", 0))
            return int(sock.getsockname()[1])


def _copy_db(source: Path, target: Path) -> None:
    """WAL 安全复制：必须用 sqlite3.backup()，不能 shutil.copy2（R10）。"""
    src = sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True)
    dst = sqlite3.connect(target.as_posix())
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


# 显式禁用系统代理：本机若设了 HTTP_PROXY，urllib 会把 127.0.0.1 也送去代理，
# 表现为「服务已起但永远探测不到」，会把启动测量误导成启动失败。
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _get(url: str, timeout: float = 2.0) -> tuple[int, dict]:
    try:
        with _OPENER.open(url, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        return exc.code, {}
    except Exception:
        return 0, {}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="测量后端启动耗时")
    parser.add_argument("--source", default=str(BACKEND_DIR / "data" / "question_bank.db"))
    parser.add_argument(
        "--backend-dir",
        default=str(BACKEND_DIR),
        help="被测量的 backend 目录（默认本脚本所属仓库；可指向另一 worktree 做前后对比）",
    )
    parser.add_argument("--port", type=int, default=8123)
    parser.add_argument("--timeout", type=float, default=300.0, help="总超时（秒）")
    parser.add_argument("--budget-ms", type=int, default=0, help="/health 预算，超出退出码 2")
    parser.add_argument("--budget-ready-ms", type=int, default=0, help="/readyz 预算，超出退出码 3")
    parser.add_argument("--keep-db", action="store_true", help="保留临时数据库副本")
    parser.add_argument(
        "--warm-runs",
        type=int,
        default=1,
        help="在同一份副本上连续启动几次：≥2 时第一次承担一次性迁移，预算只判最后一次（稳态启动）",
    )
    args = parser.parse_args(argv)

    source = Path(args.source)
    if not source.exists():
        print(json.dumps({"error": f"数据库不存在: {source}"}, ensure_ascii=False))
        return 2

    tmpdir = Path(tempfile.mkdtemp(prefix="dsh-startup-"))
    db_copy = tmpdir / "question_bank.db"
    copy_started = time.perf_counter()
    _copy_db(source, db_copy)
    copy_seconds = time.perf_counter() - copy_started

    backend_dir = Path(args.backend_dir).resolve()
    if not (backend_dir / "app" / "main.py").exists():
        print(json.dumps({"error": f"backend 目录无效: {backend_dir}"}, ensure_ascii=False))
        return 2

    port = _free_port(args.port)
    boot_count = max(1, args.warm_runs)
    runs: list[dict] = []
    log_output = ""
    # 为什么可能要跑多次：首次启动会承担一次性迁移与索引重建，那是升级成本、
    # 不是常态启动成本。判稳态必须把「下次开机」测出来，否则门禁会把一次性开销
    # 当成永久回归，逼人放宽阈值（那是把门禁调松，不是修问题）。
    for index in range(boot_count):
        port = _free_port(port)
        run = _boot(db_copy, backend_dir, port, args.timeout)
        log_output = run.pop("log", "")
        run["run"] = index + 1
        run["warm"] = index > 0
        runs.append(run)
        if run["health_s"] is None:
            print(json.dumps({"error": "启动失败", "runs": runs, "db_copy_s": round(copy_seconds, 2)}, ensure_ascii=False, indent=2))
            tail = "\n".join(log_output.strip().splitlines()[-20:])
            print("启动失败，最后 20 行日志:\n" + tail)
            return 1

    measured = runs[-1]  # 预算只判最后一次（warm 时即稳态）
    health_seconds = measured["health_s"]
    ready_seconds = measured["ready_s"]
    startup_ms = measured["startup_ms"]
    result = {
        "health_s": health_seconds,
        "ready_s": ready_seconds,
        "startup_ms": startup_ms,
        "warm": measured["warm"],
        "runs": runs,
        "db_copy_s": round(copy_seconds, 2),
        "db_bytes": db_copy.stat().st_size if db_copy.exists() else None,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))

    exit_code = 0
    if args.budget_ms and health_seconds * 1000 > args.budget_ms:
        print(f"[FAIL] /health {health_seconds:.2f}s > 预算 {args.budget_ms}ms")
        exit_code = 2
    if args.budget_ready_ms:
        ready_ms = startup_ms.get("ready") or (ready_seconds or 0) * 1000
        if ready_ms > args.budget_ready_ms:
            print(f"[FAIL] ready {ready_ms}ms > 预算 {args.budget_ready_ms}ms")
            exit_code = 3
        else:
            print(f"[PASS] ready {ready_ms}ms <= 预算 {args.budget_ready_ms}ms")
    if exit_code == 0:
        scope = "稳态(warm)" if measured["warm"] else "首次(cold)"
        print(f"[PASS] {scope} /health {health_seconds:.2f}s ready {ready_seconds or 0:.2f}s")

    if not args.keep_db:
        _cleanup(tmpdir / "question_bank.db")
    else:
        print(f"临时库保留在: {tmpdir}")
    return exit_code


def _boot(db_copy: Path, backend_dir: Path, port: int, timeout: float) -> dict:
    """在同一份库副本上启动一次 uvicorn，测 /health 与 /readyz 的到达时间。"""
    env = dict(os.environ)
    env["SQLITE_PATH"] = str(db_copy)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env["PYTHONUNBUFFERED"] = "1"

    cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "app.main:app",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--log-level",
        "warning",
    ]
    # 子进程日志写文件而不是 PIPE：PIPE 在父进程不读时会写满 64KB 缓冲区，
    # 反而把被测量的进程阻塞住，制造「启动永远不完成」的假故障。
    log_path = db_copy.parent / f"uvicorn-{port}.log"
    log_fh = open(log_path, "w", encoding="utf-8", errors="replace")
    started = time.perf_counter()
    proc = subprocess.Popen(
        cmd,
        cwd=str(backend_dir),
        env=env,
        stdout=log_fh,
        stderr=subprocess.STDOUT,
    )

    health_seconds = None
    ready_seconds = None
    ready_body: dict = {}
    try:
        deadline = started + timeout
        while time.perf_counter() < deadline:
            if proc.poll() is not None:
                break
            code, body = _get(f"http://127.0.0.1:{port}/health")
            if code == 200:
                health_seconds = time.perf_counter() - started
                break
            time.sleep(0.2)
        if health_seconds is not None:
            r_started = time.perf_counter()
            while time.perf_counter() < deadline:
                if proc.poll() is not None:
                    break
                code, body = _get(f"http://127.0.0.1:{port}/readyz")
                if code == 200:
                    ready_seconds = health_seconds + (time.perf_counter() - r_started)
                    ready_body = body
                    break
                time.sleep(0.2)
    finally:
        # 测量脚本主动停掉进程不算服务故障，用 None 与「真的崩了」区分开。
        stopped_by_script = proc.poll() is None
        if stopped_by_script:
            proc.terminate()
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)
        log_fh.close()
        output = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""

    return {
        "health_s": round(health_seconds, 2) if health_seconds else None,
        "ready_s": round(ready_seconds, 2) if ready_seconds else None,
        "startup_ms": ready_body.get("startup_ms") or {},
        "port": port,
        "exit_code": None if stopped_by_script else proc.returncode,
        "log": output,
    }


def _cleanup(path: Path, attempts: int = 5) -> None:
    """Windows 上子进程刚退出时文件可能仍被占用，重试几轮再放弃。"""
    for suffix in ("", "-wal", "-shm"):
        target = Path(str(path) + suffix)
        for _ in range(attempts):
            try:
                target.unlink()
                break
            except FileNotFoundError:
                break
            except PermissionError:
                time.sleep(0.5)


if __name__ == "__main__":
    sys.exit(main())
