"""启动预算门禁：把"启动要不要 6 秒"从口头承诺变成可执行判定。

为什么不进 gate_all --quick：
    本门禁要真起一次后端并等 /health 200，约 30–60 秒，且需要可用的数据库副本；
    快层门禁（L0/L1-L1H）要求秒级返回、不依赖库。故本门禁单列，由发布前/夜间跑。

为什么用副本库：
    测量会触发建表与迁移；直接用 data/question_bank.db 等于拿唯一事实源做实验（红线 R10）。
    measure_startup.py 已用 sqlite3.backup() 复制，本脚本只负责判定与输出。

用法：
    python scripts/gates/gate_startup_budget.py                 # 默认预算 6000 ms
    python scripts/gates/gate_startup_budget.py --budget-ms 4000
    STARTUP_BUDGET_MS=5000 python scripts/gates/gate_startup_budget.py
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
MEASURE = BACKEND_DIR / "scripts" / "measure_startup.py"


def main() -> int:
    parser = argparse.ArgumentParser()
    # 默认判业务可用（/readyz 的 ready 阶段，目标 ≤4000 ms）；
    # 全量就绪（/health，含调度器）受机器抖动影响大，需显式 --budget-ms 才判。
    parser.add_argument("--budget-ready-ms", type=int, default=int(os.environ.get("STARTUP_READY_BUDGET_MS", "4000")))
    parser.add_argument("--budget-ms", type=int, default=0)
    parser.add_argument("--port", type=int, default=8123)
    # 默认测两次、只判第二次：首次启动要跑一次性迁移与索引重建，那是升级成本。
    # 拿它判日常启动会逼人放宽阈值，等于把门禁调松而不是修问题。
    parser.add_argument("--warm-runs", type=int, default=2)
    args = parser.parse_args()

    if not MEASURE.exists():
        print(f"[gate-startup] 缺少测量脚本: {MEASURE}")
        return 2
    cmd = [
        sys.executable,
        str(MEASURE),
        "--budget-ready-ms",
        str(args.budget_ready_ms),
        "--port",
        str(args.port),
        "--warm-runs",
        str(max(1, args.warm_runs)),
    ]
    if args.budget_ms > 0:
        cmd.extend(["--budget-ms", str(args.budget_ms)])
    # 子进程继承环境，含 SQLITE_PATH 等；透传输出便于排查
    proc = subprocess.run(cmd, cwd=str(BACKEND_DIR), check=False)
    if proc.returncode == 0:
        print(f"[gate-startup] PASS（稳态 ready 预算 {args.budget_ready_ms} ms，共起 {max(1, args.warm_runs)} 次）")
    elif proc.returncode == 3:
        print(f"[gate-startup] FAIL（超过预算：ready {args.budget_ready_ms} ms / full {args.budget_ms or '不判'}）")
    else:
        print(f"[gate-startup] ERROR（测量脚本退出码 {proc.returncode}）")
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
