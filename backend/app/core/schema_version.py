"""Schema 版本台账（P1，2026-12-01）。

解决的问题：本项目没有 Alembic，存量库迁移全部写成「每次启动都跑一遍的幂等探测」。
探测本身幂等，但代价随表数量线性增长，且属于「启动即迁移」——无法判断某段迁移
是否已经在这个库上执行过。

做法：一个极小的 `schema_version` 表记录「哪段迁移代码（源码签名）已在本库执行」。
签名由**迁移函数自身的源码**计算，因此改代码即自动换签名，不存在「忘记 bump 版本号」
导致新迁移不执行的问题；代码不变则启动直接跳过。

强制重跑：环境变量 `SCHEMA_FORCE_MIGRATE=1`。
"""
from __future__ import annotations

import hashlib
import inspect
import logging
import os
import re
from pathlib import Path
from typing import Callable

from sqlalchemy import text
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)

_TABLE_DDL = (
    "CREATE TABLE IF NOT EXISTS schema_version ("
    "kind TEXT PRIMARY KEY, "
    "signature TEXT NOT NULL, "
    "applied_at TEXT NOT NULL DEFAULT (datetime('now')), "
    "note TEXT)"
)

FORCE_ENV = "SCHEMA_FORCE_MIGRATE"


def ensure_table(engine: Engine) -> None:
    """幂等建台账表。"""
    with engine.begin() as conn:
        conn.execute(text(_TABLE_DDL))


def _forced() -> bool:
    return os.environ.get(FORCE_ENV, "").strip().lower() in ("1", "true", "yes", "on")


def _digest(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


def callable_signature(fn: Callable) -> str:
    """按函数源码算签名；源码不可得时退化为「函数名 + 文件路径」哈希。"""
    try:
        return _digest(inspect.getsource(fn))
    except (OSError, TypeError):  # 打包/冻结环境拿不到源码
        code = getattr(fn, "__code__", None)
        fallback = f"{getattr(fn, '__module__', '')}.{getattr(fn, '__qualname__', '')}"
        if code is not None:
            fallback += f":{code.co_filename}:{code.co_firstlineno}"
        return _digest(fallback)


_MARKER_LINE_CACHE: dict[str, "re.Pattern[str]"] = {}


def _marker_line_pattern(marker: str) -> "re.Pattern[str]":
    """匹配「独立成行的注释标记」：整行除缩进外只有 # 与标记本身。

    为什么不能直接 raw.find(marker)（2026-12-01 P2 实测的坑）：
        调用点本身是
            _sig = source_signature(__file__, "<migration:x:begin>", "<migration:x:end>")
        标记字符串在调用参数里先出现一次，raw.find 命中的就是这处字面量，
        于是签名退化成两处参数之间的常量 —— 无论块内代码怎么改，签名都不变，
        闸门永久跳过。实测：块体改动 1 个字符，旧实现签名 6e891e52… 保持不变；
        改为只认「整行注释」形态后，同一改动签名由 f294f319… 变为 428343e5…。
    """
    pattern = _MARKER_LINE_CACHE.get(marker)
    if pattern is None:
        pattern = re.compile(r"^[ \t]*#\s*" + re.escape(marker) + r"\s*$", re.MULTILINE)
        _MARKER_LINE_CACHE[marker] = pattern
    return pattern


def source_signature(path: str | Path, begin_marker: str, end_marker: str) -> str:
    """按文件内的「标记段」算签名，供无法抽成函数的 inline 迁移块使用。

    标记必须是独立成行的注释（如 "# <migration:xxx:begin>"），
    以避开调用点参数里同名字面量的误命中（见 _marker_line_pattern）。
    """
    raw = Path(path).read_text(encoding="utf-8")
    begin_match = _marker_line_pattern(begin_marker).search(raw)
    end_match = _marker_line_pattern(end_marker).search(
        raw, begin_match.end() if begin_match else 0
    )
    if begin_match is None or end_match is None:
        # 兼容旧写法：非注释形态的标记（仅当注释形态找不到时才回退）
        begin = raw.find(begin_marker)
        end = raw.find(end_marker)
        if begin < 0 or end <= begin:
            raise ValueError(f"迁移标记段未找到: {begin_marker}")
        return _digest(raw[begin:end])
    return _digest(raw[begin_match.start():end_match.end()])


def file_signature(path: str | Path) -> str:
    '''按整个源文件算签名：一次性迁移脚本（含其内部辅助函数）适用。'''
    return _digest(Path(path).read_text(encoding='utf-8'))


def recorded_signature(engine: Engine, kind: str) -> str | None:
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT signature FROM schema_version WHERE kind = :kind"),
            {"kind": kind},
        ).first()
    return row[0] if row else None


def should_run(engine: Engine, kind: str, signature: str) -> bool:
    """是否需要执行：没记录 / 签名变了 / 显式强制。"""
    if _forced():
        return True
    try:
        current = recorded_signature(engine, kind)
    except Exception as exc:  # 台账不可读时宁可执行（迁移幂等），不要漏迁移
        logger.warning("schema_version 读取失败，本次按需要执行处理: %s", exc)
        return True
    return current != signature


def mark_applied(engine: Engine, kind: str, signature: str, note: str | None = None) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO schema_version(kind, signature, applied_at, note) "
                "VALUES (:kind, :signature, datetime('now'), :note) "
                "ON CONFLICT(kind) DO UPDATE SET signature = excluded.signature, "
                "applied_at = excluded.applied_at, note = excluded.note"
            ),
            {"kind": kind, "signature": signature, "note": note},
        )


def run_migration(
    engine: Engine,
    kind: str,
    signature: str,
    fn: Callable[[], None],
    note: str | None = None,
) -> dict:
    """签名未变则跳过；变了则执行并登记。返回 {"applied": bool, ...}。"""
    if not should_run(engine, kind, signature):
        return {"applied": False, "kind": kind, "signature": signature}
    fn()
    mark_applied(engine, kind, signature, note)
    logger.info("迁移已执行并登记: %s (%s)", kind, signature[:8])
    return {"applied": True, "kind": kind, "signature": signature}


def list_versions(engine: Engine) -> list[dict]:
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT kind, signature, applied_at, note FROM schema_version ORDER BY kind")
        ).fetchall()
    return [
        {"kind": r[0], "signature": r[1], "applied_at": r[2], "note": r[3]}
        for r in rows
    ]
