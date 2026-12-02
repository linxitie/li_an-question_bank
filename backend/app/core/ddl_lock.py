# -*- coding: utf-8 -*-
"""跨进程 DDL 互斥锁。

为什么需要（2026-12-01 实测事故）：
    两个实例同时冷启动时，`Base.metadata.create_all` 的 checkfirst 是「先查后建」，
    并发下必有一个实例在 CREATE TABLE 处抛 `table sec_login_event already exists`
    并整进程退出（`Application startup failed`）。这不是幂等 DDL 能掩盖的问题，
    而是「同一时刻只允许一个进程改建库结构」。

设计边界：
    - 锁只覆盖「建表 + 迁移」这一小段，不覆盖进程生命周期；
      因此 measure_startup / gate_startup_budget 等同库第二实例只是串行启动，不会被永久阻塞。
    - 锁文件按「真实库绝对路径」的哈希命名，不同库（含副本）互不影响。
    - 拿不到锁不 fail-fast：等待超时后记 WARNING 并继续，
      因为「启动晚到」的坏处小于「服务起不来」的坏处（可用性优先）。
    - 进程退出时由 atexit 兜底释放，避免异常退出留下死锁（Windows 文件句柄随进程释放）。
"""
from __future__ import annotations

import atexit
import hashlib
import logging
import os
import time
from pathlib import Path
from typing import IO, Optional

logger = logging.getLogger(__name__)

_LOCK_DIR_NAME = "instances"
_handle: Optional[IO[bytes]] = None
_lock_path: Optional[Path] = None


def _resolve_lock_path(db_path: str) -> Path:
    real = os.path.abspath(db_path or "data/question_bank.db")
    digest = hashlib.sha1(real.encode("utf-8")).hexdigest()[:10]
    base = Path(os.path.dirname(real)) / _LOCK_DIR_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base / f"ddl-{digest}.lock"


def _try_lock(handle: IO[bytes]) -> bool:
    """尝试非阻塞独占锁；拿不到返回 False（不抛）。"""
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:  # pragma: no cover - 生产为 Windows，POSIX 仅兜底
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _unlock(handle: IO[bytes]) -> None:
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:  # pragma: no cover
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass


def acquire(db_path: str, timeout_s: float = 180.0) -> bool:
    """获取 DDL 锁；成功返回 True。同进程重复调用直接返回 True。"""
    global _handle, _lock_path
    if _handle is not None:
        return True

    path = _resolve_lock_path(db_path)
    deadline = time.monotonic() + max(0.0, timeout_s)
    logged_wait = False

    while True:
        handle = open(path, "a+b")
        if _try_lock(handle):
            _handle = handle
            _lock_path = path
            atexit.register(release)
            return True
        handle.close()
        if time.monotonic() >= deadline:
            logger.warning(
                "DDL 锁等待 %.0fs 超时，继续启动（可能有另一实例正在初始化结构）: %s",
                timeout_s,
                path.name,
            )
            return False
        if not logged_wait:
            logger.info("另一实例正在初始化数据库结构，等待 DDL 锁: %s", path.name)
            logged_wait = True
        time.sleep(0.25)


def release() -> None:
    """释放 DDL 锁（幂等）。"""
    global _handle, _lock_path
    if _handle is None:
        return
    try:
        _unlock(_handle)
    finally:
        try:
            _handle.close()
        except OSError:
            pass
        _handle = None
        _lock_path = None


def is_held() -> bool:
    return _handle is not None
