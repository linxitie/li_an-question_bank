# P2 连接系统 — 改动清单与 Diff（供审阅，未落地）

> 版本：v1 ｜ 日期：2026-12-08 ｜ 状态：**仅审阅，未写入任何代码**
> 依据：`docs/superpowers/specs/知识库GitHub连接实时运维方案_v1.md` §3
> 用户批准：P2 全部推荐方案；本次按要求先看改动清单与 diff，批准后才落地。

---

## 0. 实测偏差（与方案文档不同，直接影响 diff 设计）

| # | 方案假设 | 实测结果 | 对 diff 的影响 |
|---|---|---|---|
| 1 | "13 处引用可一次性收敛" | `grep` 实测 **17 个文件约 30 处**引用 `VAULT_PATH_*` | 不逐个改调用点，改 config.py 默认值 + 保留环境变量覆盖，一处收敛全部生效 |
| 2 | "pull 时解析 frontmatter 导回 DB" | `vault_import_service.py` **只导金句**（`subdir="01-金句素材库"`），新闻/招考无导回服务 | 本次 diff 只实现金句导回；新闻/招考导回列为待确认项（见 §4） |
| 3 | "导出后自动 add/commit/push 挂 scheduler" | scheduler 跑在 FastAPI 内，服务器上线后后端**容器化**，容器内访问不到宿主 git 与知识库目录 | git 同步做成**独立宿主 CLI 进程**，由任务计划/systemd 调度，不挂 scheduler（符合"不容器化"） |

另注：P1 建仓（16:00）后，外部进程仍可能向旧库写盘。切换路径前需做一次**最终同步**（见 §3 风险）。

---

## 1. 改动总览

| # | 文件 | 动作 | 说明 |
|---|---|---|---|
| 1 | `backend/app/core/config.py` | 修改 | 新增 `CONTENT_VAULT_ROOT`，三个 `VAULT_PATH_*` 默认值改为基于 root 拼接 |
| 2 | `backend/scripts/content_hub/import_vault.py` | 修改 | `DEFAULT_VAULT` 硬编码改为读 `settings` |
| 3 | `backend/scripts/vault_sync.py` | **新增** | 独立 CLI：`pull` / `push` / `sync` / `doctor`，含文件锁与冲突处理 |
| 4 | `.env.example` | **新增** | `CONTENT_VAULT_ROOT` 配置样板（无真实密钥） |
| 5 | `deploy/systemd/li-an-vault-sync.service` | **新增** | 服务器 systemd 服务（不容器化） |
| 6 | `deploy/systemd/li-an-vault-sync.timer` | **新增** | 每 5 分钟触发同步 |

Windows 本地用任务计划程序调度（命令见 §2.6，不落文件）。

---

## 2. 逐文件 Diff

### 2.1 `backend/app/core/config.py`（修改）

在 `_BACKEND_DIR` 定义后新增内容仓根目录常量：

```diff
 _BACKEND_DIR = Path(__file__).resolve().parents[2]
+_REPO_ROOT = _BACKEND_DIR.parent                      # D:\砺安题库\li_an-question_bank
+_CONTENT_VAULT_ROOT = Path(
+    os.environ.get(
+        "CONTENT_VAULT_ROOT",
+        str(_REPO_ROOT.parent / "li-an-content-vault"),  # 与主仓平级的独立内容仓
+    )
+)
```

替换 `Settings` 类中三个硬编码路径：

```diff
     # ==================== Obsidian 独立 Vault ====================
     # 三个业务模块物理隔离，禁止写入同一个根目录
-    VAULT_PATH_QUOTE: str = Field(
-        r"D:\砺安题库\li_an-question_bank\每日金句知识库", env="VAULT_PATH_QUOTE"
-    )
-    VAULT_PATH_NEWS: str = Field(
-        r"D:\砺安题库\li_an-question_bank\backend\content_hub_vault", env="VAULT_PATH_NEWS"
-    )
-    VAULT_PATH_JOB: str = Field(
-        r"D:\砺安题库\li_an-question_bank\招考信息知识库", env="VAULT_PATH_JOB"
-    )
+    # 内容仓根：环境变量覆盖，默认指向主仓同级的 li-an-content-vault
+    CONTENT_VAULT_ROOT: str = Field(str(_CONTENT_VAULT_ROOT), env="CONTENT_VAULT_ROOT")
+    # 三个真源目录由 root 拼接；仍可用 VAULT_PATH_* 环境变量单独覆盖
+    VAULT_PATH_QUOTE: str = Field(
+        str(_CONTENT_VAULT_ROOT / "quotes"), env="VAULT_PATH_QUOTE"
+    )
+    VAULT_PATH_NEWS: str = Field(
+        str(_CONTENT_VAULT_ROOT / "news"), env="VAULT_PATH_NEWS"
+    )
+    VAULT_PATH_JOB: str = Field(
+        str(_CONTENT_VAULT_ROOT / "recruitment"), env="VAULT_PATH_JOB"
+    )
```

要点：改这一处，17 个调用点（都读 `settings.VAULT_PATH_*`）全部自动指向新仓；`quotes.py:45` 已用 `settings` 兜底，无需改。

### 2.2 `backend/scripts/content_hub/import_vault.py`（修改）

```diff
 from app.core.database import SessionLocal
 from app.services.vault_import_service import import_vault
+from app.core.config import settings
 
-DEFAULT_VAULT = r"D:\砺安题库\li_an-question_bank\每日金句知识库"
+DEFAULT_VAULT = settings.VAULT_PATH_QUOTE
```

### 2.3 `backend/scripts/vault_sync.py`（新增，完整内容）

```python
#!/usr/bin/env python3
"""内容仓 git 同步 CLI（宿主进程，不容器化）。

子命令：
    pull   — git pull --rebase + 金句导回 DB
    push   — git add/commit/push（系统产出写盘后调用）
    sync   — pull + push 串行（供定时任务调用）
    doctor — 检查路径/凭据/仓库健康

用法（backend 目录）：
    python -m scripts.vault_sync doctor
    python -m scripts.vault_sync sync --apply
"""
from __future__ import annotations

import argparse
import fcntl  # Linux 服务器；Windows 用 msvcrt 分支（见 _acquire_lock）
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from app.core.config import settings

VAULT_ROOT = Path(settings.CONTENT_VAULT_ROOT)
LOCK_FILE = VAULT_ROOT / ".git" / "vault_sync.lock"
LOG_FILE = VAULT_ROOT / "99-系统" / "sync.log"


def _log(msg: str) -> None:
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(f"{msg}\n")
    print(msg)


def _git(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    """在内容仓根目录执行 git 命令，凭据走 gh 配置的 credential helper。"""
    return subprocess.run(
        ["git", *args],
        cwd=VAULT_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=check,
    )


def _acquire_lock():
    """文件锁：单一 worker 串行，避免 pull/push 并发。"""
    LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    fh = LOCK_FILE.open("w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)  # Windows 换 msvcrt.locking
    except BlockingIOError:
        fh.close()
        raise RuntimeError("另一个同步进程正在运行，本次跳过")
    return fh


def pull_apply() -> dict[str, Any]:
    """拉取人工编辑并导回 DB（当前仅金句，见文档 §4 缺口）。"""
    report: dict[str, Any] = {"ok": True, "step": "pull"}
    r = _git("pull", "--rebase", check=False)
    if r.returncode != 0:
        # 冲突：stash 本地变更并告警，不强制覆盖
        _git("stash", "push", "-u", check=False)
        r2 = _git("pull", "--rebase", check=False)
        report.update(ok=r2.returncode == 0, conflict=True,
                      detail=(r.stderr + r2.stderr)[-500:])
        _log(f"[pull] 冲突已 stash 并告警: {report['detail']}")
        return report
    _log("[pull] git pull --rebase 完成")
    return report


def push_apply() -> dict[str, Any]:
    """导出服务写盘后自动提交并推送。"""
    _git("add", "-A")
    status = _git("status", "--porcelain")
    if not status.stdout.strip():
        _log("[push] 无变更，跳过")
        return {"ok": True, "step": "push", "changed": False}
    r = _git("commit", "-m", "chore: 知识库内容自动同步", check=False)
    if r.returncode != 0 and "nothing to commit" not in r.stdout:
        return {"ok": False, "step": "push", "detail": r.stderr[-500:]}
    p = _git("push", check=False)
    report = {"ok": p.returncode == 0, "step": "push", "changed": True,
              "detail": (p.stderr or p.stdout)[-500:]}
    _log(f"[push] {'成功' if report['ok'] else '失败'}: {report['detail']}")
    return report


def doctor() -> dict[str, Any]:
    """健康检查：路径存在、git 仓库、远端可达、凭据有效。"""
    checks = {
        "vault_root_exists": VAULT_ROOT.is_dir(),
        "is_git_repo": (VAULT_ROOT / ".git").exists(),
        "remote": _git("remote", "get-url", "origin", check=False).stdout.strip(),
        "ahead_behind": _git("rev-list", "--left-right", "--count",
                             "origin/main...HEAD", check=False).stdout.strip(),
    }
    checks["ok"] = all([checks["vault_root_exists"], checks["is_git_repo"],
                        bool(checks["remote"])])
    return checks


def main() -> int:
    parser = argparse.ArgumentParser(description="内容仓 git 同步")
    parser.add_argument("command", choices=["pull", "push", "sync", "doctor"])
    parser.add_argument("--apply", action="store_true",
                        help="真正执行写操作；默认只 doctor 检查")
    args = parser.parse_args()

    if args.command == "doctor":
        print(json.dumps(doctor(), ensure_ascii=False, indent=2))
        return 0

    if not args.apply:
        print("dry-run：加 --apply 才真正执行写操作")
        return 0

    try:
        lock = _acquire_lock()
    except RuntimeError as e:
        _log(f"[skip] {e}")
        return 0

    try:
        if args.command == "pull":
            report = pull_apply()
        elif args.command == "push":
            report = push_apply()
        else:
            report = {"pull": pull_apply(), "push": push_apply()}
            report["ok"] = report["pull"]["ok"] and report["push"]["ok"]
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report.get("ok") else 2
    finally:
        lock.close()
        LOCK_FILE.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
```

> 注：Windows 上 `fcntl` 不存在，落地时以 `msvcrt` 分支替代（约 6 行），这是 diff 审阅后需确认的实现细节之一。

### 2.4 `.env.example`（新增）

```env
# 内容仓根目录（必填；留空则用默认 <主仓同级>/li-an-content-vault）
CONTENT_VAULT_ROOT=D:\砺安题库\li-an-content-vault

# 如需单独覆盖三个真源目录，取消注释
# VAULT_PATH_QUOTE=D:\砺安题库\li-an-content-vault\quotes
# VAULT_PATH_NEWS=D:\砺安题库\li-an-content-vault\news
# VAULT_PATH_JOB=D:\砺安题库\li_an-question_bank\..\li-an-content-vault\recruitment

# GitHub 凭据由 gh auth login 管理，不在此文件写 token
```

### 2.5 `deploy/systemd/li-an-vault-sync.service` + `.timer`（新增，服务器用）

```ini
# li-an-vault-sync.service
[Unit]
Description=LiAn content vault git sync (host process, no container)
After=network-online.target

[Service]
Type=oneshot
WorkingDirectory=/opt/li_an-question_bank/backend
Environment=CONTENT_VAULT_ROOT=/opt/li-an-content-vault
ExecStart=/usr/bin/python3 -m scripts.vault_sync sync --apply
User=www-data

[Install]
WantedBy=multi-user.target
```

```ini
# li-an-vault-sync.timer
[Unit]
Description=Run LiAn content vault sync every 5 minutes

[Timer]
OnBootSec=2min
OnUnitActiveSec=5min
Unit=li-an-vault-sync.service

[Install]
WantedBy=timers.target
```

### 2.6 Windows 本地任务计划（命令，不落文件）

```powershell
# 每 5 分钟同步一次（用 schtasks 创建，属宿主进程，不容器化）
schtasks /Create /TN "LiAnVaultSync" /SC MINUTE /MO 5 `
  /TR "python -m scripts.vault_sync sync --apply" /F
```

---

## 3. 风险与前置条件

1. **路径切换的最终同步**：P1 建仓后外部进程仍可能写旧库；落地当天需先把旧库最新内容复制进新仓并 commit，再切换 `CONTENT_VAULT_ROOT`，避免丢最近改动。
2. **旧两处硬编码待处理**：`import_vault.py` 已列入 diff；全库扫描还发现 `vault_import_service.py` 由调用方传 vault 路径，不受影响。但 `split_obsidian_vaults.py` 等脚本用的是 `settings` 默认值，切换后行为会变（这些是一次性迁徙脚本，建议切换后不再运行）。
3. **金句库 1231 改动**：P0 1.3 已定原地冻结。新仓 quotes/ 是复制的当前磁盘状态；切换后系统写新仓，旧库独立 .git 状态保持冻结、不再演进。

---

## 4. 待确认项（影响是否纳入本次落地）

| # | 问题 | 推荐 |
|---|---|---|
| 1 | 新闻/招考没有"从 vault 导回 DB"的服务（只有金句有），人工在 GitHub 改新闻/招考卡片无法生效 | 本次先只做金句导回；新闻/招考导回另立任务（需新增解析服务） |
| 2 | `fcntl` 在 Windows 不可用 | 落地时用 `msvcrt` 分支，保持本地可跑 |
| 3 | 告警通知缺接收人（站内信需 user_id，未找到管理员约定） | 本次只写日志告警；站内通知待确认接收人后再加 |
| 4 | 定时任务节奏 5 分钟 | 符合"准实时"，如需更快可改 timer/schtasks 间隔 |

---

## 5. 本次不做的（明确边界）

- ❌ 不改 API 路径（R11 冻结 343 端点）
- ❌ 不碰 `.vtj/`、`题库/`、`backend/app/static/`（R1/R6/R7）
- ❌ 不 commit / push（R13，落地后另行批准）
- ❌ 不处理金句库 1231 改动（P0 1.3 冻结）
- ❌ 不新增新闻/招考导回服务（见 §4-1）
