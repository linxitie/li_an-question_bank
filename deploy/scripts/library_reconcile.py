#!/usr/bin/env python3
"""四库只读对账（容器化 P3A）。

为什么要有这个脚本：
- 关系库是唯一事实源，图片/文档/图/向量都是投影；投影损坏时不能反向覆盖 SoT。
- 升级、迁移、恢复后必须能一条命令回答“四库有没有漂移”，而不是靠人工抽查。
- 本脚本只读：不修复、不删除、不写业务库；报告只输出到 stdout 或显式 --report 路径。

检查范围：
1. SQLite：integrity_check、关键表计数、WAL 体积；
2. 图片库：media_assets → foundation/objects、question_image → static；
3. 文档库：foundation/docs 文件数与体积，以及 backfill 是否有“登记了但没落盘”；
4. 图库：foundation_graph_node/edge 计数与悬空边；
5. 向量库：vectors/*.ids.json 与 *.npy 是否成对（可选投影，缺失只 SKIP）；
6. 事件面：outbox 积压/失败、projection lag。

退出码：0=PASS，1=WARN，2=FAIL；--strict 时 WARN 也返回 2。
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

# 阈值来自 v3.0 §4.3：缺失图 > 0.5%、投影计数偏差 > 1% 判 WARN。
MISSING_RATIO_WARN = 0.005
MISSING_RATIO_FAIL = 0.05
ORPHAN_RATIO_WARN = 0.05
OUTBOX_LAG_WARN_SECONDS = 900
PROJECTION_LAG_WARN_SECONDS = 300

STATUS_ORDER = {"SKIP": 0, "PASS": 1, "WARN": 2, "FAIL": 3}


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def parse_env_file(path: Path) -> dict[str, str]:
    """解析 KEY=VALUE；不 source，避免执行环境文件里的任意命令。"""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip().lstrip("\ufeff")
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        values[key] = value
    return values


@dataclass
class Check:
    name: str
    status: str = "PASS"
    metrics: dict[str, Any] = field(default_factory=dict)
    issues: list[str] = field(default_factory=list)
    message: str = ""
    issue_count: int = 0

    def add(self, message: str, limit: int = 10) -> None:
        self.issue_count += 1
        if len(self.issues) < limit:
            self.issues.append(message)

    def raise_status(self, status: str) -> None:
        if STATUS_ORDER[status] > STATUS_ORDER[self.status]:
            self.status = status

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "message": self.message,
            "metrics": self.metrics,
            "issue_count": self.issue_count,
            "issues": self.issues,
        }


@dataclass
class Roots:
    env_file: Path
    data_root: Path
    static_root: Path
    upload_root: Path
    db_path: Path
    object_root: Path
    doc_root: Path
    vector_root: Path


def _resolve_path(value: str, env_dir: Path, roots: dict[str, Path]) -> Path:
    """把 compose 里的 /app/... 路径映射到宿主目录；相对路径按 env 文件目录解析。"""
    value = (value or "").strip()
    mappings = (
        ("/app/app/static", roots["static"]),
        ("/app/uploads", roots["upload"]),
        ("/app/data", roots["data"]),
    )
    for prefix, target in mappings:
        if value == prefix:
            return target
        if value.startswith(prefix + "/"):
            return target / value[len(prefix) + 1 :]
    path = Path(value)
    if path.is_absolute():
        return path
    return (env_dir / path).resolve()


def load_roots(env_file: Path, overrides: dict[str, str]) -> Roots:
    env = parse_env_file(env_file)
    env.update({k: v for k, v in overrides.items() if v})
    env_dir = env_file.parent.resolve()
    raw_data = env.get("DATA_ROOT", "./runtime/data")
    raw_static = env.get("STATIC_ROOT", "./runtime/static")
    raw_upload = env.get("UPLOAD_ROOT", "./runtime/uploads")
    base = {"data": Path(), "static": Path(), "upload": Path()}
    base["data"] = _resolve_path(raw_data, env_dir, base)
    base["static"] = _resolve_path(raw_static, env_dir, base)
    base["upload"] = _resolve_path(raw_upload, env_dir, base)

    def mapped(key: str, default: str) -> Path:
        return _resolve_path(env.get(key, default), env_dir, base)

    return Roots(
        env_file=env_file,
        data_root=base["data"],
        static_root=base["static"],
        upload_root=base["upload"],
        db_path=mapped("SQLITE_PATH", "/app/data/question_bank.db"),
        object_root=mapped("OBJECT_STORE_ROOT", "/app/data/foundation/objects"),
        doc_root=mapped("DOC_STORE_ROOT", "/app/data/foundation/docs"),
        vector_root=mapped("VECTOR_LOCAL_ROOT", "/app/data/foundation/vectors"),
    )


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return row is not None


def _count(conn: sqlite3.Connection, table: str) -> int | None:
    if not _table_exists(conn, table):
        return None
    return int(conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0])


def _first_table(conn: sqlite3.Connection, candidates: Iterable[str]) -> str | None:
    for name in candidates:
        if _table_exists(conn, name):
            return name
    return None


def check_database(conn: sqlite3.Connection, roots: Roots) -> Check:
    check = Check("database")
    try:
        rows = [r[0] for r in conn.execute("PRAGMA integrity_check").fetchall()]
    except sqlite3.Error as exc:
        check.status = "FAIL"
        check.message = f"integrity_check 执行失败：{exc}"
        return check
    ok = len(rows) == 1 and rows[0] == "ok"
    check.metrics["integrity"] = "ok" if ok else "failed"
    if not ok:
        check.raise_status("FAIL")
        check.add(f"integrity_check: {rows[:5]}")

    required = {
        "users": ["sys_user", "users"],
        "questions": ["question_bank", "questions"],
    }
    optional = {
        "exam_papers": ["exam_paper", "exam_papers"],
        "exam_records": ["exam_record", "exam_records"],
        "knowledge_points": ["knowledge_point", "knowledge_points"],
        "question_images": ["question_image"],
        "media_assets": ["media_assets"],
    }
    counts: dict[str, int | None] = {}
    for label, candidates in required.items():
        table = _first_table(conn, candidates)
        count = _count(conn, table) if table else None
        counts[label] = count
        if count is None:
            check.raise_status("FAIL")
            check.add(f"关键表缺失：{label}（候选 {candidates}）")
        elif count == 0:
            check.raise_status("WARN")
            check.add(f"关键表为空：{table}")
    for label, candidates in optional.items():
        table = _first_table(conn, candidates)
        counts[label] = _count(conn, table) if table else None
    check.metrics["counts"] = counts

    wal = Path(str(roots.db_path) + "-wal")
    shm = Path(str(roots.db_path) + "-shm")
    check.metrics["wal_bytes"] = wal.stat().st_size if wal.is_file() else 0
    check.metrics["shm_exists"] = shm.is_file()
    check.message = (
        f"integrity={check.metrics['integrity']} "
        f"questions={counts.get('questions')} users={counts.get('users')} "
        f"wal={check.metrics['wal_bytes']}B"
    )
    return check


def check_media(conn: sqlite3.Connection, roots: Roots) -> Check:
    check = Check("media")
    if _count(conn, "media_assets") is None:
        check.status = "SKIP"
        check.message = "无 media_assets 表（投影未启用）"
        return check
    rows = conn.execute(
        "SELECT object_key, size_bytes FROM media_assets WHERE status='active'"
    ).fetchall()
    check.metrics["active"] = len(rows)
    if not rows:
        check.status = "WARN"
        check.message = "media_assets 无 active 记录"
        return check
    referenced = {str(key) for key, _ in rows}
    missing = 0
    size_mismatch = 0
    missing_bytes = 0
    for key, size in rows:
        path = roots.object_root / str(key)
        if not path.is_file():
            missing += 1
            missing_bytes += int(size or 0)
            check.add(f"缺失对象：{key}", limit=20)
            continue
        if size is not None and path.stat().st_size != int(size):
            size_mismatch += 1
            check.add(f"大小不一致：{key} db={size} fs={path.stat().st_size}", limit=20)
    ratio = missing / len(rows)
    check.metrics.update(
        missing=missing,
        missing_ratio=round(ratio, 6),
        missing_bytes=missing_bytes,
        size_mismatch=size_mismatch,
    )

    orphan = 0
    scanned = 0
    if roots.object_root.is_dir():
        for path in roots.object_root.rglob("*"):
            if not path.is_file():
                continue
            scanned += 1
            if path.relative_to(roots.object_root).as_posix() not in referenced:
                orphan += 1
                if orphan <= 10:
                    check.add(f"孤儿对象：{path.relative_to(roots.object_root).as_posix()}")
    check.metrics["objects_scanned"] = scanned
    check.metrics["orphans"] = orphan
    check.metrics["orphan_ratio"] = round(orphan / scanned, 6) if scanned else 0.0

    if ratio >= MISSING_RATIO_FAIL:
        check.raise_status("FAIL")
    elif ratio > MISSING_RATIO_WARN:
        check.raise_status("WARN")
    if orphan > 0 and scanned and orphan / scanned > ORPHAN_RATIO_WARN:
        check.raise_status("WARN")
    check.message = (
        f"active={len(rows)} missing={missing} ({ratio:.2%}) "
        f"orphans={orphan}/{scanned} size_mismatch={size_mismatch}"
    )
    return check


def _static_path(image_path: str, roots: Roots) -> Path | None:
    value = (image_path or "").strip()
    if not value or value.startswith(("http://", "https://", "data:")):
        return None
    if value.startswith("/static/"):
        return roots.static_root / value[len("/static/") :]
    if value.startswith("static/"):
        return roots.static_root / value[len("static/") :]
    if value.startswith("/app/app/static/"):
        return roots.static_root / value[len("/app/app/static/") :]
    path = Path(value)
    if path.is_absolute():
        return path
    return roots.static_root / path


def check_static_images(conn: sqlite3.Connection, roots: Roots) -> Check:
    check = Check("static_images")
    if _count(conn, "question_image") is None:
        check.status = "SKIP"
        check.message = "无 question_image 表"
        return check
    columns = {row[1] for row in conn.execute("PRAGMA table_info(question_image)")}
    sql = (
        "SELECT image_path FROM question_image "
        "WHERE image_path IS NOT NULL AND image_path <> ''"
    )
    # 旧库没有 status 列；避免为了对账去改生产库结构。
    if "status" in columns:
        sql += " AND (status IS NULL OR status NOT IN ('deleted', 'purged'))"
    rows = conn.execute(sql).fetchall()
    check.metrics["rows"] = len(rows)
    missing = 0
    skipped = 0
    for (image_path,) in rows:
        path = _static_path(str(image_path), roots)
        if path is None:
            skipped += 1
            continue
        if not path.is_file():
            missing += 1
            check.add(f"缺失题图：{image_path}")
    denom = max(1, len(rows) - skipped)
    ratio = missing / denom
    check.metrics.update(missing=missing, skipped=skipped, missing_ratio=round(ratio, 6))
    if ratio >= MISSING_RATIO_FAIL:
        check.raise_status("FAIL")
    elif ratio > MISSING_RATIO_WARN:
        check.raise_status("WARN")
    check.message = (
        f"rows={len(rows)} missing={missing} ({ratio:.2%}) skipped={skipped}"
    )
    return check


def _count_files(root: Path) -> tuple[int, int]:
    count = 0
    total = 0
    if not root.is_dir():
        return 0, 0
    for path in root.rglob("*"):
        if path.is_file():
            count += 1
            total += path.stat().st_size
    return count, total


def check_documents(conn: sqlite3.Connection, roots: Roots) -> Check:
    check = Check("documents")
    files, total = _count_files(roots.doc_root)
    check.metrics.update(files=files, bytes=total)
    backfill = _count(conn, "foundation_backfill_state")
    check.metrics["backfill_sources"] = backfill
    if not roots.doc_root.is_dir():
        check.status = "FAIL"
        check.message = f"文档库目录不存在：{roots.doc_root}"
        return check
    if files == 0:
        if backfill:
            check.raise_status("FAIL")
            check.add(f"backfill 登记 {backfill} 个源，但文档库为空")
        else:
            check.raise_status("WARN")
            check.add("文档库为空（投影可重建，但当前不可用）")
    check.message = f"files={files} bytes={total} backfill_sources={backfill}"
    return check


def check_graph(conn: sqlite3.Connection) -> Check:
    check = Check("graph")
    nodes = _count(conn, "foundation_graph_node")
    edges = _count(conn, "foundation_graph_edge")
    if nodes is None or edges is None:
        check.status = "SKIP"
        check.message = "无 foundation_graph_node/edge 表（图投影未启用）"
        return check
    dangling = 0
    if edges:
        try:
            dangling = int(
                conn.execute(
                    "SELECT count(*) FROM foundation_graph_edge e "
                    "WHERE NOT EXISTS (SELECT 1 FROM foundation_graph_node n "
                    "WHERE n.label=e.src_label AND n.key=e.src_key) "
                    "OR NOT EXISTS (SELECT 1 FROM foundation_graph_node n "
                    "WHERE n.label=e.dst_label AND n.key=e.dst_key)"
                ).fetchone()[0]
            )
        except sqlite3.Error as exc:
            check.raise_status("WARN")
            check.add(f"悬空边检查失败：{exc}")
    check.metrics.update(nodes=nodes, edges=edges, dangling_edges=dangling)
    if nodes == 0 and edges > 0:
        check.raise_status("FAIL")
        check.add("有边但无节点")
    elif dangling > 0:
        check.raise_status("WARN")
        check.add(f"悬空边 {dangling} 条")
    check.message = f"nodes={nodes} edges={edges} dangling={dangling}"
    return check


def check_vectors(roots: Roots) -> Check:
    check = Check("vectors")
    if not roots.vector_root.is_dir():
        check.status = "SKIP"
        check.message = f"向量目录不存在（可选投影）：{roots.vector_root}"
        return check
    ids_files = sorted(roots.vector_root.glob("*.ids.json"))
    npy_files = sorted(roots.vector_root.glob("*.npy"))
    ids_names = {p.name[: -len(".ids.json")] for p in ids_files}
    npy_names = {p.stem for p in npy_files}
    check.metrics.update(
        ids_files=len(ids_files), npy_files=len(npy_files), collections=len(ids_names | npy_names)
    )
    for name in sorted(ids_names - npy_names):
        check.raise_status("WARN")
        check.add(f"只有 ids 没有 npy：{name}")
    for name in sorted(npy_names - ids_names):
        check.raise_status("WARN")
        check.add(f"只有 npy 没有 ids：{name}")
    for path in ids_files:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, list):
                raise ValueError("ids.json 不是数组")
            check.metrics.setdefault("collection_sizes", {})[path.stem] = len(data)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            check.raise_status("WARN")
            check.add(f"ids.json 无法解析：{path.name}（{exc}）")
    if not ids_names and not npy_names:
        check.raise_status("WARN")
        check.add("向量目录为空")
    check.message = (
        f"collections={check.metrics['collections']} "
        f"ids={len(ids_files)} npy={len(npy_files)}"
    )
    return check


def _parse_ts(value: Any) -> datetime | None:
    if not value:
        return None
    text = str(value).strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def check_events(conn: sqlite3.Connection) -> Check:
    check = Check("events")
    outbox = _count(conn, "foundation_outbox")
    if outbox is None:
        check.status = "SKIP"
        check.message = "无 foundation_outbox 表"
        return check
    statuses = {
        str(status): int(count)
        for status, count in conn.execute(
            "SELECT status, count(*) FROM foundation_outbox GROUP BY status"
        ).fetchall()
    }
    check.metrics["outbox"] = statuses
    pending = statuses.get("pending", 0) + statuses.get("retry", 0)
    # dead 也是失败终态；只统计 failed 会把“重试耗尽”漏掉。
    failed = statuses.get("failed", 0) + statuses.get("dead", 0)
    oldest = None
    try:
        row = conn.execute(
            "SELECT min(occurred_at) FROM foundation_outbox "
            "WHERE status IN ('pending', 'retry', 'failed')"
        ).fetchone()
        oldest = _parse_ts(row[0] if row else None)
    except sqlite3.Error:
        oldest = None
    lag = None
    if oldest:
        lag = int((datetime.now(timezone.utc) - oldest).total_seconds())
        check.metrics["oldest_pending_seconds"] = lag
    if failed:
        check.raise_status("WARN")
        check.add(f"outbox failed={failed}")
    if lag is not None and lag > OUTBOX_LAG_WARN_SECONDS:
        check.raise_status("WARN")
        check.add(f"outbox 最老积压 {lag}s > {OUTBOX_LAG_WARN_SECONDS}s")

    lag_seconds = None
    if _table_exists(conn, "foundation_projection_cursor"):
        row = conn.execute(
            "SELECT max(lag_seconds) FROM foundation_projection_cursor"
        ).fetchone()
        lag_seconds = int(row[0]) if row and row[0] is not None else None
        check.metrics["projection_lag_seconds"] = lag_seconds
        if lag_seconds is not None and lag_seconds > PROJECTION_LAG_WARN_SECONDS:
            check.raise_status("WARN")
            check.add(f"projection lag={lag_seconds}s > {PROJECTION_LAG_WARN_SECONDS}s")
    check.message = (
        f"outbox={statuses} pending={pending} failed={failed} "
        f"lag={lag}s projection_lag={lag_seconds}s"
    )
    return check


def run_reconcile(
    env_file: Path,
    *,
    data_root: str = "",
    static_root: str = "",
    upload_root: str = "",
    db_path: str = "",
) -> dict[str, Any]:
    roots = load_roots(
        env_file,
        {
            "DATA_ROOT": data_root,
            "STATIC_ROOT": static_root,
            "UPLOAD_ROOT": upload_root,
            "SQLITE_PATH": db_path,
        },
    )
    report: dict[str, Any] = {
        "generated_at": _now(),
        "env_file": str(roots.env_file),
        "roots": {
            "data": str(roots.data_root),
            "static": str(roots.static_root),
            "upload": str(roots.upload_root),
            "db": str(roots.db_path),
            "objects": str(roots.object_root),
            "docs": str(roots.doc_root),
            "vectors": str(roots.vector_root),
        },
        "checks": [],
        "summary": {},
        "status": "PASS",
    }
    if not roots.db_path.is_file():
        check = Check("database", status="FAIL", message=f"数据库不存在：{roots.db_path}")
        report["checks"].append(check.to_dict())
        report["status"] = "FAIL"
        report["summary"] = {"pass": 0, "warn": 0, "fail": 1, "skip": 0}
        return report

    conn = sqlite3.connect(f"{roots.db_path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        conn.execute("PRAGMA query_only=ON")
        checks = [
            check_database(conn, roots),
            check_media(conn, roots),
            check_static_images(conn, roots),
            check_documents(conn, roots),
            check_graph(conn),
            check_vectors(roots),
            check_events(conn),
        ]
    finally:
        conn.close()

    report["checks"] = [check.to_dict() for check in checks]
    summary = {"pass": 0, "warn": 0, "fail": 0, "skip": 0}
    for check in checks:
        summary[check.status.lower()] += 1
    report["summary"] = summary
    for check in checks:
        if STATUS_ORDER[check.status] > STATUS_ORDER[report["status"]]:
            report["status"] = check.status
    return report


def print_human(report: dict[str, Any]) -> None:
    print("四库只读对账（library reconcile）")
    print(f"环境文件: {report['env_file']}")
    for key, value in report["roots"].items():
        print(f"  {key:8s} {value}")
    print("-" * 78)
    for check in report["checks"]:
        print(f"[{check['status']:4s}] {check['name']:15s} {check['message']}")
        for issue in check["issues"]:
            print(f"         - {issue}")
        if check["issue_count"] > len(check["issues"]):
            print(f"         - ... 其余 {check['issue_count'] - len(check['issues'])} 条见 JSON 报告")
    summary = report["summary"]
    print("-" * 78)
    print(
        f"结论: {report['status']}  "
        f"pass={summary['pass']} warn={summary['warn']} "
        f"fail={summary['fail']} skip={summary['skip']}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="四库只读对账（不修复、不写业务库）")
    parser.add_argument("--env", default="deploy/.env.production", help="环境文件路径")
    parser.add_argument("--data-root", default="", help="覆盖 DATA_ROOT")
    parser.add_argument("--static-root", default="", help="覆盖 STATIC_ROOT")
    parser.add_argument("--upload-root", default="", help="覆盖 UPLOAD_ROOT")
    parser.add_argument("--db", default="", help="覆盖 SQLITE_PATH")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--report", default="", help="同时写入 JSON 报告路径")
    parser.add_argument("--strict", action="store_true", help="WARN 也返回 2")
    parser.add_argument(
        "--fail-on-skip", action="store_true", help="SKIP 也视为未通过（默认不）"
    )
    args = parser.parse_args(argv)

    env_file = Path(args.env)
    if not env_file.is_absolute():
        env_file = (Path.cwd() / env_file).resolve()
    if not env_file.is_file():
        print(f"[library_reconcile] 环境文件不存在：{env_file}", file=sys.stderr)
        return 2
    report = run_reconcile(
        env_file,
        data_root=args.data_root,
        static_root=args.static_root,
        upload_root=args.upload_root,
        db_path=args.db,
    )
    if args.report:
        target = Path(args.report)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"[library_reconcile] 报告已写入：{target}", file=sys.stderr)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print_human(report)

    if report["status"] == "FAIL":
        return 2
    if report["status"] == "WARN":
        return 2 if args.strict else 1
    if args.fail_on_skip and report["summary"]["skip"]:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
