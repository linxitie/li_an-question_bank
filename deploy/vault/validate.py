# -*- coding: utf-8 -*-
"""Vault 共用校验器（CI / 服务器 / 成员本机同一套）。

为什么把校验和同步分开：
    同一份规则要被三处复用：成员仓 CI、服务器发布、离线 bundle 导入。
    任何一处另写一套，都会出现“本地过了、服务器不过”的假绿。
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote, urlparse

import yaml

from .registry import ModuleSpec, Registry

# 只有这些目录名参与 status 一致性判断；其余专业目录（如“01-讲稿”）不强行映射。
STATUS_DIRS = {
    "00-收件箱": "draft",
    "01-待审核": "pending",
    "02-已发布": "published",
    "03-已拒绝": "rejected",
    "04-归档": "archived",
    "03-归档": "archived",
}
ALLOWED_STATUS = set(STATUS_DIRS.values())

# 一眼能认出的密钥特征；宁可误报，也不让成员把令牌推上公网。
SECRET_PATTERNS = [
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----"),
]
LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
FORBIDDEN_NAME_RE = re.compile(r'[\s#%&{}<>*?/\\|]')


@dataclass
class Issue:
    path: str
    code: str
    message: str


@dataclass
class ValidationResult:
    module: str
    files: list[str] = field(default_factory=list)
    ids: dict[str, str] = field(default_factory=dict)
    total_bytes: int = 0
    errors: list[Issue] = field(default_factory=list)
    warnings: list[Issue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def add_error(self, path: str, code: str, message: str) -> None:
        self.errors.append(Issue(path, code, message))

    def add_warning(self, path: str, code: str, message: str) -> None:
        self.warnings.append(Issue(path, code, message))

    def as_dict(self) -> dict:
        return {
            "ok": self.ok,
            "module": self.module,
            "file_count": len(self.files),
            "total_bytes": self.total_bytes,
            "errors": [i.__dict__ for i in self.errors],
            "warnings": [i.__dict__ for i in self.warnings],
        }


def parse_frontmatter(text: str) -> tuple[dict | None, str | None]:
    if not text.startswith("---"):
        return None, "缺少 frontmatter（文件必须以 --- 开头）"
    end = text.find("\n---", 3)
    if end < 0:
        return None, "frontmatter 未闭合（缺少结束 ---）"
    body = text[3:end].lstrip("\n")
    try:
        data = yaml.safe_load(body)
    except yaml.YAMLError as exc:
        return None, f"frontmatter YAML 解析失败：{exc}"
    if not isinstance(data, dict):
        return None, "frontmatter 必须是键值映射"
    return data, None


def _is_under(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _iter_files(content_root: Path):
    for p in sorted(content_root.rglob("*")):
        if p.is_symlink():
            yield p, True
            continue
        if not p.is_file():
            continue
        parts = p.relative_to(content_root).parts
        if any(part.startswith(".") for part in parts):
            continue
        yield p, False


def _infer_status(rel: Path) -> str | None:
    for part in rel.parts:
        if part in STATUS_DIRS:
            return STATUS_DIRS[part]
    return None


def _check_links(text: str, md_path: Path, repo_root: Path, result: ValidationResult, rel: str) -> None:
    for raw in LINK_RE.findall(text):
        target = raw.strip()
        if not target or target.startswith(("#", "http://", "https://", "mailto:", "data:")):
            continue
        parsed = urlparse(target)
        if parsed.scheme:
            continue
        candidate = unquote(parsed.path)
        if not candidate:
            continue
        base = md_path.parent / candidate
        root_relative = repo_root / candidate.lstrip("/")
        if base.exists() or root_relative.exists():
            continue
        result.add_error(rel, "broken_link", f"链接无法解析：{target}")


def validate_repo(
    repo_root: Path | str,
    module_id: str,
    registry: Registry,
    *,
    require_source: bool = True,
) -> ValidationResult:
    repo_root = Path(repo_root)
    result = ValidationResult(module=module_id)
    spec: ModuleSpec | None = registry.modules.get(module_id)
    if spec is None:
        result.add_error("vault.source.yaml", "unknown_module", f"模块不在七模块白名单：{module_id}")
        return result

    source_path = repo_root / "vault.source.yaml"
    content_root = repo_root / spec.content_root
    if require_source:
        if not source_path.is_file():
            result.add_error("vault.source.yaml", "missing_source", "仓库根缺少 vault.source.yaml")
            return result
        try:
            source = yaml.safe_load(source_path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError) as exc:
            result.add_error("vault.source.yaml", "bad_source", f"无法解析：{exc}")
            return result
        if str(source.get("module")) != module_id:
            result.add_error("vault.source.yaml", "module_mismatch", f"module 必须是 {module_id}")
        if int(source.get("schema_version") or 0) != registry.schema_version:
            result.add_error("vault.source.yaml", "schema_mismatch", f"schema_version 必须是 {registry.schema_version}")
        if str(source.get("content_root") or "") != spec.content_root:
            result.add_error("vault.source.yaml", "content_root_mismatch", f"content_root 必须是 {spec.content_root}")
        if source.get("publish_mode") not in {"auto", "manual_approve"}:
            result.add_error("vault.source.yaml", "bad_publish_mode", "publish_mode 只能是 auto/manual_approve")

    if not content_root.is_dir() or content_root.is_symlink():
        result.add_error(spec.content_root, "bad_content_root", "content_root 必须存在且不是符号链接")
        return result

    max_file = registry.max_file_mb * 1024 * 1024
    max_total = registry.max_total_mb * 1024 * 1024
    common = {"id", "module", "title", "status", "owner", "created", "updated"}

    for path, is_link in _iter_files(content_root):
        rel_path = path.relative_to(repo_root)
        rel = rel_path.as_posix()
        if is_link:
            result.add_error(rel, "symlink", "禁止符号链接")
            continue
        if not _is_under(path, content_root):
            result.add_error(rel, "path_escape", "路径逃出 content_root")
            continue

        suffix = path.suffix.lower()
        if suffix not in registry.allowed_extensions:
            result.add_error(rel, "bad_extension", f"不允许的文件类型：{suffix or '(无扩展名)'}")
            continue
        size = path.stat().st_size
        if size > max_file:
            result.add_error(rel, "too_large", f"单文件 {size} 字节超过 {registry.max_file_mb} MB")
        result.total_bytes += size
        result.files.append(rel)

        name = path.name
        if len(name) > 120 or FORBIDDEN_NAME_RE.search(name) or name.startswith("."):
            result.add_error(rel, "bad_filename", "文件名含空格/禁用字符、以 . 开头或超过 120 字符")

        if suffix != ".md":
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            result.add_error(rel, "bad_encoding", "不是 UTF-8")
            continue
        if "\x00" in text:
            result.add_error(rel, "nul_byte", "文件包含 NUL")
        for pattern in SECRET_PATTERNS:
            if pattern.search(text):
                result.add_error(rel, "secret", "疑似密钥/私钥，拒绝发布")
                break

        meta, err = parse_frontmatter(text)
        if err:
            result.add_error(rel, "bad_frontmatter", err)
            continue
        assert meta is not None
        for key in sorted(common | set(spec.required_fields)):
            if meta.get(key) in (None, "", []):
                result.add_error(rel, "missing_field", f"frontmatter 缺少必填字段：{key}")
        if str(meta.get("module")) != module_id:
            result.add_error(rel, "module_mismatch", f"frontmatter module={meta.get('module')} 与仓库 {module_id} 不一致")
        status = str(meta.get("status") or "")
        if status and status not in ALLOWED_STATUS:
            result.add_error(rel, "bad_status", f"status 非法：{status}")
        dir_status = _infer_status(rel_path.relative_to(spec.content_root))
        if status and dir_status and status != dir_status:
            result.add_error(rel, "status_dir_mismatch", f"status={status} 与目录状态 {dir_status} 不一致")
        if status == "published" and not str(meta.get("title") or "").strip():
            result.add_error(rel, "empty_title", "已发布文档必须有标题")

        if spec.kinds:
            parts = rel_path.relative_to(spec.content_root).parts
            kind = str(meta.get("kind") or "")
            if len(parts) < 2 or parts[0] not in spec.kinds:
                result.add_error(rel, "bad_daily_subtree", f"daily 内容必须位于 {('/'.join(spec.kinds))} 之一")
            elif kind != parts[0]:
                result.add_error(rel, "kind_subtree_mismatch", f"kind={kind} 与所在子树 {parts[0]} 不一致")
        _check_links(text, path, repo_root, result, rel)
        doc_id = str(meta.get("id") or "")
        if doc_id:
            if doc_id in result.ids:
                result.add_error(rel, "duplicate_id", f"id 与 {result.ids[doc_id]} 重复：{doc_id}")
            result.ids[doc_id] = rel

    if result.total_bytes > max_total:
        result.add_error(spec.content_root, "repo_too_large", f"仓库 {result.total_bytes} 字节超过 {registry.max_total_mb} MB")
    return result


def deletion_needs_approval(old_files: set[str], new_files: set[str]) -> tuple[bool, int, int]:
    removed = len(old_files - new_files)
    total = max(len(old_files), 1)
    return removed >= 50 or removed / total > 0.30, removed, total


def tree_sha256(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file() and not p.is_symlink()):
        rel = path.relative_to(root).as_posix()
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()
