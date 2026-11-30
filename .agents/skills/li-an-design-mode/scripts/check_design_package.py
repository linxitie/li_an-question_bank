#!/usr/bin/env python3
"""设计包体检：结构、分支、冻结面、危险模式、密钥。

用法：
  python .agents/skills/li-an-design-mode/scripts/check_design_package.py <设计包.md>
  python ... --strict        # 警告也视为失败
  python ... --baseline <api_surface.json>

退出码：0 通过（可有警告）；1 有错误；2 文件不可读。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parents[4]

REQUIRED_FM = ("module", "branch", "owner", "roles", "budget_tokens", "acceptance", "measured_at")

SECTIONS = (
    ("目标与度量", ("目标",)),
    ("范围与非目标", ("范围",)),
    ("现状实测", ("现状",)),
    ("角色与分支", ("角色",)),
    ("数据模型", ("数据模型",)),
    ("API 契约", ("API",)),
    ("前端契约", ("前端",)),
    ("事件与数据流", ("事件",)),
    ("安全设计", ("安全",)),
    ("测试计划", ("测试",)),
    ("可观测与运维", ("运维",)),
    ("风险与回滚", ("风险",)),
    ("交付与验收", ("验收",)),
    ("Token 预算", ("Token",)),
)

FORBIDDEN = (
    (re.compile(r"\bshutil\.copy2\b"), "禁止用 shutil.copy2 备份 SQLite（须 sqlite3.backup）"),
    (re.compile(r"git\s+add\s+(-A|\.)(\s|$)"), "禁止 git add -A / git add ."),
    (re.compile(r"git\s+push\s+(?:origin\s+)?main\b"), "禁止直接推 main"),
    (re.compile(r"\bsk-[A-Za-z0-9]{16,}"), "疑似 API 密钥（sk-）"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"), "疑似 GitHub token"),
    (re.compile(r"JWT_SECRET_KEY\s*[=:]\s*['\"]?[A-Za-z0-9_\-]{16,}"), "疑似 JWT 密钥明文"),
)

BRANCH_RE = re.compile(r"^(feat|fix)/[^\s/]+/[^\s/]+$")
API_RE = re.compile(r"/api/[A-Za-z0-9_\-/{}.]+")
API_TOKEN_RE = re.compile(r"\{[^}]+\}")


def normalize(path: str) -> str:
    path = API_TOKEN_RE.sub("{}", path).rstrip("/")
    return path or "/"


def load_baseline(path: Path) -> set[str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    known: set[str] = set()
    for meta in data.values():
        if not isinstance(meta, dict):
            continue
        prefix = str(meta.get("prefix") or "").rstrip("/")
        if prefix:
            known.add(normalize(prefix))
        for ep in meta.get("endpoints") or []:
            sub = str(ep.get("path") or "")
            full = prefix + ("" if sub in ("", "/") else "/" + sub.lstrip("/"))
            known.add(normalize(full))
    return known


def parse_front_matter(text: str) -> tuple[dict, int]:
    match = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n", text, re.S)
    if not match:
        return {}, 0
    fields: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition(":")
            fields[key.strip()] = value.strip()
    return fields, match.group(1).count("\n") + 2


def main() -> int:
    parser = argparse.ArgumentParser(description="设计包体检")
    parser.add_argument("package", help="设计包 markdown 路径")
    parser.add_argument("--strict", action="store_true", help="警告也视为失败")
    parser.add_argument(
        "--baseline",
        default=str(ROOT / "backend/data/refactor_baseline/api_surface.json"),
        help="API 冻结面基线",
    )
    args = parser.parse_args()

    path = Path(args.package)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        print(f"[FAIL] 无法读取: {path} ({exc})")
        return 2

    errors: list[str] = []
    warnings: list[str] = []
    lines = text.splitlines()

    fields, fm_lines = parse_front_matter(text)
    if not fields:
        errors.append("缺少 YAML front-matter（--- 包裹的 §0 任务卡）")
    for key in REQUIRED_FM:
        if not fields.get(key):
            errors.append(f"front-matter 缺少 `{key}`")

    branch = fields.get("branch", "")
    if branch:
        if "<" in branch or ">" in branch:
            warnings.append(f"branch 含占位符：{branch}")
        elif not BRANCH_RE.match(branch):
            errors.append(f"branch 不符合 feat/<模块>/<子任务>：{branch}")

    budget = fields.get("budget_tokens", "")
    if budget and not re.fullmatch(r"\d+", budget):
        errors.append(f"budget_tokens 必须是整数：{budget}")
    elif budget and int(budget) <= 0:
        errors.append("budget_tokens 必须 > 0")

    headings = [(i + 1, ln) for i, ln in enumerate(lines) if re.match(r"^#{2,3}\s", ln)]
    for label, keywords in SECTIONS:
        if not any(any(k in ln for k in keywords) for _, ln in headings):
            errors.append(f"缺少章节：{label}")

    negations = ("禁止", "不得", "不可", "勿", "不要", "严禁", "must not", "forbid", "avoid")
    for idx, line in enumerate(lines, 1):
        negated = any(token in line for token in negations)
        for pattern, reason in FORBIDDEN:
            if pattern.search(line):
                if negated:
                    warnings.append(f"L{idx}: 文中提到被禁模式（疑似约束说明），请确认无实际指令")
                else:
                    errors.append(f"L{idx}: {reason}（不打印命中值）")
        if "vtj_write_vue_template" in line:
            warnings.append(f"L{idx}: 提到 vtj_write_vue_template，确认已走设计器/获批准")

    known = load_baseline(Path(args.baseline))
    if known:
        found = {m.group(0) for m in API_RE.finditer(text)}
        unknown = sorted({p for p in found if normalize(p) not in known})
        for p in unknown[:10]:
            warnings.append(f"未登记端点（R11 需批准/登记）：{p}")
        if len(unknown) > 10:
            warnings.append(f"另有 {len(unknown) - 10} 个未登记端点，未逐条列出")
    else:
        warnings.append("未读到 api_surface.json，跳过冻结面比对")

    for msg in errors:
        print(f"[FAIL] {msg}")
    for msg in warnings:
        print(f"[WARN] {msg}")
    print(f"[INFO] {path}：{len(errors)} error / {len(warnings)} warn")

    if errors or (args.strict and warnings):
        return 1
    print("[PASS] 设计包结构通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
