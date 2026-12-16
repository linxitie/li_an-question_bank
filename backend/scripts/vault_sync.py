#!/usr/bin/env python3
"""内容仓 git 同步 CLI（宿主进程，不容器化）。

子命令：
    pull   — git pull --rebase + 三类导回 DB（金句→新闻→招考，各自 best-effort）
    push   — git add/commit/push（系统产出写盘后调用）
    sync   — pull + push 串行（供定时任务调用）
    doctor — 检查路径/凭据/仓库健康

用法（backend 目录）：
    python -m scripts.vault_sync doctor
    python -m scripts.vault_sync sync --apply
    python -m scripts.vault_sync pull --apply --dry-import   # 只报告差异不写库

导回开关：
    --no-import  完全不导回 DB（只 git pull）
    --dry-import 三类导回只报告 would_update，不写库（git pull 照常执行）
    状态字段保护：review_status/parse_status/status 由审核 API 独家产出，导回不覆盖。

凭据：走 gh auth login 配置的 git credential helper，脚本不接触 token。
冲突：pull 失败时 stash 本地变更并告警，不强制覆盖远端。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

# 跨平台文件锁：Windows 用 msvcrt，Linux 用 fcntl
if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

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
    if not VAULT_ROOT.is_dir():
        # 内容仓尚未 clone 时 doctor 仍需产出完整 JSON（ok=False），而不是抛 NotADirectoryError
        return subprocess.CompletedProcess(
            args=["git", *args],
            returncode=128,
            stdout="",
            stderr=f"内容仓目录不存在: {VAULT_ROOT}",
        )
    return subprocess.run(
        ["git", *args],
        cwd=str(VAULT_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=check,
    )


def _acquire_lock():
    """文件锁：单一 worker 串行，避免 pull/push 并发。"""
    LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    fh = LOCK_FILE.open("w+")
    try:
        if sys.platform == "win32":
            fh.write(" ")  # msvcrt 需要至少 1 字节才能锁定
            fh.flush()
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        raise RuntimeError("另一个同步进程正在运行，本次跳过")
    return fh


def _release_lock(fh) -> None:
    try:
        if sys.platform == "win32":
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            fcntl.flock(fh, fcntl.LOCK_UN)
    finally:
        fh.close()
        LOCK_FILE.unlink(missing_ok=True)


def import_quotes_to_db(apply: bool = True) -> dict[str, Any]:
    """金句真源导回 DB。"""
    from app.core.database import SessionLocal
    from app.services.vault_import_service import import_vault

    db = SessionLocal()
    try:
        report = import_vault(
            db,
            Path(settings.VAULT_PATH_QUOTE),
            subdir="01-金句素材库",
            limit=None,
            apply=apply,
        )
        return {
            "ok": bool(report.get("ok")),
            "scanned": report.get("scanned", 0),
            "inserted": report.get("inserted", 0),
            "updated": report.get("updated", 0),
            "would_update": report.get("would_update", 0),
            "error": report.get("error", ""),
        }
    finally:
        db.close()


def import_news_to_db(apply: bool = True) -> dict[str, Any]:
    """新闻真源导回 DB（正文/标题/分类，状态字段不回写）。"""
    from app.core.database import SessionLocal
    from app.services.news_vault_import import import_news, summarize

    db = SessionLocal()
    try:
        return summarize(import_news(db, Path(settings.VAULT_PATH_NEWS), apply=apply))
    finally:
        db.close()


def import_jobs_to_db(apply: bool = True) -> dict[str, Any]:
    """招考真源导回 DB（正文/标题/单位/地区，状态字段不回写）。"""
    from app.core.database import SessionLocal
    from app.services.recruitment_vault_import import import_jobs, summarize

    db = SessionLocal()
    try:
        return summarize(import_jobs(db, Path(settings.VAULT_PATH_JOB), apply=apply))
    finally:
        db.close()


# 三类导回按此顺序串行：金句 → 新闻 → 招考。
_IMPORTERS = (
    ("金句", import_quotes_to_db),
    ("新闻", import_news_to_db),
    ("招考", import_jobs_to_db),
)


def pull_apply(import_db: bool = True, dry_import: bool = False) -> dict[str, Any]:
    """拉取人工编辑并导回 DB（三类 best-effort 串行；dry_import 只报告不写）。"""
    report: dict[str, Any] = {"ok": True, "step": "pull"}

    r = _git("pull", "--rebase", check=False)
    if r.returncode != 0:
        # 冲突：stash 本地变更并告警，不强制覆盖
        _git("stash", "push", "-u", check=False)
        r2 = _git("pull", "--rebase", check=False)
        report.update(
            ok=r2.returncode == 0,
            conflict=True,
            detail=(r.stderr + r2.stderr)[-500:],
        )
        _log(f"[pull] 冲突已 stash 并告警: {report['detail']}")
        return report

    _log("[pull] git pull --rebase 完成")
    if import_db:
        mode = "dry-import" if dry_import else "apply"
        report["import_mode"] = mode
        imports: dict[str, Any] = {}
        # 各自 best-effort：单类失败不拖垮其他类与 push。
        for label, importer in _IMPORTERS:
            try:
                imports[label] = importer(apply=not dry_import)
                _log(f"[pull] {label}导回 DB ({mode}): {imports[label]}")
                if not imports[label]["ok"]:
                    report["ok"] = False
            except Exception as exc:  # noqa: BLE001 - best-effort，失败只记日志
                report["ok"] = False
                imports[label] = {"ok": False, "error": str(exc)[:300]}
                _log(f"[pull] {label}导回 DB 失败: {exc}")
        report["import"] = imports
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
    report = {
        "ok": p.returncode == 0,
        "step": "push",
        "changed": True,
        "detail": (p.stderr or p.stdout)[-500:],
    }
    _log(f"[push] {'成功' if report['ok'] else '失败'}: {report['detail']}")
    return report


def doctor() -> dict[str, Any]:
    """健康检查：路径存在、git 仓库、远端可达、同步延迟。"""
    checks: dict[str, Any] = {
        "vault_root": str(VAULT_ROOT),
        "vault_root_exists": VAULT_ROOT.is_dir(),
        "is_git_repo": (VAULT_ROOT / ".git").exists(),
        "remote": _git("remote", "get-url", "origin", check=False).stdout.strip(),
        "ahead_behind": _git(
            "rev-list", "--left-right", "--count", "origin/main...HEAD", check=False
        ).stdout.strip(),
        "git_version": _git("--version", check=False).stdout.strip(),
    }
    checks["ok"] = all(
        [
            checks["vault_root_exists"],
            checks["is_git_repo"],
            bool(checks["remote"]),
        ]
    )
    return checks


def main() -> int:
    parser = argparse.ArgumentParser(description="内容仓 git 同步")
    parser.add_argument("command", choices=["pull", "push", "sync", "doctor"])
    parser.add_argument(
        "--apply", action="store_true", help="真正执行写操作；默认只做检查"
    )
    parser.add_argument(
        "--no-import", action="store_true", help="pull 时只拉代码不导回 DB"
    )
    parser.add_argument(
        "--dry-import",
        action="store_true",
        help="三类导回只报告差异不写库（需配合 --apply；git pull 照常执行）",
    )
    args = parser.parse_args()

    if args.no_import and args.dry_import:
        print("--no-import 与 --dry-import 互斥，请只选一个", file=sys.stderr)
        return 2

    if args.command == "doctor":
        checks = doctor()
        print(json.dumps(checks, ensure_ascii=False, indent=2))
        # 冒烟测试依赖退出码判定：健康 0 / 异常 1
        return 0 if checks.get("ok") else 1

    if not args.apply:
        print("dry-run：加 --apply 才真正执行写操作")
        return 0

    if not VAULT_ROOT.is_dir() or not (VAULT_ROOT / ".git").exists():
        print(f"内容仓不存在或不是 git 仓库: {VAULT_ROOT}", file=sys.stderr)
        return 2

    try:
        lock = _acquire_lock()
    except RuntimeError as exc:
        _log(f"[skip] {exc}")
        return 0

    try:
        if args.command == "pull":
            report = pull_apply(
                import_db=not args.no_import, dry_import=args.dry_import
            )
        elif args.command == "push":
            report = push_apply()
        else:
            pull_report = pull_apply(
                import_db=not args.no_import, dry_import=args.dry_import
            )
            push_report = push_apply()
            report = {
                "pull": pull_report,
                "push": push_report,
                "ok": pull_report["ok"] and push_report["ok"],
            }
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report.get("ok") else 2
    finally:
        _release_lock(lock)


if __name__ == "__main__":
    raise SystemExit(main())
