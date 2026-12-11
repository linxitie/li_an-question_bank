# -*- coding: utf-8 -*-
"""Vault 源配置与 bundle 清单。

为什么配置要和同步器分开：
    预检必须在“拉取之前”就发现重复模块、非法主机、缺 token，
    否则一次错误配置会先跑一遍网络请求，再报一个难懂的 git 错误。
"""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlparse

import yaml

from .registry import Registry


class SourceError(ValueError):
    pass


def load_sources(
    path: Path | str,
    registry: Registry,
    *,
    allowed_hosts: tuple[str, ...] = ("github.com",),
) -> list[dict]:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    sources = raw.get("sources")
    if not isinstance(sources, list) or not sources:
        raise SourceError("vault-sources.yaml 缺少 sources 列表")

    seen: dict[str, dict] = {}
    for item in sources:
        module = str(item.get("module") or "")
        if module not in registry.modules:
            raise SourceError(f"未知模块：{module}")
        if module in seen:
            raise SourceError(f"模块 {module} 配置了多个源；一个模块只能有一个发布源")
        repo = str(item.get("repo") or "")
        parsed = urlparse(repo)
        host = parsed.hostname or ""
        if host not in allowed_hosts:
            raise SourceError(f"{module} 的仓库主机 {host!r} 不在 VAULT_SYNC_ALLOWED_HOSTS={allowed_hosts}")
        if item.get("mode") not in {"auto", "manual_approve"}:
            raise SourceError(f"{module} 的 mode 只能是 auto/manual_approve")
        if item.get("auth") == "token_file":
            token_file = Path(str(item.get("token_file") or ""))
            if not token_file.is_file():
                raise SourceError(f"{module} 的 token_file 不存在：{token_file}")
        seen[module] = dict(item)
    return list(seen.values())


def build_manifest(
    module: str,
    *,
    repo: str = "",
    commit: str = "",
    file_count: int = 0,
    sha256: str = "",
    source: str = "git",
    exported_at: str = "",
    files: dict[str, str] | None = None,
) -> dict:
    manifest = {
        "schema_version": 1,
        "module": module,
        "repo": repo,
        "commit": commit,
        "file_count": file_count,
        "sha256": sha256,
        "source": source,
        "exported_at": exported_at,
    }
    if files is not None:
        manifest["files"] = files
    return manifest


def manifest_json(manifest: dict) -> str:
    return json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
