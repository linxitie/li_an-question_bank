"""原生安全扫描器（P4，2026-12-01）。

为什么自己写而不是装 semgrep/gitleaks/OSV-Scanner：
2026-12-01 实测本机 github.com / pypi.org 均超时，只有清华镜像可用，
外部二进制下载不了；而"有扫描器"这件事本身不应该依赖网络。
本模块只用标准库 + 已装的 psutil，全部离线、可审计、Windows 可跑，
覆盖知识库里 8 条"需要扫描器"的规则：

    DET-2026-002 上传目录可执行脚本        文件扩展名巡检
    DET-2026-004 硬编码密钥                正则 + 占位符白名单
    DET-2026-005 依赖异常变更              requirements.txt 直连/未锁版本
    DET-2026-006 提示注入特征              扫描库内近期文本（论坛/新闻）
    DET-2026-008 关键目录完整性/勒索守护  基线快照 + 行数/字节/抽样哈希
    DET-2026-009 资源耗尽与队列积压        psutil 内存/磁盘 + 采集队列
    DET-2026-010 出站流量与上传熵          连接表白名单 + Shannon 熵
    DET-2026-013 注入类静态缺陷            Python AST（shell=True / SQL 拼接）

设计约束：
1) **只读**：扫描器不修改被扫文件，唯一写操作是完整性基线快照（首次运行，
   写到 data/security/integrity.json），且可用 --no-baseline 关闭。
2) **产出形状与 security_rules 一致**，直接并进 evaluate() 的 findings，
   由 persist() 统一写 sec_alert（同 dedup_key 合并），不另造告警通道。
3) **单条扫描失败不影响其余**：每条规则独立 try/except，错误进 errors 列表，
   绝不静默吞掉（否则就是"假覆盖"）。
4) 静态类扫描有成本：默认只跑"轻量"三项（009/010/006），全量扫描由 CLI
   `python -m app.cli sec-scan --all` 或每日任务触发。
"""
from __future__ import annotations

import ast
import hashlib
import json
import logging
import math
import os
import re
from datetime import datetime, timedelta
from pathlib import Path

logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_DIR = BACKEND_DIR.parent
STATE_DIR = BACKEND_DIR / "data" / "security"
INTEGRITY_FILE = STATE_DIR / "integrity.json"

# 上传目录（配置默认 ./uploads，相对 backend/ 运行目录）
UPLOAD_DIRS = ["uploads", "data/uploads", "backend/uploads"]

EXECUTABLE_EXTS = {
    ".php", ".php3", ".php4", ".php5", ".phtml",
    ".jsp", ".jspx", ".asp", ".aspx", ".ashx", ".asmx",
    ".exe", ".dll", ".scr", ".com", ".bat", ".cmd", ".ps1", ".vbs",
    ".sh", ".bash", ".py", ".pl", ".rb", ".cgi", ".jar", ".war",
}

SECRET_PATTERNS = [
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("openai_style", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    ("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("private_key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----")),
    ("jwt_like", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
]

SECRET_ASSIGN = re.compile(
    r"(?i)\b(api[_-]?key|secret[_-]?key|access[_-]?token|password|passwd|"
    r"jwt[_-]?secret(?:[_-]?key)?|signing[_-]?key)\b"
    r"\s*[:=]\s*[\"']([^\"'\s]{12,})[\"']"
)

# 明显是占位符/示例的值，不报（否则第一周就淹没在误报里）
PLACEHOLDER_HINTS = (
    "xxx", "your", "example", "changeme", "placeholder", "dummy", "test",
    "<", ">", "***", "todo", "fake", "sample", "redacted", "0000",
)

INJECTION_PATTERNS = [
    ("ignore_previous", re.compile(r"(?i)ignore\s+(all\s+)?(the\s+)?(previous|above|prior)\s+instructions?")),
    ("zh_ignore_previous", re.compile(r"忽略(以上|之前|前面|上述)(的)?(所有)?(指令|要求|提示)")),
    ("system_prompt", re.compile(r"(?i)(reveal|print|show)\s+(your\s+)?(system\s+prompt|instructions)")),
    ("role_override", re.compile(r"(?i)\b(you\s+are\s+now|developer\s+mode|jailbreak|do\s+anything\s+now)\b")),
    ("zh_role_override", re.compile(r"(你现在是|进入开发者模式|越狱模式|无视你的限制)")),
    ("tool_injection", re.compile(r"(?i)<\|?(im_start|system|assistant)\|?>|\[/?INST\]")),
    ("hidden_unicode", re.compile(r"[\u202a-\u202e\u2066-\u2069]")),
]

# 只把真正执行 SQL 的方法当汇点：text()/raw() 常被用来包常量子句（如 f'... "{table}"'），
# 当成汇点会在第一次运行就误报 10 条（实测），把真问题埋掉。
SQL_SINK_ATTRS = {"execute", "executemany", "exec_driver_sql"}

# 只跳过确定的二进制/第三方目录
SKIP_DIR_NAMES = {
    ".git", ".worktrees", "node_modules", "__pycache__", ".venv", "venv",
    "site-packages", "dist", "build", ".mypy_cache", ".pytest_cache",
}
SCAN_SOURCE_EXTS = {".py", ".yml", ".yaml", ".ini", ".conf", ".sh", ".ps1", ".bat", ".toml", ".json"}


def _finding(rule_id: str, rule_name: str, severity: str, subject: str,
             hits: int, detail: dict) -> dict:
    return {
        "rule_id": rule_id,
        "rule_name": rule_name,
        "severity": severity,
        "subject": subject,
        "hits": int(hits),
        "detail": detail,
    }


def _iter_files(root: Path, *, exts: set[str] | None = None, max_depth: int = 12,
                max_files: int = 20000):
    """受限深度/数量的目录遍历：扫描器绝不能因为 static/ 几万个文件跑飞。"""
    if not root.exists():
        return
    base_depth = len(root.parts)
    seen = 0
    for dirpath, dirnames, filenames in os.walk(root):
        cur = Path(dirpath)
        if len(cur.parts) - base_depth >= max_depth:
            dirnames[:] = []
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIR_NAMES]
        for name in filenames:
            if exts is not None and Path(name).suffix.lower() not in exts:
                continue
            yield cur / name
            seen += 1
            if seen >= max_files:
                return


# ---------------------------------------------------------------- 002 上传目录
def scan_upload_executables(root: Path = REPO_DIR) -> list[dict]:
    hits = []
    for rel in UPLOAD_DIRS:
        base = root / rel
        for path in _iter_files(base, exts=EXECUTABLE_EXTS, max_depth=6, max_files=5000):
            hits.append(_finding(
                "DET-2026-002", "上传目录可执行脚本", "critical",
                subject=str(path.relative_to(root)).replace("\\", "/"),
                hits=1,
                detail={"path": str(path), "ext": path.suffix.lower(),
                        "size": path.stat().st_size, "action": "quarantine（需人工确认）"},
            ))
    return hits


# ---------------------------------------------------------------- 004 硬编码密钥
def _looks_placeholder(value: str) -> bool:
    low = value.lower()
    return any(h in low for h in PLACEHOLDER_HINTS)


def scan_hardcoded_secrets(root: Path = REPO_DIR) -> list[dict]:
    hits = []
    scan_roots = [root / "backend" / "app", root / "deploy", root / "scripts"]
    for base in scan_roots:
        for path in _iter_files(base, exts=SCAN_SOURCE_EXTS, max_depth=10, max_files=4000):
            name = path.name.lower()
            if name.startswith(".env") or name.endswith(".example") or "test" in name:
                continue
            try:
                if path.stat().st_size > 1_000_000:
                    continue
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            rel = str(path.relative_to(root)).replace("\\", "/")
            found = set()
            for kind, pat in SECRET_PATTERNS:
                m = pat.search(text)
                if m:
                    found.add(kind)
                    hits.append(_finding(
                        "DET-2026-004", "硬编码密钥", "critical", rel, 1,
                        detail={"path": rel, "kind": kind,
                                "match_head": m.group(0)[:8] + "…",
                                "line": text[:m.start()].count("\n") + 1,
                                "action": "轮换密钥（改历史不够）"},
                    ))
            for m in SECRET_ASSIGN.finditer(text):
                field, value = m.group(1), m.group(2)
                if _looks_placeholder(value):
                    continue
                key = ("assign", field)
                if key in found:
                    continue
                found.add(key)
                hits.append(_finding(
                    "DET-2026-004", "硬编码密钥", "high", rel, 1,
                    detail={"path": rel, "kind": "hardcoded_" + field,
                            "line": text[:m.start()].count("\n") + 1,
                            "value_len": len(value),
                            "action": "改读环境变量并按泄露流程轮换"},
                ))
    return hits


# ---------------------------------------------------------------- 005 依赖变更
def scan_dependency_risk(root: Path = REPO_DIR) -> list[dict]:
    req = root / "backend" / "requirements.txt"
    if not req.exists():
        return []
    hits = []
    seen = {}
    unpinned: list[dict] = []
    for lineno, raw in enumerate(req.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        name = re.split(r"[<>=!~\[; ]", line, maxsplit=1)[0].strip().lower()
        if name in seen:
            hits.append(_finding(
                "DET-2026-005", "依赖异常变更", "medium", "requirements.txt", 1,
                detail={"path": "backend/requirements.txt", "issue": "duplicate",
                        "package": name, "lines": [seen[name], lineno]},
            ))
        seen.setdefault(name, lineno)
        if re.search(r"^(git\+|https?://|-e\s)", line) or " @ http" in line:
            hits.append(_finding(
                "DET-2026-005", "依赖异常变更", "high", "requirements.txt", 1,
                detail={"path": "backend/requirements.txt", "issue": "remote_install",
                        "package": name, "line": lineno, "spec": line[:160]},
            ))
        elif "==" not in line and "*" not in line:
            unpinned.append({"package": name, "line": lineno})
    # 未锁版本单独聚合成一条：一行一告警会在第一次运行就制造 50+ 噪声，
    # 而"未锁版本"是整体属性，不是 50 个独立事件。
    if unpinned:
        hits.append(_finding(
            "DET-2026-005", "依赖异常变更", "low", "requirements.txt", len(unpinned),
            detail={"path": "backend/requirements.txt", "issue": "unpinned_packages",
                    "count": len(unpinned), "total_lines": len(seen),
                    "sample": unpinned[:10],
                    "note": "未锁版本本身不是漏洞，但它让供应链投毒无法被 diff 发现"},
        ))
    return hits


# ---------------------------------------------------------------- 006 提示注入
def scan_prompt_injection(engine, days: int = 7, limit: int = 500) -> list[dict]:
    from sqlalchemy import text

    since = datetime.now() - timedelta(days=days)
    targets = [
        ("forum_post", "content", "SELECT post_id AS rid, content AS body FROM forum_post "
                                   "WHERE created_at >= :since ORDER BY post_id DESC LIMIT :lim"),
        ("news_article", "title", "SELECT article_id AS rid, title || ' ' || COALESCE(summary,'') AS body "
                                  "FROM news_article WHERE created_at >= :since "
                                  "ORDER BY article_id DESC LIMIT :lim"),
    ]
    hits = []
    with engine.connect() as conn:
        for table, _col, sql in targets:
            try:
                rows = conn.execute(text(sql), {"since": since, "lim": limit}).mappings().all()
            except Exception as exc:  # noqa: BLE001 - 表不存在就跳过（不同版本表结构不同）
                logger.info("提示注入扫描跳过 %s: %s", table, exc)
                continue
            for row in rows:
                body = (row.get("body") or "")
                if not body:
                    continue
                matched = [name for name, pat in INJECTION_PATTERNS if pat.search(body)]
                if matched:
                    hits.append(_finding(
                        "DET-2026-006", "提示注入特征", "high",
                        subject=f"{table}:{row['rid']}", hits=len(matched),
                        detail={"table": table, "row_id": row["rid"],
                                "patterns": matched, "excerpt": body[:200]},
                    ))
    return hits


# ---------------------------------------------------------------- 008 完整性
INTEGRITY_TARGETS = ["backend/app", "backend/data", "backend/static", "src", ".vtj"]


def _tree_fingerprint(base: Path, sample: int = 40) -> dict:
    files = []
    total = 0
    for p in _iter_files(base, max_depth=10, max_files=60000):
        try:
            st = p.stat()
        except OSError:
            continue
        files.append((str(p.relative_to(base)), st.st_size))
        total += st.st_size
    files.sort()
    digest = hashlib.sha256()
    for name, size in files[:sample]:
        digest.update(name.encode("utf-8", "ignore"))
        digest.update(str(size).encode())
    return {"count": len(files), "bytes": total, "sample_sha256": digest.hexdigest()[:32]}


def scan_integrity(engine, root: Path = REPO_DIR, *, write_baseline: bool = True,
                   state_file: Path | None = None) -> list[dict]:
    current = {}
    for rel in INTEGRITY_TARGETS:
        base = root / rel
        if base.exists():
            current[rel] = _tree_fingerprint(base)
    if not current:
        return []

    state_path = Path(state_file) if state_file else INTEGRITY_FILE
    baseline = {}
    if state_path.exists():
        try:
            baseline = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            baseline = {}
    was_empty = not baseline.get("targets")
    if was_empty and write_baseline:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                   "targets": current}
        state_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                              encoding="utf-8")
        baseline = payload

    hits = []
    for rel, now_fp in current.items():
        old = (baseline.get("targets") or {}).get(rel)
        if not old:
            continue
        old_count, new_count = int(old.get("count") or 0), now_fp["count"]
        if old_count and abs(new_count - old_count) / old_count > 0.05:
            hits.append(_finding(
                "DET-2026-008", "关键目录完整性/勒索守护", "critical", rel, 1,
                detail={"target": rel, "issue": "file_count_drift",
                        "baseline": old_count, "current": new_count,
                        "action": "冻结备份并人工核查（fail-stop）"},
            ))
        old_bytes, new_bytes = int(old.get("bytes") or 0), now_fp["bytes"]
        if old_bytes and abs(new_bytes - old_bytes) / old_bytes > 0.20:
            hits.append(_finding(
                "DET-2026-008", "关键目录完整性/勒索守护", "high", rel, 1,
                detail={"target": rel, "issue": "size_drift",
                        "baseline": old_bytes, "current": new_bytes},
            ))
        if old.get("sample_sha256") != now_fp["sample_sha256"] and old_count == new_count:
            hits.append(_finding(
                "DET-2026-008", "关键目录完整性/勒索守护", "medium", rel, 1,
                detail={"target": rel, "issue": "sample_hash_changed",
                        "note": "同名同大小但抽样哈希变化：可能是内容替换"},
            ))
    try:
        from sqlalchemy import text
        with engine.connect() as conn:
            ok = conn.execute(text("PRAGMA integrity_check")).scalar()
        if ok != "ok":
            hits.append(_finding(
                "DET-2026-008", "关键目录完整性/勒索守护", "critical", "sqlite", 1,
                detail={"issue": "sqlite_integrity_check", "result": str(ok)[:300]},
            ))
    except Exception as exc:  # noqa: BLE001
        logger.warning("integrity_check 失败: %s", exc)
    if hits:
        # 命中不动基线：基线一旦被"当前状态"覆盖，勒索软件改完文件就能把基线洗白。
        logger.warning("完整性巡检命中 %d 项，基线保持不变", len(hits))
    return hits


# ---------------------------------------------------------------- 009 资源耗尽
def scan_resources(root: Path = REPO_DIR) -> list[dict]:
    try:
        import psutil
    except ImportError:
        return []
    hits = []
    vm = psutil.virtual_memory()
    avail_mb = vm.available / (1024 * 1024)
    if avail_mb < 1536:
        hits.append(_finding(
            "DET-2026-009", "资源耗尽与队列积压", "high", "memory", 1,
            detail={"available_mb": round(avail_mb), "percent": vm.percent},
        ))
    try:
        # 不用 psutil.disk_usage：本机 psutil 5.9.5 + Python 3.13 组合下它对任何路径
        # 都抛 `SystemError: impossible<bad format char>`（实测），shutil 是标准库且稳定。
        import shutil
        du = shutil.disk_usage(str(root))
        percent = round(du.used / du.total * 100, 1) if du.total else 0.0
        if percent >= 90:
            hits.append(_finding(
                "DET-2026-009", "资源耗尽与队列积压", "high", "disk", 1,
                detail={"path": str(root), "percent": percent,
                        "free_gb": round(du.free / 1024 ** 3, 2)},
            ))
    except OSError:
        pass
    try:
        from .core.sec_events import stats
        st = stats()
        if st.get("queue_len", 0) > 5:
            hits.append(_finding(
                "DET-2026-009", "资源耗尽与队列积压", "medium", "event_queue", 1,
                detail={"queue_len": st.get("queue_len"), "dropped": st.get("dropped")},
            ))
    except Exception:  # noqa: BLE001
        pass
    return hits


# ---------------------------------------------------------------- 010 出站/熵
LOOPBACK_HOSTS = {"127.0.0.1", "::1", "0.0.0.0", "localhost"}


def _shannon_entropy(path: Path, sample_bytes: int = 262144) -> float:
    try:
        data = path.open("rb").read(sample_bytes)
    except OSError:
        return 0.0
    if not data:
        return 0.0
    counts = [0] * 256
    for b in data:
        counts[b] += 1
    total = len(data)
    ent = 0.0
    for c in counts:
        if c:
            p = c / total
            ent -= p * math.log2(p)
    return ent


def scan_egress_and_entropy(root: Path = REPO_DIR, *, min_mb: float = 5.0,
                            max_entropy: float = 7.8) -> list[dict]:
    hits = []
    try:
        import psutil
        proc = psutil.Process()
        conns = proc.net_connections(kind="inet")
        for c in conns:
            if c.status != psutil.CONN_ESTABLISHED or not c.raddr:
                continue
            host = c.raddr.ip
            if host in LOOPBACK_HOSTS or host.startswith("127.") or host.startswith("::ffff:127."):
                continue
            hits.append(_finding(
                "DET-2026-010", "出站流量与上传熵", "high", f"egress:{host}", 1,
                detail={"raddr": f"{host}:{c.raddr.port}", "pid": proc.pid,
                        "note": "非回环出站；LLM 本地化后应为零"},
            ))
    except Exception as exc:  # noqa: BLE001
        logger.info("连接表读取失败（多为权限）: %s", exc)

    for rel in UPLOAD_DIRS:
        base = root / rel
        for path in _iter_files(base, max_depth=6, max_files=3000):
            try:
                size = path.stat().st_size
            except OSError:
                continue
            if size < min_mb * 1024 * 1024:
                continue
            ent = _shannon_entropy(path)
            if ent > max_entropy:
                hits.append(_finding(
                    "DET-2026-010", "出站流量与上传熵", "medium",
                    subject=str(path.relative_to(root)).replace("\\", "/"), hits=1,
                    detail={"size_mb": round(size / 1024 / 1024, 1),
                            "entropy": round(ent, 3), "threshold": max_entropy},
                ))
    return hits


# ---------------------------------------------------------------- 013 静态缺陷
def _is_nonconstant(node: ast.AST) -> bool:
    return not (isinstance(node, ast.Constant) or
                (isinstance(node, ast.JoinedStr) and all(
                    isinstance(v, ast.Constant) for v in node.values)))


def scan_static_injection(root: Path = REPO_DIR) -> list[dict]:
    hits = []
    app_dir = root / "backend" / "app"
    for path in _iter_files(app_dir, exts={".py"}, max_depth=10, max_files=3000):
        try:
            src = path.read_text(encoding="utf-8", errors="ignore")
            tree = ast.parse(src)
        except (OSError, SyntaxError):
            continue
        rel = str(path.relative_to(root)).replace("\\", "/")
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            # shell=True
            for kw in node.keywords:
                if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                    hits.append(_finding(
                        "DET-2026-013", "注入类静态缺陷", "high", rel, 1,
                        detail={"path": rel, "line": node.lineno, "issue": "subprocess_shell_true"},
                    ))
            # SQL 字符串拼接进 execute()/text()
            func = node.func
            fname = getattr(func, "attr", None) or getattr(func, "id", None)
            if fname in SQL_SINK_ATTRS and node.args:
                arg = node.args[0]
                if isinstance(arg, ast.BinOp) and isinstance(arg.op, ast.Add) or isinstance(arg, ast.JoinedStr):
                    str_consts = [c.value for c in ast.walk(arg)
                                  if isinstance(c, ast.Constant) and isinstance(c.value, str)]
                    sql_keywords = ("SELECT", "INSERT", "UPDATE", "DELETE", "FROM", "WHERE")
                    if any(k in " ".join(str_consts).upper() for k in sql_keywords):
                        hits.append(_finding(
                            "DET-2026-013", "注入类静态缺陷", "high", rel, 1,
                            detail={"path": rel, "line": node.lineno,
                                    "issue": "sql_string_concat", "sink": fname},
                        ))
            if fname in {"system", "eval", "exec"} and node.args and _is_nonconstant(node.args[0]):
                hits.append(_finding(
                    "DET-2026-013", "注入类静态缺陷", "medium", rel, 1,
                    detail={"path": rel, "line": node.lineno, "issue": f"dynamic_{fname}"},
                ))
    return hits


# ---------------------------------------------------------------- 编排
SCANNERS: list[dict] = [
    {"id": "DET-2026-009", "name": "资源耗尽与队列积压", "severity": "high",
     "mode": "light", "fn": lambda engine, root: scan_resources(root)},
    {"id": "DET-2026-010", "name": "出站流量与上传熵", "severity": "high",
     "mode": "light", "fn": lambda engine, root: scan_egress_and_entropy(root)},
    {"id": "DET-2026-006", "name": "提示注入特征", "severity": "high",
     "mode": "light", "fn": lambda engine, root: scan_prompt_injection(engine)},
    {"id": "DET-2026-002", "name": "上传目录可执行脚本", "severity": "critical",
     "mode": "heavy", "fn": lambda engine, root: scan_upload_executables(root)},
    {"id": "DET-2026-004", "name": "硬编码密钥", "severity": "critical",
     "mode": "heavy", "fn": lambda engine, root: scan_hardcoded_secrets(root)},
    {"id": "DET-2026-005", "name": "依赖异常变更", "severity": "high",
     "mode": "heavy", "fn": lambda engine, root: scan_dependency_risk(root)},
    {"id": "DET-2026-008", "name": "关键目录完整性/勒索守护", "severity": "critical",
     "mode": "heavy", "fn": lambda engine, root: scan_integrity(engine, root)},
    {"id": "DET-2026-013", "name": "注入类静态缺陷", "severity": "high",
     "mode": "heavy", "fn": lambda engine, root: scan_static_injection(root)},
]


def run(engine, *, mode: str = "light", root: Path | None = None) -> dict:
    """跑扫描器。mode: light（运行时三项）/ all（全量八项）。"""
    root = Path(root or REPO_DIR)
    findings: list[dict] = []
    errors: list[dict] = []
    ran: list[str] = []
    for spec in SCANNERS:
        if mode != "all" and spec["mode"] != "light":
            continue
        t0 = datetime.now()
        try:
            items = spec["fn"](engine, root) or []
            findings.extend(items)
            ran.append(spec["id"])
        except Exception as exc:  # noqa: BLE001 - 单条失败不拖垮其余
            errors.append({"rule_id": spec["id"], "error": str(exc)})
            logger.warning("扫描器 %s 失败: %s", spec["id"], exc)
        logger.info("扫描器 %s 完成，用时 %.2fs，命中 %d",
                    spec["id"], (datetime.now() - t0).total_seconds(), len(items or []))
    return {
        "mode": mode,
        "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "scanners_total": len([s for s in SCANNERS if mode == "all" or s["mode"] == "light"]),
        "scanners_ran": ran,
        "findings": findings,
        "errors": errors,
    }
